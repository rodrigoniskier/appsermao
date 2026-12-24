"""Gera exposibot/data/biblia_livre/*.json a partir do repositório oficial da Bíblia Livre.

Só é necessário para atualizar a edição que acompanha o aplicativo; o servidor nunca executa isto.

    git clone https://github.com/blivre/BibliaLivre /caminho/BibliaLivre
    python -m scripts.gerar_biblia_livre /caminho/BibliaLivre

O texto sagrado não é reescrito. Saem apenas notas de rodapé, títulos dos salmos, remissões e
marcadores de formatação; espaços e uns poucos erros de digitação da marcação são normalizados.
"""

import json
import re
import sys
from pathlib import Path

from exposibot.bible import BOOK_CATALOG

DESTINATION = Path(__file__).resolve().parents[1] / "exposibot" / "data" / "biblia_livre"

# Arquivos do repositório oficial, na mesma ordem de BOOK_CATALOG.
SOURCE_FILES = (
    "gen exod lev num deut jos juiz rute 1sa 2sa 1rs 2rs 1crn 2crn esd nee est jo sal prov ecl cant "
    "isa jer lam eze dan ose joel amos oba jon miq naum hab sof ageu zac mal mat mar luc joao atos "
    "rom 1cor 2cor gal efes fil col 1tes 2tes 1tim 2tim tito flm heb tiag 1ped 2ped 1joao 2joao "
    "3joao jud apo"
).split()

# Marcação quebrada no original: (arquivo, trecho exato, trecho corrigido).
SOURCE_FIXES = (
    ("mar", "estivesse com ele.\nPorém \nJesus \n", "estivesse com ele.\n\\v Mc.5.19\nPorém \nJesus \n"),
    ("luc", "N4: ninguém há\n*fn\n", "N4: ninguém há\n\\*fn\n"),
    ("luc", "Lit. tomando-o\n\\fn\n", "Lit. tomando-o\n\\*fn\n"),
    ("luc", "Jesus\n*added\n", "Jesus\n\\*added\n"),
    ("joao", "que é meu, e \n\\added \n o\n\\*added\n anunciará", "que é meu, e o anunciará"),
    ("sal", "\\*added,\n\\fn\n, nem saídas \n\\added\n ao cativeiro,\n", "\\*added\n, nem saídas ao cativeiro,\n"),
    ("mar", "é semelhante\n}”.", "é semelhante\n”."),
    ("1cor", "\n\\added\nOu: perfeito\n\\*added\n", "\n"),
    ("jos", "Israel:;somente", "Israel: somente"),
    ("rom", "Jesus}\n Cristo", "Jesus Cristo"),
    ("mat", ",\nperseguem”. Comparar com Lucas 6:27,28", ","),
)

# O original traz só a nota crítica, sem o texto do versículo.
EMPTY_VERSES = {("at", 28, 29): "[A Bíblia Livre registra este versículo apenas em nota, sem o texto.]"}

_CLITIC = r"(?:l?[oa]s?|n[oa]s?|lhes?|me|te|se|vos|nos)"


def clean(text):
    text = re.sub(r"\\psalm-title\b.*?\\\*psalm-title", "", text, flags=re.S)
    text = re.sub(r"\\fn\b.*?\\\*fn", "", text, flags=re.S)
    text = re.sub(r"\\ref\b.*?\\\*ref", "", text, flags=re.S)
    text = re.sub(r"\n?\\\*?added\b *\n?", "\0", text)
    text = re.sub(r"(?<=[a-zà-ÿ])\0+(?=[A-ZÀ-Þ])", " ", text).replace("\0", "")
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r" ([,.;:?!”’)])", r"\1", text)
    text = text.replace(",,", ",")
    text = re.sub(r"([(“‘]) ", r"\1", text)
    text = re.sub(r"([,;:.?!])(?=[A-Za-zÀ-ÿ])", r"\1 ", text)
    text = re.sub(rf"(?<=[a-zà-ÿ]) -({_CLITIC})\b", r"-\1", text)
    text = re.sub(rf"(?<=[a-zà-ÿ])- ({_CLITIC}|dia|Has|Heres|Poderoso)\b", r"-\1", text)
    for typo, fixed in (("tamb~em", "também"), ("a s carnes", "as carnes"), ("d´água", "d’água"), ("de de seu", "de seu")):
        text = text.replace(typo, fixed)
    return re.sub(r"\b([Ee]is que) que\b", r"\1", text)


def convert(source, abbr, chapters, path):
    text = path.read_text(encoding="utf-8-sig").replace("\r", "")
    for name, before, after in SOURCE_FIXES:
        if name == source:
            if text.count(before) != 1:
                raise SystemExit(f"{path.name}: correção não se aplica mais: {before!r}")
            text = text.replace(before, after)
    result = [[] for _ in range(chapters)]
    for block in re.split(r"^\\v ", text, flags=re.M)[1:]:
        head, _, body = block.partition("\n")
        match = re.fullmatch(r"\s*\S+\.(\d+)\.(\d+)\s*", head)
        if not match:
            raise SystemExit(f"{path.name}: versículo sem número: {head!r}")
        chapter, verse = int(match[1]), int(match[2])
        if verse != len(result[chapter - 1]) + 1:
            raise SystemExit(f"{path.name}: sequência interrompida em {chapter}:{verse}")
        content = clean(body) or EMPTY_VERSES.get((abbr, chapter, verse), "")
        if not content or re.search(r"[\\*{}<>\d\0]", content):
            raise SystemExit(f"{path.name}: marcação não tratada em {chapter}:{verse}: {content!r}")
        result[chapter - 1].append(content)
    if not all(result):
        raise SystemExit(f"{path.name}: capítulo vazio")
    return result


def main(repository):
    source_dir = Path(repository) / "textos" / "f4" / "tr"
    DESTINATION.mkdir(parents=True, exist_ok=True)
    total = 0
    for source, (_name, abbr, chapters) in zip(SOURCE_FILES, BOOK_CATALOG, strict=True):
        data = convert(source, abbr, chapters, source_dir / f"{source}.txt")
        total += sum(map(len, data))
        (DESTINATION / f"{abbr}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=0) + "\n", encoding="utf-8", newline="\n",
        )
    print(f"{len(BOOK_CATALOG)} livros, {total} versículos em {DESTINATION}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
