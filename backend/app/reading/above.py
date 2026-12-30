"""The values above the table of a delivery sheet, found by code.

Each stands for a known label: after its `:`, in the next cell or below it. Below
the table only a strong label of a date counts. In doubt a value stays empty.
"""

import re
from collections.abc import Callable, Mapping
from datetime import date, time
from typing import Any

from app.reading.header import (
    ORDER_KEYS,
    At,
    Cell,
    Layout,
    _digits,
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
# Labels of the numbers, which may carry a number mark
_NUMBERED = {
    "number": set(
        "romaneio,romaneio entrega,documento,comprovante,guia,guia entrega,"
        "guia remessa,remessa,entrega,aviso".split(",")
    ),
    "order_number": ORDER_KEYS | {"ped", "pedido cliente"},
}
_NUMBER_LABELS = _NUMBERED["number"] | _NUMBERED["order_number"]
# A few letters at most, then a digit, with no space
_NUMBER_FORM = re.compile(r"[A-Za-z]{0,6}[-/.]?[0-9][A-Za-z0-9./-]*")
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
_WHOLE_IN_WORDS = re.compile(_IN_WORDS.pattern + r"(?: (?:de )?\d{2}(?:\d{2})?)?")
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


def _is_day(cell: Cell) -> bool:
    """A date or time cell, or a text that is a date and no more."""
    if isinstance(cell.value, date | time):
        return True
    text = cell.text.strip()
    words = " ".join(_words(text))
    return bool(_IN_NUMBERS.fullmatch(text) or _WHOLE_IN_WORDS.fullmatch(words))


def _never(cell: Cell) -> bool:
    """A date or a CNPJ: never a number. What is not to be trusted may be one."""
    if cell.value is None:
        return False
    return _is_day(cell) or sum(c.isdigit() for c in cell.text) == 14


def _may_number(cell: Cell) -> bool:
    if cell.value is None:
        return True
    return bool(_NUMBER_FORM.fullmatch(cell.text.strip())) and not _never(cell)


def _is_code(cell: Cell) -> bool:
    """A text of the number form with a letter: under `entrega`, it is no date."""
    lettered = any(c.isalpha() for c in cell.text)
    return isinstance(cell.value, str) and lettered and _may_number(cell)


def _may_stand(cell: Cell) -> bool:
    """Whether the cell may stand for a number label: it is no label of any kind."""
    key = label_key(cell.text.partition(":")[0])
    return _is_value(cell) and (cell.value is None or key not in _NUMBER_LABELS)


def _beside(merged: Any, at: At) -> At:
    wide = area(merged, *at)
    return at[0], (wide.max_col if wide else at[1]) + 1


def _stands(
    cells: Mapping[At, Cell],
    merged: Any,
    at: At,
    end: int,
    fits: Callable[[Cell], bool] = _may_date,
    valued: Callable[[Cell], bool] = _is_value,
) -> list[tuple[At, Cell]]:
    """What stands for the label at `at`, looking down to the row before `end`.

    `valued` says what is no label, `fits` what looks like the value sought.
    """
    _, colon, tail = cells[at].text.partition(":")
    if tail := tail.strip():
        return [(at, Cell(tail, tail))]
    found: list[tuple[At, Cell]] = []
    beside = _beside(merged, at)
    if (cell := cells.get(beside)) and valued(cell):
        found.append((beside, cell))
        if colon:
            return found
    wide = area(merged, *at)
    for row in range((wide.max_row if wide else at[0]) + 1, end):
        cell = cells.get((row, at[1]))
        if not cell or not valued(cell):
            break
        fit = fits(cell)
        if fit or not found:  # with nothing beside, the first one counts anyway
            found.append(((row, at[1]), cell))
        if not fit:
            break
    return found


def _field(
    at: At | None, cell: Cell | None, page: int, name: str = "delivered_on"
) -> ReadField:
    """What a cell that stands for a label holds. With `at` None, there is none."""
    value: str | None = None
    text = cell.text.strip() if cell else None  # None: empty, or hidden from a person
    if cell and cell.value is not None:
        if name != "delivered_on":
            value = text if _may_number(cell) else None
        elif isinstance(cell.value, date):
            value = cell.value.isoformat()[:10]
            text = cell.value.strftime("%d/%m/%Y")
        else:
            value = convert(name, cell.text)
    state = FieldState.found if value else FieldState.unclear
    return ReadField(
        name=name,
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
        key = label_key(head)
        sure = key in _STRONG
        if row > last:
            if sure:
                below += [
                    _field(where, one, page)
                    for where, one in _stands(cells, merged, at, end)
                    if _may_date(one)
                ]
            continue
        stands = _stands(cells, merged, at, first)
        found = [
            _field(where, one, page)
            for where, one in stands
            if not (key == "entrega" and _is_code(one))  # a sheet number
        ]
        if not stands and colon:
            beside = _beside(merged, at)
            empty.append(_field(beside, cells.get(beside), page))
        if sure:
            strong += found
        else:
            weak += map(_doubt, found) if row in others else found
    candidates = (strong or weak) + below
    if not candidates:
        return empty[0] if empty else _field(None, None, page)
    return _agreed(candidates)


def read_number(
    name: str, cells: Mapping[At, Cell], merged: Any, layout: Layout, page: int
) -> ReadField:
    """The sheet number or the order number, from the rows above the table."""
    if not layout.header_rows:
        return _field(None, None, page, name)
    end = layout.header_rows[0]
    found: list[tuple[ReadField, bool]] = []  # and whether it may be set aside
    empty: list[ReadField] = []  # labels with `:` and nothing that stands for them
    for at, cell in cells.items():
        head, colon, _ = cell.text.partition(":")
        key = label_key(head)
        if at[0] >= end or cell.value is None or key not in _NUMBERED[name]:
            continue
        stands = _stands(cells, merged, at, end, _may_number, _may_stand)
        others = [(where, one) for where, one in stands if not _never(one)]
        for where, one in others:
            # Under a title, a text with no digit is no rival of a number
            titled = not colon and one.value is not None and not _digits([one.text])
            found.append((_field(where, one, page, name), titled))
        dated = key == "entrega" and any(_is_day(one) for _, one in stands)
        if not others and colon and not dated:  # with a date, it labels a date
            beside = _beside(merged, at)
            where, other = stands[0] if stands else (beside, cells.get(beside))
            empty.append(_field(where, other, page, name))
    read = any(one.value for one, _ in found)
    candidates = [one for one, titled in found if not (read and titled)]
    if not candidates:
        return empty[0] if empty else _field(None, None, page, name)
    return _agreed(candidates)


def _agreed(candidates: list[ReadField]) -> ReadField:
    """The first candidate, or a doubt when they differ."""
    if len({one.value for one in candidates}) == 1:
        return candidates[0]
    return _doubt(candidates[0])
