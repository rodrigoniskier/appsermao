"""Conferência da pesquisa gerada por IA: conserta a forma e retira o que não é rastreável.

Garantia mantida: só chega à tela parágrafo que cita ao menos uma evidência realmente recuperada,
sem link ou bibliografia escritos pelo modelo. O que não cumpre isso é retirado parágrafo por
parágrafo, com aviso visível, em vez de descartar a análise inteira. As citações bíblicas são
comparadas com a Bíblia Livre em scripture_check e marcadas quando não conferem.
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from html import escape
from urllib.parse import urlsplit

from exposibot.scripture_check import (
    Findings, authorities_without_source, check_text, original_words_without_source,
)
from exposibot.source_policy import CATEGORY_LABELS, CLASSICAL, CONTEMPORARY

# Um sermão guarda até 50.000 caracteres de notas; uma única lente não pode ocupar quase tudo.
MAX_BODY_CHARS = 14000
MAX_RAW_CHARS = 200_000
# Abaixo disso o texto sobrou mutilado demais para ser apresentado sem nova tentativa.
MIN_KEPT_RATIO = 0.5

RESEARCH_LIMITATION = (
    "Pesquisa preliminar assistida por IA. As referências abaixo foram selecionadas em rotas de "
    "fontes reformadas clássicas/confessionais e contemporâneas; o aplicativo verificou o domínio, "
    "o caminho, a categoria e a existência de trechos retornados pelo buscador. Isso NÃO equivale "
    "a leitura integral, confirmação de autoria, precisão teológica, aplicabilidade de cada trecho "
    "ou verificação da edição original. O pesquisador/pregador deve abrir cada fonte, conferir "
    "o texto bíblico, contexto, autoria, citações e coerência confessional antes de usar em pesquisa "
    "ou sermão. A IA pode errar e não substitui a responsabilidade humana."
)
GAP_LABEL = "*Lacuna apontada pela IA, sem fonte para conferir:*"

# Códigos usados no registro do servidor; a explicação é a única parte que vai para a tela ou para a IA.
REASONS = {
    "vazia": "a resposta veio vazia",
    "sem_marcador": "nenhum parágrafo indicou a fonte que o sustenta",
    "fonte_inventada": "os parágrafos citaram fontes que não estavam entre as recuperadas",
    "marcador_malformado": "as citações vieram em formato que não permite identificar a fonte",
    "link": "o texto trouxe endereços de internet não autorizados",
    "sem_corpo": "a resposta trouxe só títulos ou bibliografia",
}

_MARKER = re.compile(r"\[F([1-9][0-9]*)\]")
_MARKER_LIKE = re.compile(r"\[F(?:[0-9][^\]\n]{0,50}|[^\]\n]?)\]", re.I)
_EXTERNAL_LINK = re.compile(
    r"(?:https?\s*:|ftp\s*:|javascript\s*:|data\s*:\s*[A-Za-z]+/|mailto\s*:|\bwww\.|"
    r"[A-Za-z0-9]\.(?:com|org|net|edu|gov|info|io|br)(?=[/\s),;.]|$)|"
    r"\]\(|!\[|^\[[^\]\n]+\]\s*:|<[A-Za-z/])",
    re.I | re.M,
)
_URL = r"<?(?:(?:https?|ftp|javascript|mailto)\s*:\s*/{0,2}|data:|www\.)[^\s<>\])]+>?"
# Tamanhos limitados: sem isso, um texto longo com pontos ou hifens prenderia o servidor.
_DOMAIN = r"(?<![A-Za-z0-9.-])[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){0,6}\.(?:com|org|net|edu|gov|info|io|br)\b(?:/[^\s<>\]),;]*)?"
_BRACKETED = re.compile(r"\[([^\[\]\n]{1,120})\](?!\()|\(([^()\[\]\n]{1,80})\)")
_CITATION_LABEL = re.compile(
    r"^(?:(?:cf|ver|conforme|segundo|id|ids|ref|refs|fontes?|evid[eê]ncias?|trechos?|marcador(?:es)?)\b[.:]?\s*)*"
    r"(?=\^?F\s*[0-9])",
    re.I,
)
_REFERENCE_TITLE = re.compile(
    r"^(?:lista de\s+)?(?:refer[eê]ncias|bibliografia|fontes|obras|notas de rodap[eé])"
    r"(?:\s+(?:bibliogr[aá]ficas|consultadas|utilizadas|citadas|recuperadas|e\s+\w+))*\s*:?$",
    re.I,
)
_REFERENCE_START = re.compile(
    r"^(?:refer[eê]ncias consultadas|refer[eê]ncias bibliogr[aá]ficas|bibliografia|fontes consultadas|fontes utilizadas)\b|"
    r"^(?:refer[eê]ncias|fontes)\s*:",
    re.I,
)
_HEADING = re.compile(r"^#{1,6}\s*(.*?)\s*#*$")
_BOLD_LINE = re.compile(r"^(?:\*\*([^*\n]{1,120})\*\*|__([^_\n]{1,120})__):?$")
_BULLET = re.compile(r"^(?:[-*+•▪◦–]\s+|\(?\d{1,2}[.)]\s+|\(?[a-h]\)\s+)")
_TABLE_RULE = re.compile(r"^\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?$")
# Só frases que declaram falta de dados nas próprias fontes; não afirmam nada sobre o texto bíblico.
_GAP_SUBJECT = r"(?:fontes?|trechos?|evid[eê]ncias?|material|materiais|dados|corpus)"
_GAP_SENTENCE = re.compile(
    rf"^(?=.*\b{_GAP_SUBJECT}\b)(?:"
    r"n[aã]o (?:encontrei|encontramos|localizei|localizamos|foram (?:encontrad|localizad|recuperad)[ao]s)\b|"
    r"n[aã]o h[aá] (?:dados|informa|evid[eê]ncia|trecho|men[cç][aã]o|registro|material)|"
    rf"(?:os|as|o|nos|nas|nenhum|nenhuma)\s+(?:dos\s+|das\s+)?{_GAP_SUBJECT}\s+(?:\w+\s+){{0,2}}?"
    r"(?:n[aã]o\s+(?:trazem?|traz|mencionam?|tratam?|abordam?|informam?|oferecem?|permitem?|fornecem?|sustentam?|"
    r"apresentam?|discutem?|incluem?|cont[eéê]m|detalham?|especificam?|cobrem|esclarecem?|indicam?|s[aã]o suficientes|"
    r"[eé] suficiente|h[aá])|s[aã]o insuficientes|[eé] insuficiente|menciona|trata|aborda|traz|informa)\b)",
    re.I,
)


class ResearchRejected(ValueError):
    """Nada na resposta do modelo pôde ser ligado às evidências."""

    def __init__(self, code):
        super().__init__(REASONS[code])
        self.code = code


@dataclass
class Audit:
    """Resultado da conferência de uma resposta."""

    body: str
    sources: list
    cited: set
    kept: int
    removed: Counter = field(default_factory=Counter)
    shortened: bool = False
    findings: Findings = field(default_factory=Findings)
    unsupported: list = field(default_factory=list)
    original_words: list = field(default_factory=list)

    @property
    def categories(self):
        return {self.sources[index - 1].category for index in self.cited}

    @property
    def both_categories(self):
        return self.categories == {CLASSICAL, CONTEMPORARY}

    @property
    def kept_ratio(self):
        return self.kept / (self.kept + sum(self.removed.values()))

    @property
    def mostly_kept(self):
        return self.kept_ratio >= MIN_KEPT_RATIO

    @property
    def complete(self):
        return self.both_categories and self.mostly_kept

    @property
    def rank(self):
        return (self.mostly_kept, self.both_categories, len(self.body))

    def summary(self):
        """Somente contagens e códigos: nunca o texto, a consulta ou as fontes."""
        removed = ", ".join(f"{code}={count}" for code, count in sorted(self.removed.items())) or "nenhum"
        return (
            f"mantidos={self.kept} retirados: {removed} categorias={len(self.categories)} "
            f"tamanho={len(self.body)} citações marcadas={self.findings.marked}"
        )


def separate_marker_parentheses(text):
    """"[F1](cf. v. 3)" é citação seguida de parênteses, não um link."""
    return re.sub(r"(\[F[1-9][0-9]*\])\((?!\s*(?:[a-z][a-z0-9+.-]*:|/|www\.))", r"\1 (", text, flags=re.I)


def has_link(text):
    return bool(_EXTERNAL_LINK.search(text))


def strip_links(text):
    """Retira endereços e mantém só as palavras; nenhum link do modelo sobrevive."""
    text = re.sub(r"!?\[([^\[\]\n]*)\]\([^()\n]*(?:\([^()\n]*\)[^()\n]*)*\)", lambda m: _link_words(m[1]), text)
    text = re.sub(r"^\[[^\]\n]+\]\s*:\s*\S+.*$", "", text, flags=re.M)
    text = re.sub(_URL, "", text, flags=re.I)
    # "pacto.Com isso" é falta de espaço, não endereço.
    text = re.sub(r"(?<=[a-zà-ÿ\])])\.(?=[A-ZÀ-Þ][a-zà-ÿ])", ". ", text)
    return re.sub(_DOMAIN, "", text, flags=re.I)


def _link_words(label):
    # "[F1](url)" continua sendo citação da evidência F1.
    return f"[{label}]" if re.fullmatch(r"\s*\^?F\s*[0-9]+\s*", label, re.I) else label


def _citations(content):
    """Lê "F1", "Fonte F1", "F1, F2 e F3", "F1-F3", "F1: autor"; devolve os números ou None."""
    label = _CITATION_LABEL.match(content.strip())
    if not label:
        return None
    rest = content.strip()[label.end():]
    # Notas do tipo "F1†L3-L9" e complementos depois do identificador não mudam a fonte citada.
    rest = re.sub(r"[†:|].*$", "", rest)
    numbers = []
    for part in re.split(r"\s*(?:[,;/&]|\be\b)\s*|\s+(?=\^?F\s*[0-9])", rest, flags=re.I):
        span = re.fullmatch(r"\^?F\s*([0-9]+)\s*(?:[-–—]|a|at[eé])\s*F?\s*([0-9]+)", part.strip(), re.I)
        if span:
            first, last = int(span[1]), int(span[2])
            if not first < last <= first + 20:
                return None
            numbers.extend(range(first, last + 1))
            continue
        single = re.fullmatch(r"\^?F?\s*([0-9]{1,3})", part.strip(), re.I)
        if single:
            numbers.append(int(single[1]))
        elif re.search(r"F\s*[0-9]", part, re.I):
            return None
    return numbers or None


def _normalize_markers(text):
    text = text.replace("【", "[").replace("】", "]").replace("［", "[").replace("］", "]")
    text = re.sub(r"\\([\[\]])", r"\1", text)

    def replace(match):
        numbers = _citations(match[1] or match[2])
        if numbers is None:
            return match[0]
        return " ".join(f"[F{number}]" for number in numbers)

    text = _BRACKETED.sub(replace, text)
    # "conforme F1 e F2" sem colchetes identifica a evidência da mesma forma.
    return re.sub(r"(?<![\[\w/.-])F([1-9][0-9]?)(?![\]\w])", r"[F\1]", text)


def _blocks(text):
    """Separa a resposta em ("titulo"|"texto", conteúdo), sem listas, tabelas ou citações em bloco."""
    blocks, current = [], []

    def flush():
        if current:
            blocks.append(("texto", " ".join(current)))
            current.clear()

    lines = text.split("\n")
    for position, line in enumerate(lines):
        stripped = re.sub(r"^(?:>\s*)+", "", line.strip()).strip()
        if not stripped or re.fullmatch(r"[-*_=]{3,}|`{3,}\w*", stripped):
            flush()
            continue
        heading = _HEADING.match(stripped)
        bold = None if heading else _BOLD_LINE.match(stripped)
        if heading or (bold and not _MARKER.search(stripped)):
            flush()
            title = heading[1] if heading else (bold[1] or bold[2])
            title = _MARKER.sub("", title).strip(" *_:")
            if title:
                blocks.append(("titulo", title))
            continue
        if stripped.startswith("|") or _TABLE_RULE.match(stripped):
            flush()
            cells = [cell.strip() for cell in stripped.strip("|").split("|")]
            following = lines[position + 1].strip() if position + 1 < len(lines) else ""
            if not _TABLE_RULE.match(stripped) and not _TABLE_RULE.match(following) and any(cells):
                blocks.append(("texto", "; ".join(cell for cell in cells if cell).rstrip(".") + "."))
            continue
        bullet = _BULLET.match(stripped)
        if bullet:
            # O item segue a frase que o apresenta ("Os dados são:"); os demais viram parágrafos.
            if not (current and current[-1].endswith(":")):
                flush()
            stripped = stripped[bullet.end():]
        current.append(stripped)
    flush()
    return blocks


def _drop_bibliography(blocks):
    result, skipping, dropped = [], False, False
    for kind, content in blocks:
        plain = content.strip(" *_#")
        if kind == "titulo" or len(plain) <= 60:
            if _REFERENCE_TITLE.match(plain):
                skipping = dropped = True
                continue
            if kind == "titulo":
                skipping = False
        if skipping:
            continue
        if _REFERENCE_START.match(plain):
            dropped = True
            if kind == "titulo":
                skipping = True
            continue
        result.append((kind, content))
    return result, dropped


def _is_gap(paragraph):
    if _MARKER_LIKE.search(paragraph) or len(paragraph) > 600:
        return False
    sentences = [item for item in re.split(r"(?<=[.!?])\s+", paragraph.strip(" *_")) if item]
    return bool(sentences) and all(_GAP_SENTENCE.match(item) for item in sentences)


def _problem(paragraph, source_count):
    if _EXTERNAL_LINK.search(paragraph):
        return "link"
    valid = _MARKER.findall(paragraph)
    if len(_MARKER_LIKE.findall(paragraph)) != len(valid):
        return "marcador_malformado"
    if not valid:
        return "sem_marcador"
    if any(int(number) > source_count for number in valid):
        return "fonte_inventada"
    if not re.search(r"\w{3}", _MARKER.sub("", paragraph)):
        return "sem_marcador"
    return None


def audit_research(text, sources, truncated=False):
    """Conserta, retira o que não é rastreável e devolve Audit; ResearchRejected se nada restar."""
    if not isinstance(text, str) or not text.strip():
        raise ResearchRejected("vazia")
    text = text[:MAX_RAW_CHARS].replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.I)
    # O exemplo "[F<n>]" das instruções às vezes volta copiado como "[F<1>]" ou "<F1>".
    text = re.sub(r"F<([0-9]{1,3})>", r"F\1", text)
    text = re.sub(r"<(F[0-9]{1,3})>", r"[\1]", text)
    text = strip_links(separate_marker_parentheses(text))
    text = re.sub(r"</?[A-Za-z][^<>\n]{0,200}>", "", text)
    text = _normalize_markers(text)
    blocks, had_bibliography = _drop_bibliography(_blocks(text))
    if truncated and len(blocks) > 1 and blocks[-1][0] == "texto":
        # A última frase ficou pela metade; o restante continua válido.
        blocks.pop()

    kept, removed, cited, size, shortened = [], Counter(), set(), 0, truncated
    findings, unsupported, original_words = Findings(), [], []
    for kind, content in blocks:
        content = re.sub(r"[ \t]{2,}", " ", content).strip()
        content = re.sub(r"\(\s*\)| +(?=[,.;:](?:\s|$))", "", content)
        if kind == "titulo":
            if not _EXTERNAL_LINK.search(content) and not _MARKER_LIKE.search(content):
                kept.append((kind, content))
            continue
        problem = _problem(content, len(sources))
        gap = problem == "sem_marcador" and _is_gap(content)
        if problem and not gap:
            removed[problem] += 1
            continue
        if size + len(content) > MAX_BODY_CHARS and size:
            shortened = True
            break
        size += len(content)
        numbers = {int(number) for number in _MARKER.findall(content)}
        cited.update(numbers)
        names = [] if gap else authorities_without_source(content, [sources[number - 1] for number in sorted(numbers)])
        foreign = original_words_without_source(content, sources)
        content = check_text(content, findings, bold=True)
        if names:
            unsupported.extend(names)
            content += f" **[não aparece nos trechos citados: {', '.join(names)}]**"
        if foreign:
            original_words.extend(foreign)
            content += " **[grego ou hebraico não conferido]**"
        kept.append(("lacuna", content.strip(" *_")) if gap else (kind, content))

    # Título cujo texto foi todo retirado não fica solto na tela.
    parts = []
    for index, (kind, content) in enumerate(kept):
        if kind == "titulo":
            if index + 1 < len(kept) and kept[index + 1][0] != "titulo":
                parts.append(f"### {content}")
        else:
            parts.append(f"{GAP_LABEL} {content}" if kind == "lacuna" else content)
    paragraphs = sum(kind == "texto" for kind, _content in kept)
    if not paragraphs:
        reason = removed.most_common(1)[0][0] if removed else ("sem_corpo" if had_bibliography or blocks else "vazia")
        raise ResearchRejected(reason)
    return Audit(
        "\n\n".join(parts), list(sources), cited, paragraphs, removed, shortened,
        findings, list(dict.fromkeys(unsupported)), list(dict.fromkeys(original_words)),
    )


def _safe_markdown_text(value):
    # Untrusted metadata must not inject markup, extra citations, or clickable links.
    value = re.sub(r"https?://\S+|www\.\S+", "(link omitido)", value, flags=re.I)
    # "|" não precisa de barra: tabelas não são interpretadas, e a barra aparecia na tela.
    return re.sub(r"([\\`*_\[\]#!])", r"\\\1", escape(value, quote=False))


def _source_title(source):
    """Algumas páginas chegam do buscador com o próprio endereço no lugar do título."""
    title = " ".join(re.sub(r"https?://\S+|www\.\S+", " ", source.title, flags=re.I).split()).strip(" -–—|:")
    return title or f"Página sem título em {(urlsplit(source.url).hostname or '').removeprefix('www.')}"


def _notices(audit):
    notices = []
    removed = sum(audit.removed.values())
    if removed:
        notices.append(
            "1 parágrafo foi retirado porque não indicava uma fonte recuperada que o sustentasse."
            if removed == 1 else
            f"{removed} parágrafos foram retirados porque não indicavam uma fonte recuperada que os sustentasse."
        )
    if not audit.both_categories:
        only = "clássicas" if CLASSICAL in audit.categories else "contemporâneas"
        other = "contemporâneas" if only == "clássicas" else "clássicas"
        notices.append(f"O texto cita apenas fontes {only}; faltam as {other} para comparação.")
    notices.extend(audit.findings.notices())
    if audit.unsupported:
        notices.append(
            "Confissão ou autor que não aparece nos trechos citados; confira na obra: "
            f"{', '.join(audit.unsupported)}."
        )
    if audit.original_words:
        notices.append(
            "Há grego ou hebraico escrito pela IA que não está nos trechos recuperados. O aplicativo não o confere."
        )
    if audit.shortened:
        notices.append("O trecho final foi cortado por causa do tamanho.")
    return notices


def render_research(audit):
    """Monta o texto final; só o servidor escreve referências e endereços."""
    references = []
    for index in sorted(audit.cited):
        source = audit.sources[index - 1]
        references.append(
            f"[F{index}] {_safe_markdown_text(_source_title(source))} — {CATEGORY_LABELS[source.category]}; "
            f"{_safe_markdown_text(source.source)} — <{source.url}>\n\n"
            "Trecho inicial retornado pelo buscador (não é citação conferida): "
            f"{_safe_markdown_text(' '.join(source.content.split()[:18]))}…"
        )
    notices = _notices(audit)
    return (
        f"**Atenção — revisão humana obrigatória.** {RESEARCH_LIMITATION}\n\n"
        + (f"**Conferência automática.** {' '.join(notices)}\n\n" if notices else "")
        + f"{audit.body}\n\n### Referências Consultadas\n\n"
        + "\n\n".join(references)
    )
