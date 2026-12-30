"""The price lines of a contract, each read only from one of two closed forms."""

import re
from collections import Counter
from dataclasses import dataclass

from app.reading.fields import _END, Line, _field, _no_value
from app.reading.pdf import normalize
from app.reading.search import _AFTER, _BEFORE, Place, Text
from app.schemas.cases import ReadField
from app.statuses import DocumentType
from app.truth import FIELD_NAMES

_CLAUSE = r"(?P<clause>\d+\.\d+|[IVXLC]+-[a-z])"
_PRICE = r"(?P<unit_price>(?:\d{1,3}(?:\.\d{3})+|\d+),\d{1,4})"
# A table: its header, one whole line for each row, and what ends it on a page
_HEADER = re.compile(
    r"Cláusula Código Descrição Preço unitário \(R\$\)".replace(" ", "[ \t]")
)
_ROW = re.compile(rf"{_CLAUSE}[ \t](?P<item>\S+)[ \t](?P<description>.+?)[ \t]{_PRICE}")
_TABLE_END = re.compile(r"Cláusula[ \t]|ANEXO")
# A sentence, over lines of one page. Its description never runs into another price
_WORDS = (
    rf"(?<![^\n\f]){_CLAUSE}\. O item (?P<item>\S+) "
    r"\((?P<description>(?:(?!R\$|O\s+item\b)[^\f])+?)\) "
    rf"é fornecido ao preço unitário de R\$ {_PRICE}\.(?!\S)"
)
_SENTENCE = re.compile(_WORDS.replace(" ", r"[^\S\f]+"))
_MONEY = re.compile(r"R\$|\d,\d\d")


@dataclass(frozen=True)
class _Row:
    """A price line as the page writes it."""

    span: tuple[int, int]  # in the text
    starts: dict[str, int]  # where each of its parts starts
    words: dict[str, str]  # each part, with single spaces
    table: bool


def _key(value: str | None) -> str:
    return " ".join(normalize(value or "").split())


def _row(found: re.Match[str], at: int = 0, table: bool = False) -> _Row:
    parts = found.groupdict()
    return _Row(
        (at + found.start(), at + found.end()),
        {name: at + found.start(name) for name in parts},
        {name: _key(part) for name, part in parts.items()},
        table,
    )


def _rows(text: str) -> list[_Row]:
    rows = [_row(found) for found in _SENTENCE.finditer(text)]
    at = 0
    for page in text.split("\f"):
        table = False
        for line in page.split("\n"):
            if _HEADER.fullmatch(line):
                table = True
            elif _TABLE_END.match(line):
                table = False
            elif table and (found := _ROW.fullmatch(line)):
                rows.append(_row(found, at, table))
            at += len(line) + 1
    return sorted(rows, key=lambda row: row.span)


def _named(line: Line, row: _Row) -> tuple[str | None, str | None] | None:
    """The code and the description of an answer line that names this row, without a
    clause number that came with them. The description only when both name it."""
    item, description = line["item"], line["description"]
    clause, code = row.words["clause"], row.words["item"]
    words = _key(item).split()
    if words == [clause]:  # the code then leads the description, and both must agree
        item, _, description = (description or "").partition(" ")
        if _key(description) != row.words["description"]:
            return None
    elif words == [clause, code]:
        item = (item or "").split()[-1]
    if _key(item) != code:
        return None
    full = _key(description) == row.words["description"]
    return item, description if full else None


def _doubted(text: str, rows: list[_Row]) -> set[str]:
    """The codes that also stand, outside the forms, in a sentence with money."""
    outside, at = [], 0
    for row in rows:
        outside.append(text[at : row.span[0]])
        at = row.span[1]
    sentences = _END.split("\0".join([*outside, text[at:]]))
    priced = [sentence for sentence in sentences if _MONEY.search(sentence)]
    return {
        code
        for code in (row.words["item"] for row in rows)
        if any(re.search(_BEFORE + re.escape(code) + _AFTER, s) for s in priced)
    }


def _cut(place: Place, text: Text) -> bool:
    """Whether a description goes on below: a line starts at its left edge."""
    half = 0.5 * place.size
    starts = [word.chars[0] for word in text.words if word.page == place.page]
    return any(
        half < place.y - below.y <= 2 * place.size
        and abs(below.box[0] - place.x) <= 0.2 * place.size  # letters differ a little
        and not any(
            abs(c.y - below.y) <= half and c.box[0] < below.box[0] for c in starts
        )
        for below in starts
    )


def _shown(
    values: dict[str, str | None], row: _Row, text: Text
) -> dict[str, tuple[str, Place]]:
    """The values that a row shows, each at the very place where it has it."""
    shown: dict[str, tuple[str, Place]] = {}
    for name, value in values.items():
        places = text.find(value, amount=name == "unit_price")
        place = next((p for p in places if p.span[0] == row.starts[name]), None)
        if value and place:
            shown[name] = value, place
    if row.table and "description" in shown and _cut(shown["description"][1], text):
        del shown["description"]
    return shown


def locate_lines(lines: list[Line], text: Text) -> list[ReadField]:
    """The fields of the lines of the answer, and then of each price line of the page
    that none of them names. The clause is not read yet."""
    rows = _rows(text.text)
    codes = Counter(row.words["item"] for row in rows)
    doubted = _doubted(text.text, rows)
    names = FIELD_NAMES[DocumentType.contract].lines
    fields: list[ReadField] = []
    named: set[tuple[int, int]] = set()
    for number, line in enumerate(lines, start=1):
        matches = [(row, match) for row in rows if (match := _named(line, row))]
        named.update(row.span for row, _ in matches)
        shown: dict[str, tuple[str, Place]] = {}
        # A code on more than one row or sentence leaves all of its line in doubt
        if len(matches) == 1 and codes[matches[0][0].words["item"]] == 1:
            row, (item, description) = matches[0]
            values = {"item": item, "description": description}
            price = (line["unit_price"] or "").removeprefix("R$ ")
            in_doubt = row.words["item"] in doubted
            if _key(price) == row.words["unit_price"] and not in_doubt:
                values["unit_price"] = price
            shown = _shown(values, row, text)
        for name in names:
            field = f"lines.{number}.{name}"
            fields.append(
                _field(field, *shown[name]) if name in shown else _no_value(field)
            )
    left_out = len(rows) - len(named)
    return fields + [
        _no_value(f"lines.{number}.{name}")
        for number in range(len(lines) + 1, len(lines) + left_out + 1)
        for name in names
    ]
