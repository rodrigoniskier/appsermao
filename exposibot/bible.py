"""Texto bíblico e metadados para seleção guiada de passagens."""

import os
import re
import unicodedata

import requests

BASE_URL = "https://www.abibliadigital.com.br/api"
DEFAULT_VERSION = "nvi"

BOOK_CATALOG = [
    ("Gênesis", "gn", 50), ("Êxodo", "ex", 40), ("Levítico", "lv", 27),
    ("Números", "nm", 36), ("Deuteronômio", "dt", 34), ("Josué", "js", 24),
    ("Juízes", "jz", 21), ("Rute", "rt", 4), ("1 Samuel", "1sm", 31),
    ("2 Samuel", "2sm", 24), ("1 Reis", "1rs", 22), ("2 Reis", "2rs", 25),
    ("1 Crônicas", "1cr", 29), ("2 Crônicas", "2cr", 36), ("Esdras", "ed", 10),
    ("Neemias", "ne", 13), ("Ester", "et", 10), ("Jó", "job", 42),
    ("Salmos", "sl", 150), ("Provérbios", "pv", 31), ("Eclesiastes", "ec", 12),
    ("Cantares", "ct", 8), ("Isaías", "is", 66), ("Jeremias", "jr", 52),
    ("Lamentações", "lm", 5), ("Ezequiel", "ez", 48), ("Daniel", "dn", 12),
    ("Oseias", "os", 14), ("Joel", "jl", 3), ("Amós", "am", 9),
    ("Obadias", "ob", 1), ("Jonas", "jn", 4), ("Miqueias", "mq", 7),
    ("Naum", "na", 3), ("Habacuque", "hc", 3), ("Sofonias", "sf", 3),
    ("Ageu", "ag", 2), ("Zacarias", "zc", 14), ("Malaquias", "ml", 4),
    ("Mateus", "mt", 28), ("Marcos", "mc", 16), ("Lucas", "lc", 24),
    ("João", "jo", 21), ("Atos", "at", 28), ("Romanos", "rm", 16),
    ("1 Coríntios", "1co", 16), ("2 Coríntios", "2co", 13), ("Gálatas", "gl", 6),
    ("Efésios", "ef", 6), ("Filipenses", "fp", 4), ("Colossenses", "cl", 4),
    ("1 Tessalonicenses", "1ts", 5), ("2 Tessalonicenses", "2ts", 3),
    ("1 Timóteo", "1tm", 6), ("2 Timóteo", "2tm", 4), ("Tito", "tt", 3),
    ("Filemom", "fm", 1), ("Hebreus", "hb", 13), ("Tiago", "tg", 5),
    ("1 Pedro", "1pe", 5), ("2 Pedro", "2pe", 3), ("1 João", "1jo", 5),
    ("2 João", "2jo", 1), ("3 João", "3jo", 1), ("Judas", "jd", 1),
    ("Apocalipse", "ap", 22),
]

BOOK_NAMES_BY_ABBR = {abbr: name for name, abbr, _chapters in BOOK_CATALOG}
CHAPTERS_BY_ABBR = {abbr: chapters for _name, abbr, chapters in BOOK_CATALOG}

def _compact(raw):
    """Minúsculas, sem acentos, espaços, pontos ou ordinais: "1ª Coríntios" -> "1corintios"."""
    raw = raw.replace("ª", "").replace("º", "")
    decomposed = unicodedata.normalize("NFKD", raw.lower())
    return re.sub(r"[^a-z0-9]", "", decomposed)


# Nomes do catálogo entram automaticamente; aqui ficam só as outras formas usadas em português.
_EXTRA_ALIASES = {
    "job": "job", "salmo": "sl", "sal": "sl", "canticos": "ct", "canticodoscanticos": "ct",
    "cantico": "ct", "cantaresdesalomao": "ct", "atosdosapostolos": "at", "gen": "gn", "exo": "ex",
    "lev": "lv", "num": "nm", "deut": "dt", "jui": "jz", "esd": "ed", "neem": "ne", "est": "et",
    "prov": "pv", "ecl": "ec", "isa": "is", "jer": "jr", "lam": "lm", "eze": "ez", "dan": "dn",
    "zac": "zc", "mal": "ml", "hab": "hc", "mat": "mt", "mar": "mc", "luc": "lc", "rom": "rm",
    "1cor": "1co", "2cor": "2co", "gal": "gl", "efe": "ef", "fil": "fp", "fl": "fp", "col": "cl",
    "1tes": "1ts", "2tes": "2ts", "1tim": "1tm", "2tim": "2tm", "tit": "tt", "flm": "fm",
    "heb": "hb", "tia": "tg", "1ped": "1pe", "2ped": "2pe", "jud": "jd", "apo": "ap", "apoc": "ap",
    "1cron": "1cr", "2cron": "2cr", "1sam": "1sm", "2sam": "2sm",
}
BOOK_ABBREVIATIONS = {
    **_EXTRA_ALIASES,
    **{_compact(name): abbr for name, abbr, _chapters in BOOK_CATALOG if abbr != "job"},
    # Por último: "jo" sem acento é João; "Jó" é tratado antes de remover o acento.
    **{abbr: abbr for _name, abbr, _chapters in BOOK_CATALOG},
}

# Aceita "João 3:16", "João 3.16" e "Jo 3,16", formas usuais nas Bíblias em português.
REFERENCE_RE = re.compile(
    r"^\s*(?P<book>(?:[1-3]\s*[ªº]?\s*|I{1,3}\s+)?[A-Za-zÀ-ÿ]+(?:\s+[A-Za-zÀ-ÿ]+){0,2}\.?)\s*"
    r"(?P<chapter>[0-9]{1,3})"
    r"(?:\s*[:.,]\s*(?P<v_start>[0-9]{1,3})(?:\s*[-–—]\s*(?P<v_end>[0-9]{1,3}))?)?\s*$"
)


def catalog():
    return [
        {"name": name, "abbr": abbr, "chapters": chapters}
        for name, abbr, chapters in BOOK_CATALOG
    ]


def _normalize_book(raw):
    raw = raw.strip()
    if raw.rstrip(".").lower() == "jó":
        return "job"
    roman = re.match(r"(I{1,3})\s+(.+)$", raw)
    if roman:
        raw = f"{len(roman.group(1))}{roman.group(2)}"
    return BOOK_ABBREVIATIONS.get(_compact(raw))


def parse_reference(reference):
    if not isinstance(reference, str) or not reference or len(reference) > 255:
        return None
    match = REFERENCE_RE.match(reference)
    if not match:
        return None
    book = _normalize_book(match.group("book"))
    if not book:
        return None
    chapter = int(match.group("chapter"))
    v_start = int(match.group("v_start")) if match.group("v_start") else None
    v_end = int(match.group("v_end")) if match.group("v_end") else v_start
    if CHAPTERS_BY_ABBR[book] == 1 and chapter > 1 and v_start is None:
        # Livro de um só capítulo: "Judas 3" é o versículo 3.
        chapter, v_start, v_end = 1, chapter, chapter
    if not 1 <= chapter <= CHAPTERS_BY_ABBR[book]:
        return None
    if v_start is not None and not 1 <= v_start <= v_end <= 176:
        return None
    return book, chapter, v_start, v_end


def canonical_reference(book_abbr, chapter, v_start=None, v_end=None):
    name = BOOK_NAMES_BY_ABBR.get(book_abbr)
    if not name:
        return None
    ref = f"{name} {int(chapter)}"
    if v_start:
        ref += f":{int(v_start)}"
        if v_end and int(v_end) != int(v_start):
            ref += f"-{int(v_end)}"
    return ref


def fetch_chapter(book, chapter, version=DEFAULT_VERSION, timeout=6):
    if book not in CHAPTERS_BY_ABBR:
        return None
    try:
        chapter = int(chapter)
    except (ValueError, TypeError):
        return None
    if not 1 <= chapter <= CHAPTERS_BY_ABBR[book] or version not in {"nvi", "acf", "ra", "kjv", "bbe"}:
        return None
    headers = {}
    token = os.getenv("BIBLE_API_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = requests.get(
            f"{BASE_URL}/verses/{version}/{book}/{int(chapter)}",
            headers=headers,
            timeout=timeout,
            allow_redirects=False,
        )
        response.raise_for_status()
        if response.status_code != 200:
            return None
        data = response.json()
        if not isinstance(data, dict):
            return None
        verses = data.get("verses")
        if not isinstance(verses, list) or not 1 <= len(verses) <= 176:
            return None
        validated = []
        last = 0
        for item in verses:
            if not isinstance(item, dict):
                return None
            number = item.get("number")
            content = item.get("text")
            if (type(number) is not int or not last < number <= 176
                    or not isinstance(content, str) or not content.strip() or len(content) > 8000):
                return None
            validated.append({"number": number, "text": content})
            last = number
        # Missing verse numbers can be legitimate in a translation; do not silently
        # present an incomplete interval as the complete selected passage below.
        return {
            "version": version.upper(),
            "book": book,
            "chapter": chapter,
            "verses": validated,
        }
    except (requests.RequestException, ValueError, TypeError, KeyError):
        return None


def fetch_passage(reference, version=DEFAULT_VERSION, timeout=6):
    parsed = parse_reference(reference)
    if not parsed:
        return None
    book, chapter, v_start, v_end = parsed
    chapter_data = fetch_chapter(book, chapter, version=version, timeout=timeout)
    if not chapter_data:
        return None
    verses = chapter_data["verses"]
    if v_start is not None:
        verses = [v for v in verses if v_start <= v["number"] <= v_end]
        if [v["number"] for v in verses] != list(range(v_start, v_end + 1)):
            return None
    text = "\n".join(f"{v['number']}. {v['text']}" for v in verses)
    return {"version": version.upper(), "text": text}
