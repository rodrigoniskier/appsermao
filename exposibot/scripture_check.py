"""Conferência automática das citações escritas pela IA contra a Bíblia Livre do aplicativo.

O que é conferido de fato: a referência existe? O trecho entre aspas, ligado a uma referência com
versículo, tem as palavras daquele versículo? O que não confere continua visível, mas marcado, com o
texto verdadeiro ao lado. Grego, hebraico e o que se atribui a confissões e autores não têm base local
para conferência: aqui só se verifica se aparecem nos trechos recuperados, e a tela avisa.
"""

import re
import unicodedata
from dataclasses import dataclass, field

from exposibot import bible
from exposibot.schemas import SermonOutline, strip_point_number

# Abaixo disso, quase nenhuma palavra do trecho citado está no versículo. Medido com citações reais de
# outras traduções (ficam acima, salvo frases muito curtas) e com versículos trocados (96% ficam abaixo).
MIN_OVERLAP = 0.3
MAX_VERSE_CHARS = 260

_SPACE = r"[ \t\u00a0\u202f\u2009]*"
_HYPHEN = r"[-\u2010\u2011\u2012\u2013\u2014]"
_REFERENCE = re.compile(
    r"(?<![\w/.-])(?P<book>(?:(?:[1-3]" + _SPACE + r"[ªº]?|I{1,3}(?=[ \u00a0\u202f]))" + _SPACE + r")?"
    r"(?:Cântico dos Cânticos|Cânticos? dos Cânticos|Atos dos Apóstolos|[A-ZÀ-Þ][A-Za-zÀ-ÿ]{1,17}))\.?" + _SPACE +
    r"(?P<chapter>\d{1,3})" + _SPACE + r"(?P<sep>[:.,])" + _SPACE + r"(?P<start>\d{1,3})"
    r"(?:" + _SPACE + _HYPHEN + _SPACE + r"(?P<end>\d{1,3})(?!" + _SPACE + r"[:.]\d))?(?!\d|:\d)"
)
# Abreviaturas que também são palavras comuns: só valem com dois-pontos ("Os 6:3", nunca "Os 12.5").
_COMMON_WORDS = {"os", "na", "ex", "et", "am", "at", "ap", "ne"}
_QUOTE = re.compile(r"“([^“”\n]{6,600})”|\"([^\"\n]{6,600})\"|«([^«»\n]{6,600})»")
_SAYS = (
    r"(?:(?:que\s+)?(?:diz|afirma|declara|ensina|registra|proclama|anuncia|promete|ordena|l[êe][- ‑]se)(?:\s+que)?)"
)
# "Isaías 45:22 (“...”)", "Isaías 45:22: “...”", "Isaías 45:22 diz: “...”"
_REF_TO_QUOTE = re.compile(r"[\s*_]*[)\]]?[\s*_]*[,:(–—-]?[\s*_]*(?:" + _SAYS + r"\s*[:,]?\s*)?\(?[\s*_]*", re.I)
# "“...” (Isaías 45:22)", "“...” – Isaías 45:22", "“...”, em Isaías 45:22"
_QUOTE_TO_REF = re.compile(r"[\s*_]*[.,;]?[\s*_]*[(\[–—-]?[\s*_]*(?:(?:em|segundo|conforme|de|cf\.?|cfr\.?|ver|veja|compare)\s+[*_]*)?", re.I)
# "(Is 45:22; Am 5:4)": a citação pode ser de qualquer uma das referências da lista.
_NEXT_IN_LIST = re.compile(r"[\s*_]*(?:[;,]|\be\b)[\s*_]*(?:(?:cf\.?|ver|veja)\s+[*_]*)?", re.I)

_STOPWORDS = set(
    "a o as os um uma uns umas de da do das dos em no na nos nas por pelo pela pelos pelas para pra com sem e "
    "ou mas que se quem qual quais como quando onde porque pois porem entao tambem ja nao nem ao aos este esta "
    "esse essa aquele aquela isto isso aquilo eu tu ele ela nos vos eles elas me te lhe lhes meu minha teu tua "
    "seu sua seus suas nosso nossa vosso vossa ser sao foi era sou es somos sois seja sejam foram eram estar "
    "estao ha tem tenha tenham todo toda todos todas tudo sobre ate entre mais muito tal assim eis dele dela "
    "deles delas nele nela neles nelas vossos vossas meus minhas teus tuas voce voces".split()
)
_ORIGINAL_SCRIPT = re.compile(r"[\u0370-\u03ff\u1f00-\u1fff\u0590-\u05ff]+")
# Nome que aparece na análise -> como ele aparece em fontes em português ou inglês.
_AUTHORITIES = {
    "Westminster": "westminster", "Heidelberg": "heidelberg", "Dort": "dord?t", "Confissão Belga": "belgic|belga",
    "Calvino": "calvin", "Lutero": "luther|lutero", "Agostinho": "augustin|agostinho", "Warfield": "warfield",
    "Vos": r"\bvos\b", "Bavinck": "bavinck", "Berkhof": "berkhof", "Hodge": "hodge", "Owen": r"\bowen\b",
    "Spurgeon": "spurgeon", "Kuyper": "kuyper", "Turretini": "turret+in", "Edwards": "edwards",
    "Carson": "carson", "Beale": "beale",
}


@dataclass
class Findings:
    """Resultado da conferência, para os avisos da tela. Sem o texto da análise."""

    wrong: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    loose: list = field(default_factory=list)

    @property
    def marked(self):
        return len(self.wrong) + len(self.missing)

    def notices(self):
        result = []
        if self.wrong:
            result.append(
                "1 citação bíblica não confere com o versículo indicado e foi marcada no texto."
                if len(self.wrong) == 1 else
                f"{len(self.wrong)} citações bíblicas não conferem com o versículo indicado e foram marcadas no texto."
            )
        if self.missing:
            result.append(f"Referência que não existe, marcada no texto: {_listed(self.missing)}.")
        if self.loose:
            result.append(
                "Citação com palavras diferentes das da Bíblia Livre (pode ser outra tradução ou paráfrase); "
                f"compare antes de usar: {_listed(self.loose)}."
            )
        return result


def _listed(items, limit=6):
    unique = list(dict.fromkeys(items))
    return "; ".join(unique[:limit]) + (f" e mais {len(unique) - limit}" if len(unique) > limit else "")


def _plain(text):
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _words(text):
    return re.findall(r"[a-z]+", _plain(text))


def _content_words(text):
    return {word for word in _words(text) if len(word) > 2 and word not in _STOPWORDS}


def _same_root(first, second):
    if first == second:
        return True
    shortest, longest = sorted((len(first), len(second)))
    common = 0
    while common < shortest and first[common] == second[common]:
        common += 1
    return common >= 3 and common >= 0.6 * shortest and common >= 0.45 * longest


def overlap(quote, verse):
    """Parte das palavras do trecho citado que está no versículo; None quando não dá para julgar."""
    quoted, actual = _content_words(quote), _content_words(verse)
    if len(quoted) < 2:
        return None
    return sum(any(_same_root(word, other) for other in actual) for word in quoted) / len(quoted)


def _literal(quote, verse):
    haystack = f" {' '.join(_words(verse))} "
    pieces = [" ".join(_words(piece)) for piece in re.split(r"…|\.{3}|\[[^\]]*\]", quote)]
    return all(f" {piece} " in haystack for piece in pieces if piece)


def _verses(book, chapter, start, end):
    data = bible.fetch_chapter(book, chapter)
    if not data:
        return None
    return [verse["text"] for verse in data["verses"] if start <= verse["number"] <= end]


def _read_reference(match):
    """Devolve (livro, capítulo, início, fim, posição do início) ou None quando não é referência."""
    raw, offset = match["book"], match.start()
    book = bible._normalize_book(raw)
    chapter, start = int(match["chapter"]), int(match["start"])
    numbered = re.match(r"(?:[1-3]" + _SPACE + r"[ªº]?|I{1,3})" + _SPACE, raw)
    if numbered and (not book or chapter > bible.CHAPTERS_BY_ABBR[book]):
        # "nos versos 1 e 2 João 3:16 diz": o número não faz parte do nome do livro.
        plain = bible._normalize_book(raw[numbered.end():])
        if plain:
            book, offset = plain, offset + numbered.end()
    if not book:
        return None
    if match["sep"] != ":" and _plain(raw) in _COMMON_WORDS:
        return None
    end = int(match["end"]) if match["end"] else start
    return (book, chapter, start, end, offset) if 1 <= start <= end else None


def _missing_reason(book, chapter, start, end):
    name, chapters = bible.BOOK_NAMES_BY_ABBR[book], bible.CHAPTERS_BY_ABBR[book]
    if not 1 <= chapter <= chapters:
        return f"{name} tem {chapters} capítulo{'s' if chapters > 1 else ''}"
    data = bible.fetch_chapter(book, chapter)
    if data and end > len(data["verses"]):
        return f"{name} {chapter} tem {len(data['verses'])} versículos"
    return None


def _clip(text):
    text = " ".join(text.split()).strip("“”\" ")
    text = re.sub(r"[“”\"\[\]]", "", text)
    return text if len(text) <= MAX_VERSE_CHARS else text[:MAX_VERSE_CHARS].rsplit(" ", 1)[0] + "…"


def check_text(text, findings, bold=False):
    """Marca no próprio texto a citação que não confere e a referência que não existe."""
    if not isinstance(text, str) or not text:
        return text
    # "Jo 3, 16" pode ser versículo ou lista de capítulos: serve para conferir, nunca para dizer que não existe.
    references, comma = [], set()
    for match in _REFERENCE.finditer(text):
        found = _read_reference(match)
        if found:
            references.append((*found, match.end()))
            if match["sep"] == ",":
                comma.add(match.end())
    if not references:
        return text

    quotes = [(m.start(), m.end(), next(group for group in m.groups() if group)) for m in _QUOTE.finditer(text)]
    marks, used = [], set()

    def mark(position, note):
        # Depois do fecho de negrito ou itálico; dentro de um negrito ainda aberto, sem outro negrito.
        opened = text.count("**", 0, position) % 2 or text[:position].count("*") % 2
        if opened:
            closing = re.match(r"\*{1,3}", text[position:])
            position, opened = position + (closing.end() if closing else 0), not closing
        marks.append((position, f" **[{note}]**" if bold and not opened else f" [{note}]"))

    for book, chapter, start, end, begins, ends in references:
        label = bible.canonical_reference(book, chapter, start, end)
        reason = _missing_reason(book, chapter, start, end)
        if reason and ends in comma:
            continue
        if reason:
            findings.missing.append(f"{label} ({reason})")
            mark(ends, f"referência não existe: {reason}")
            continue
        verses = _verses(book, chapter, start, end)
        if not verses:
            continue
        verse = " ".join(verses)
        for index, (quote_start, quote_end, quote) in enumerate(quotes):
            if index in used or len(_words(quote)) < 3:
                continue
            after = quote_start >= ends and _REF_TO_QUOTE.fullmatch(text[ends:quote_start])
            before = quote_end <= begins and _QUOTE_TO_REF.fullmatch(text[quote_end:begins])
            if not (after or before):
                continue
            score = overlap(quote, verse)
            if score is None or _literal(quote, verse):
                used.add(index)
                continue
            if after and score < MIN_OVERLAP and _belongs_to_next(text, quote_end, quote, references):
                continue
            if before and score < MIN_OVERLAP and _in_listed_references(text, quote, ends, references):
                used.add(index)
                continue
            used.add(index)
            if score < MIN_OVERLAP:
                findings.wrong.append(label)
                mark(quote_end, f"não confere com {label}, que na Bíblia Livre diz: “{_clip(verse)}”")
            else:
                findings.loose.append(label)
    for position, note in sorted(marks, reverse=True):
        text = text[:position] + note + text[position:]
    return text


def _belongs_to_next(text, quote_end, quote, references):
    """"Is 45:22, “...” (Am 5:4)": o trecho entre duas referências pode ser da segunda."""
    for book, chapter, start, end, begins, _ends in references:
        if begins >= quote_end and _QUOTE_TO_REF.fullmatch(text[quote_end:begins]):
            verses = _verses(book, chapter, start, end)
            return bool(verses)
    return False


def _in_listed_references(text, quote, position, references):
    """A citação é de outra referência da mesma lista?"""
    for book, chapter, start, end, begins, ends in references:
        if begins >= position and _NEXT_IN_LIST.fullmatch(text[position:begins]):
            score = overlap(quote, " ".join(_verses(book, chapter, start, end) or []))
            if score is not None and score >= MIN_OVERLAP:
                return True
            position = ends
    return False


def original_words_without_source(text, sources):
    """Palavras em grego ou hebraico que não estão em nenhum trecho recuperado."""
    known = {_plain(word) for source in sources for word in _ORIGINAL_SCRIPT.findall(f"{source.title} {source.content}")}
    found = [word for word in _ORIGINAL_SCRIPT.findall(text) if len(word) > 1]
    return list(dict.fromkeys(word for word in found if _plain(word) not in known))


def authorities_without_source(paragraph, cited_sources):
    """Confissões e autores citados no parágrafo que os trechos indicados por ele não mencionam."""
    evidence = " ".join(f"{source.source} {source.title} {source.content}" for source in cited_sources)
    # Maiúsculas importam: "Vos" é autor, "vos" é pronome.
    return [
        name for name, pattern in _AUTHORITIES.items()
        if re.search(rf"\b{name}\b", paragraph) and not re.search(pattern, evidence, re.I)
    ]


_AI_NUMBER = re.compile(r"^\s*(?:(?:ponto|t[oó]pico)\s+(?:\d{1,2}|[IVX]{1,4})\s*[:.)–—-]\s*|[IVX]{1,4}\s*[.)–—-]\s+(?=[^\W\d_]))", re.I)


def review_outline(outline, reference):
    """Confere o esboço sugerido pela IA; devolve (esboço, avisos)."""
    findings, notices = Findings(), []
    reviewed = {key: check_text(value, findings) if key != "topicos" else value for key, value in outline.items()}
    reviewed["topicos"] = [
        {key: check_text(value, findings) if key != "texto_base" else value for key, value in point.items()}
        for point in outline["topicos"]
    ]
    for point in reviewed["topicos"]:
        point["titulo"] = strip_point_number(_AI_NUMBER.sub("", strip_point_number(point["titulo"])))
    try:
        SermonOutline.model_validate(reviewed)
    except ValueError:
        # Com as marcas, algum campo passaria do limite e o sermão não salvaria.
        reviewed = {**outline, "topicos": [dict(point) for point in outline["topicos"]]}
        notices.append("Há citação bíblica no esboço que não foi marcada; confira todas.")
    if _repeats_passage(reviewed["fcd"], reference):
        reviewed["fcd"] = ""
        notices.append(
            "O FCD ficou em branco porque a IA repetiu o versículo em vez de descrever a condição humana."
        )
    return reviewed, notices + findings.notices()


def _repeats_passage(fcd, reference):
    """O campo só reescreve um ou dois versículos vizinhos da passagem?"""
    passage = bible.fetch_passage(reference)
    if not passage or len(_content_words(fcd)) < 4:
        return False
    verses = passage["text"].split("\n")
    return any(
        overlap(fcd, " ".join(verses[index:index + 2])) >= 0.8 for index in range(max(1, len(verses) - 1))
    )
