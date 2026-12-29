"""The delivery date above the table of a delivery sheet, found by code.

Only a date cell beside a label is read. In doubt the value stays empty.
"""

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
from app.schemas.cases import ReadField
from app.statuses import FieldState

# Labels of a delivery date, as `label_key` writes them
_LABELS = set(
    "data entrega,entregue em,recebido em,data recebimento,entrega,data,"
    "expedicao,data saida,saida em".split(",")
)
# `label_key` drops these, but with one of them a label asks for a number
_NUMBER_MARKS = set("n no nr num numero".split())


def _is_label(text: str) -> bool:
    if not text.rstrip().endswith(":") or _NUMBER_MARKS.intersection(_words(text)):
        return False
    return label_key(text) in _LABELS


def _field(cells: Mapping[At, Cell], at: At | None, page: int) -> ReadField:
    """What the cell beside a label holds. With `at` None, there is no label."""
    cell = cells.get(at) if at else None  # None: empty, or hidden from a person
    value: str | None = None
    text = cell.text if cell else None
    if cell and isinstance(cell.value, date):
        value = cell.value.isoformat()[:10]
        text = cell.value.strftime("%d/%m/%Y")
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


def read_delivered_on(
    cells: Mapping[At, Cell], merged: Any, layout: Layout, page: int
) -> ReadField:
    """From the rows above the header. Two different candidates: neither is picked."""
    end = layout.header_rows[0] if layout.header_rows else 0
    found: list[ReadField] = []
    for (row, column), cell in cells.items():
        if row < end and _is_label(cell.text):
            wide = area(merged, row, column)
            beside = (row, (wide.max_col if wide else column) + 1)
            found.append(_field(cells, beside, page))
    if not found:
        return _field(cells, None, page)
    if len({one.value for one in found}) == 1:
        return found[0]
    return found[0].model_copy(update={"value": None, "state": FieldState.unclear})
