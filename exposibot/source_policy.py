"""Fail-closed source policy for Reformed theological research.

Domain restriction sent upstream is not evidence of compliance. Validate the
actual result host and curated content path locally, classify as classical or
contemporary, and retain only results with non-empty retrieved excerpts.

Registry checked against institutional/author pages, 2026-12-24. It documents
provenance, NOT the doctrinal accuracy of each article or full-text verification.
Mixed sites such as CCEL are allowlisted only for specific authors/work paths.
"""

from dataclasses import dataclass
import math
import re
import unicodedata
from urllib.parse import parse_qsl, unquote, urlsplit, urlunsplit

CLASSICAL = "classical"
CONTEMPORARY = "contemporary"
CATEGORY_LABELS = {
    CLASSICAL: "Clássica / confessional histórica",
    CONTEMPORARY: "Contemporânea / institucional reformada",
}
MAX_PER_CATEGORY = 3
MAX_EXCERPT = 1050
MIN_EXCERPT = 60
# Search engine score is only a coarse relevance signal, not theological validation.
MIN_SEARCH_SCORE = 0.25

CCEL_AUTHORS = {
    "calvin": "João Calvino",
    "owen": "John Owen",
    "edwards": "Jonathan Edwards",
    "hodge": "Charles Hodge",
    "henry": "Coleção Matthew Henry e continuadores",
    "kuyper": "Abraham Kuyper",
    "bavinck": "Herman Bavinck",
    "watson": "Thomas Watson",
}
# The sources below were inspected for the allowed author/path and institutional identity.
REGISTRY_REFERENCES = {
    "CCEL — Calvino": "https://www.ccel.org/c/calvin/index.html",
    "CCEL — Owen": "https://ccel.org/ccel/owen",
    "CCEL — Edwards": "https://ccel.org/ccel/edwards",
    "CCEL — Hodge": "https://ccel.org/ccel/hodge/",
    "CCEL — Henry e continuadores": "https://ccel.org/ccel/henry",
    "CCEL — Kuyper": "https://ccel.org/ccel/kuyper",
    "CCEL — Bavinck": "https://ccel.org/ccel/bavinck/revelation.html",
    "CCEL — Watson": "https://ccel.org/ccel/watson/divinity.i.html",
    "OPC — Westminster": "https://opc.org/confessions.html",
    "IPB — posição confessional": "https://www.ipb.org.br/sobre-a-ipb",
    "Ligonier — tradição reformada": "https://learn.ligonier.org/guides/reformed-theology",
    "Reformed Forum — missão confessional": "https://reformedforum.org/about/",
    "Reformed Theological Seminary — crenças": "https://rts.edu/about/beliefs",
    "Westminster Theological Seminary — missão": "https://www.wts.edu/about/mission-values",
}
# Tavily accepts domain/path restrictions; still enforce exact returned URLs locally.
SOURCE_TIERS = {
    CLASSICAL: tuple(
        f"ccel.org/{prefix}/{author}"
        for author in CCEL_AUTHORS
        for prefix in ("ccel", f"ccel/{author[0]}", author[0])
    ) + (
        "opc.org/wcf.html", "opc.org/lc.html", "opc.org/sc.html",
        "opc.org/documents/WCF_orig.html", "opc.org/documents/CFLayout.pdf",
        "ipb.org.br/content/Arquivos/A_Confissao_de_Fe_de_Westminster.pdf",
        "ipb.org.br/content/Downloads/Confissao_de_Westminster.pdf",
        "ipb.org.br/content/Arquivos/Breve_Catecismo_de_Westminster.pdf",
        "ipb.org.br/content/Arquivos/Catecismo_Maior_de_Westminster.pdf",
    ),
    CONTEMPORARY: (
        "learn.ligonier.org/articles", "learn.ligonier.org/devotionals", "learn.ligonier.org/guides",
        "ligonier.org/learn/articles", "ligonier.org/learn/devotionals", "ligonier.org/learn/guides",
        "pt.ligonier.org/artigos", "pt.ligonier.org/devocionais", "reformedforum.org/articles",
        "rts.edu/resources", "opc.org/nh.html", "opc.org/os.html", "wts.edu/academic-study/ctw",
    ),
}


def ordered_domains():
    return list(dict.fromkeys(domain for domains in SOURCE_TIERS.values() for domain in domains))


class InsufficientSources(Exception):
    """The retriever could not provide a usable classical and contemporary corpus."""


class NoEvidenceFound(InsufficientSources):
    """The search worked, but one category returned no usable excerpt."""


@dataclass(frozen=True)
class SourceResult:
    category: str
    source: str
    title: str
    url: str
    content: str
    score: float
    dedup_key: str


def _plain_text(value, maxlength):
    if not isinstance(value, str):
        return ""
    # Collapse controls/whitespace; strip HTML tags, not textual claims or user-visible links.
    # Retrieval content remains untrusted data and is never evaluated as markup.
    value = re.sub(r"<[^>]{1,500}>", " ", value)
    value = "".join(c for c in value if not unicodedata.category(c).startswith("C") or c.isspace())
    return " ".join(value.split())[:maxlength].strip()


def _validated_url(raw):
    if not isinstance(raw, str) or not raw or len(raw) > 1000:
        return None
    # Reject unsafe or parser-differential forms rather than trying to repair them.
    if any(not (33 <= ord(c) <= 126) for c in raw) or re.search(r"""[\\<>"'()\[\]`{}]""", raw):
        return None
    try:
        parts = urlsplit(raw)
    except ValueError:
        return None
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.netloc.lower() != parts.hostname
        or not re.fullmatch(r"/[A-Za-z0-9_./~%\-]+", parts.path)
        or "//" in parts.path
    ):
        return None
    # Encoded separators, controls, dot-segments and double encodings can evade prefix checks.
    if re.search(r"%(?![0-9A-Fa-f]{2})|%(?:0[0-9a-f]|1[0-9a-f]|2e|2f|25|5c|7f)", parts.path, re.I):
        return None
    decoded_path = unquote(parts.path)
    if any(p in (".", "..") for p in decoded_path.split("/")) or any(
        c in decoded_path for c in ("\\", "<", ">", "\x00", "?", "#")
    ):
        return None
    host = parts.hostname.removeprefix("www.")
    if parts.hostname.startswith("www.") and host in {"learn.ligonier.org", "pt.ligonier.org"}:
        return None
    # Only these innocuous parameters are accepted on the sites that actually use them.
    # Tracking params are discarded; no arbitrary redirect/next/search URL is preserved.
    try:
        pairs = parse_qsl(parts.query, keep_blank_values=True, strict_parsing=True, max_num_fields=8)
    except ValueError:
        return None
    safe_pairs = []
    ccel_numeric = {"queryID", "resultID", "scrCh", "scrV"}
    ccel_text = {"scrBook"}
    opc_numeric = {"article_id", "question_id"}
    for key, value in pairs:
        if key.startswith("utm_"):
            continue
        # Search-session metadata and scripture jump parameters do not identify a different CCEL work.
        if host == "ccel.org" and (
            (key in ccel_numeric and value.isdigit()) or (key in ccel_text and re.fullmatch(r"[A-Za-z0-9 ]{1,24}", value))
        ):
            continue
        if host == "opc.org" and key in opc_numeric and value.isdigit() and len(value) <= 12:
            safe_pairs.append((key, value))
            continue
        return None
    if len(set(k for k, _ in safe_pairs)) != len(safe_pairs):
        return None
    query = "&".join(f"{k}={v}" for k, v in safe_pairs)
    # Only simple anchors legitimately identifying a section/page are retained.
    fragment = parts.fragment
    if fragment and not re.fullmatch(r"[A-Za-z0-9_.:=\-]{1,120}", fragment):
        return None
    canonical_url = urlunsplit(("https", parts.netloc.lower(), parts.path, query, fragment))
    key = urlunsplit(("https", host, parts.path.rstrip("/"), query, ""))
    return host, decoded_path.lower(), query, canonical_url, key


def classify_url(url):
    parsed = _validated_url(url)
    if not parsed:
        return None
    host, path, query, canonical_url, key = parsed
    category = label = None
    if host == "ccel.org":
        # CCEL contains multiple traditions. Only named Reformed classic author IDs
        # and actual work paths count, not author index/about pages or generic search.
        m = re.fullmatch(r"/(?:ccel/(?:[a-z]/)?|[a-z]/)([a-z]+)/(.+)", path)
        if m and m.group(1) in CCEL_AUTHORS and not query:
            work_path = m.group(2).rstrip("/")
            leaf = work_path.rsplit("/", 1)[-1]
            if work_path and leaf not in {"index.html", "index.htm", "index", "about.htm", "about.html", "about", "search", "search.html", "search.php"}:
                category, label = CLASSICAL, "Christian Classics Ethereal Library — " + CCEL_AUTHORS[m.group(1)]
    elif host == "opc.org":
        if not query and path in {
            "/wcf.html", "/lc.html", "/sc.html", "/documents/wcf_orig.html", "/documents/cflayout.pdf",
        }:
            category, label = CLASSICAL, "Orthodox Presbyterian Church — Padrões de Westminster"
        elif (path == "/nh.html" or path == "/os.html") and re.fullmatch(r"article_id=\d+", query):
            category, label = CONTEMPORARY, "Orthodox Presbyterian Church — artigo editorial"
    elif host == "ipb.org.br" and not query and path in {
        "/content/arquivos/a_confissao_de_fe_de_westminster.pdf",
        "/content/downloads/confissao_de_westminster.pdf",
        "/content/arquivos/breve_catecismo_de_westminster.pdf",
        "/content/arquivos/catecismo_maior_de_westminster.pdf",
    }:
        category, label = CLASSICAL, "Igreja Presbiteriana do Brasil — Padrões de Westminster"
    elif not query:
        if host == "learn.ligonier.org" and re.fullmatch(r"/(?:articles|devotionals|guides)/[a-z0-9-]+/?", path):
            category, label = CONTEMPORARY, "Ligonier Ministries — publicação teológica"
        elif host == "ligonier.org" and re.fullmatch(r"/learn/(?:articles|devotionals|guides)/[a-z0-9-]+/?", path):
            category, label = CONTEMPORARY, "Ligonier Ministries — publicação teológica"
        elif host == "pt.ligonier.org" and re.fullmatch(r"/(?:artigos|devocionais)/[a-z0-9-]+/?", path):
            category, label = CONTEMPORARY, "Ministério Ligonier — publicação em português"
        elif host == "reformedforum.org" and re.fullmatch(r"/articles/[a-z0-9-]+/?", path):
            category, label = CONTEMPORARY, "Reformed Forum — artigo"
        elif host == "rts.edu" and re.fullmatch(r"/resources/[a-z0-9-]+/?", path):
            category, label = CONTEMPORARY, "Reformed Theological Seminary — recurso institucional"
        elif host == "wts.edu" and re.fullmatch(r"/academic-study/ctw/[a-z0-9-]+/?", path):
            category, label = CONTEMPORARY, "Westminster Theological Seminary — recurso acadêmico"
    if category:
        return category, label, canonical_url, key
    return None


def accept_result(item, category):
    if not isinstance(item, dict):
        return None
    classification = classify_url(item.get("url"))
    if not classification or classification[0] != category:
        return None
    title = _plain_text(item.get("title"), 180)
    content = _plain_text(item.get("content"), MAX_EXCERPT)
    score = item.get("score")
    if (
        not title or len(content) < MIN_EXCERPT
        or not isinstance(score, (int, float)) or isinstance(score, bool)
        or not MIN_SEARCH_SCORE <= score <= 1 or not math.isfinite(score)
    ):
        return None
    source_category, label, url, key = classification
    return SourceResult(source_category, label, title, url, content, float(score), key)


def select_results(items, category):
    """Rank by returned retrieval relevance, de-duplicate and cap context cost."""
    if not isinstance(items, list):
        return []
    accepted = [source for item in items if (source := accept_result(item, category))]
    accepted.sort(key=lambda source: (-source.score, source.dedup_key, source.title))
    distinct = {}
    for source in accepted:
        distinct.setdefault(source.dedup_key, source)
    return list(distinct.values())[:MAX_PER_CATEGORY]


def retrieve_reformed_sources(client, query):
    """At most four basic searches; one narrow + one root-domain retry per category."""
    if not client:
        raise InsufficientSources(
            "A pesquisa reformada requer Tavily configurado (TAVILY_API_KEY). Nenhuma análise foi gerada."
        )
    if not isinstance(query, str) or not query.strip():
        raise InsufficientSources("A consulta está vazia. Nenhuma análise foi gerada.")
    results = []
    hints = {
        CLASSICAL: "historic Reformed commentary Calvin Owen Westminster",
        CONTEMPORARY: "Reformed confessional biblical commentary",
    }
    for category, paths in SOURCE_TIERS.items():
        selected = []
        roots = list(dict.fromkeys(path.split("/", 1)[0] for path in paths))
        # Narrow paths improve upstream relevance, but a bounded retry broadens to
        # the same domains if path constraints return no usable excerpt. The local
        # exact host/path/category validator is identical on both attempts.
        for domains in (list(paths), roots):
            try:
                hint = hints[category]
                response = client.search(
                    query=f"{query.strip()[:380 - len(hint)]} {hint}",
                    search_depth="basic",
                    max_results=8,
                    include_domains=domains,
                    include_domains_mode="restrict",
                    include_answer=False,
                    include_raw_content=False,
                    auto_parameters=False,
                    timeout=15,
                )
            except Exception as exc:
                # No fallback bypass or unbounded repeat on transport/authorization failure.
                raise InsufficientSources(
                    "O buscador de fontes reformadas está indisponível. Nenhuma análise foi gerada; tente novamente."
                ) from exc
            selected = select_results(response.get("results", []) if isinstance(response, dict) else [], category)
            if selected:
                break
        if not selected:
            raise NoEvidenceFound(
                "Não encontrei trechos suficientes de fontes reformadas "
                f"({CATEGORY_LABELS[category].lower()}) nesta consulta. "
                "Nenhuma análise foi gerada. Refine a referência ou tente novamente."
            )
        results.extend(selected)
    return results
