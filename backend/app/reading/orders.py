"""The orders that a column of the table of a delivery sheet holds, found by code.

In doubt a value stays unclear, and no value of such a column is left with no sign.
"""

import re
from collections.abc import Mapping

from app.reading.above import _doubt, _field
from app.reading.header import (
    _ORDER,
    ORDER_KEYS,
    At,
    Cell,
    _digits,
    _is_plain,
    label_key,
    role,
)
from app.schemas.cases import ReadField
from app.statuses import FieldState

_TOTAL = re.compile(r"(total|subtotal|totais|soma)\b", re.IGNORECASE)


def _is_order(cell: Cell) -> bool:
    return cell.value is not None and _ORDER.fullmatch(cell.text.strip()) is not None


def _says_nothing(cell: Cell) -> bool:
    """A title printed again, a label of the footer or the word of a total."""
    if cell.value is None:  # not to be trusted: never skipped
        return False
    text = cell.text.strip()
    total = _TOTAL.match(text) is not None and not _digits([text])
    return total or text.endswith(":") or label_key(text) in ORDER_KEYS


def _below(cells: Mapping[At, Cell], header_rows: list[int]) -> list[tuple[At, Cell]]:
    """The cells of the columns of orders, under the header rows, in reading order."""
    end = header_rows[-1]
    titles = {  # of each column, the lowest one
        column: cell.text
        for (row, column), cell in cells.items()
        if row in header_rows
    }
    under = [
        (at, cell)
        for at, cell in cells.items()
        if at[0] > end and not _says_nothing(cell)
    ]
    delivered = any(role(title) == "delivered" for title in titles.values())
    columns = set()
    for column, title in titles.items():
        key = label_key(title)
        if key not in ORDER_KEYS:
            continue
        plain = all(_is_plain(cell.value) for at, cell in under if at[1] == column)
        # beside a delivered quantity, plain numbers alone count what was ordered
        if key in ("oc", "po") or not (delivered and plain):
            columns.add(column)
    return [(at, cell) for at, cell in under if at[1] in columns]


def read_orders(
    label: ReadField, cells: Mapping[At, Cell], header_rows: list[int], page: int
) -> tuple[ReadField, ReadField | None]:
    """`order_number` and `order_number.2`, from the label above and the columns."""
    if not header_rows:
        return label, None
    orders: dict[str, ReadField] = {}  # each different one, from its first cell
    bad: list[ReadField] = []  # every other value
    for at, cell in _below(cells, header_rows):
        field = _field(at, cell, page, "order_number")
        if _is_order(cell):
            orders.setdefault(cell.text.strip().casefold(), field)
        else:
            bad.append(_doubt(field))
    if not orders and not bad:
        return label, None
    found = list(orders.values())
    if label.state == FieldState.missing:
        first = (found or bad)[0]
    else:
        same = label.value and next(iter(orders), None) == label.value.casefold()
        first = label if same else _doubt(label)
    if len(found) > 2 or (found and bad):  # more than two fields can say
        second = _doubt(found[2] if len(found) > 2 else bad[0])
    elif len(found) == 2:
        second = found[1]
    else:
        return first, None
    return first, second.model_copy(update={"name": "order_number.2"})
