"""The delivery date above the table of a delivery sheet, found by code.

It stands for a known label: after its `:`, in the next cell or below it. Below
the table only a strong label counts. In doubt the value stays empty.
"""

import re
from collections.abc import Mapping
from datetime import date
from typing import Any

from app.reading.header import (
    At,
    Cell,
    Layout,
    _words,
    area,
    get_column_letter,
    label_key,
)
from app.reading.values import convert
from app.schemas.cases import ReadField
from app.statuses import FieldState

# Labels of a delivery date, as `label_key` writes them; a weak one may date anything
_STRONG = set(
    "data entrega,entregue em,recebido em,data recebimento,entrega".split(",")
)
_WEAK = set("data,expedicao,data saida,saida em".split(","))
# `label_key` drops these, but with one of them a label asks for a number
_NUMBER_MARKS = set("n no nr num numero".split())
# Something like a date, with any year or none. A CNPJ is not one
_IN_NUMBERS = re.compile(
    r"(?<!\d)(?:\d{1,2}([/.-])\d{1,2}\1\d{2}(?:\d{2})?|\d{4}-\d{2}-\d{2}"
    r"|\d{1,2}/\d{1,2})(?![\d/])"
)
_IN_WORDS = re.compile(
    r"\b\d{1,2}o? (?:de )?(?:janeiro|fevereiro|marco|abril|maio|junho|julho|agosto|"
    r"setembro|outubro|novembro|dezembro|jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|"
    r"dez)\b"
)
# An order, a contract or an invoice: a weak date in its row may be its own
_OTHER_DOCUMENT = re.compile(
    r"\b(?:pedidos?|ped|ordem|oc|po|contrato|nf|nfe|fatura|"
    r"nota(?! (?:entrega|remessa)\b))\b"
)


def _is_date_label(text: str) -> bool:
    head = text.partition(":")[0]
    if _NUMBER_MARKS.intersection(_words(head)):
        return False
    return label_key(head) in _STRONG | _WEAK


def _dated(text: str) -> bool:
    words = " ".join(_words(text))
    return bool(_IN_NUMBERS.search(text) or _IN_WORDS.search(words))


def _may_date(cell: Cell) -> bool:
    return cell.value is None or isinstance(cell.value, date) or _dated(cell.text)


def _is_value(cell: Cell) -> bool:
    """Whether the cell may stand for a label: it is not a label itself."""
    if cell.value is None:  # not to be trusted: never skipped as a label
        return True
    head, colon, _ = cell.text.partition(":")
    if cell.text.rstrip().endswith(":") or _is_date_label(cell.text):
        return False
    worded = bool(colon) and any(c.isalpha() for c in head)
    return not worded or _dated(cell.text)


def _beside(merged: Any, at: At) -> At:
    wide = area(merged, *at)
    return at[0], (wide.max_col if wide else at[1]) + 1


def _stands(
    cells: Mapping[At, Cell], merged: Any, at: At, end: int
) -> list[tuple[At, Cell]]:
    """What stands for the label at `at`, looking down to the row before `end`."""
    _, colon, tail = cells[at].text.partition(":")
    if tail := tail.strip():
        return [(at, Cell(tail, tail))]
    found: list[tuple[At, Cell]] = []
    beside = _beside(merged, at)
    if (cell := cells.get(beside)) and _is_value(cell):
        found.append((beside, cell))
        if colon:
            return found
    wide = area(merged, *at)
    for row in range((wide.max_row if wide else at[0]) + 1, end):
        cell = cells.get((row, at[1]))
        if not cell or not _is_value(cell):
            break
        dated = _may_date(cell)
        if dated or not found:  # with nothing beside, the first one counts anyway
            found.append(((row, at[1]), cell))
        if not dated:
            break
    return found


def _field(at: At | None, cell: Cell | None, page: int) -> ReadField:
    """What a cell that stands for a label holds. With `at` None, there is none."""
    value: str | None = None
    text = cell.text.strip() if cell else None  # None: empty, or hidden from a person
    if cell and isinstance(cell.value, date):
        value = cell.value.isoformat()[:10]
        text = cell.value.strftime("%d/%m/%Y")
    elif cell and cell.value is not None:
        value = convert("delivered_on", cell.text)
    state = FieldState.found if value else FieldState.unclear
    return ReadField(
        name="delivered_on",
        value=value,
        original_text=text,
        state=state if at else FieldState.missing,
        page=page if at else None,
        boxes=None,
        cell=f"{get_column_letter(at[1])}{at[0]}" if at else None,
    )


def _doubt(field: ReadField) -> ReadField:
    return field.model_copy(update={"value": None, "state": FieldState.unclear})


def read_delivered_on(
    cells: Mapping[At, Cell], merged: Any, layout: Layout, page: int
) -> ReadField:
    """Two different candidates: neither is picked."""
    if not layout.header_rows:
        return _field(None, None, page)
    first, last = layout.header_rows[0], layout.header_rows[-1]
    end = max((row for row, _ in cells), default=0) + 1
    others = {
        row
        for (row, _), cell in cells.items()
        if _OTHER_DOCUMENT.search(label_key(cell.text))
    }
    strong: list[ReadField] = []
    weak: list[ReadField] = []
    below: list[ReadField] = []
    empty: list[ReadField] = []  # labels with `:` and nothing that stands for them
    for at, cell in cells.items():
        row = at[0]
        if cell.value is None or first <= row <= last or not _is_date_label(cell.text):
            continue
        head, colon, _ = cell.text.partition(":")
        sure = label_key(head) in _STRONG
        if row > last:
            if sure:
                below += [
                    _field(where, one, page)
                    for where, one in _stands(cells, merged, at, end)
                    if _may_date(one)
                ]
            continue
        found = [
            _field(where, one, page) for where, one in _stands(cells, merged, at, first)
        ]
        if not found and colon:
            beside = _beside(merged, at)
            empty.append(_field(beside, cells.get(beside), page))
        if sure:
            strong += found
        else:
            weak += map(_doubt, found) if row in others else found
    candidates = (strong or weak) + below
    if not candidates:
        return empty[0] if empty else _field(None, None, page)
    if len({one.value for one in candidates}) == 1:
        return candidates[0]
    return _doubt(candidates[0])
