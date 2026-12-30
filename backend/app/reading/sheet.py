"""A delivery sheet, read by code from columns already named or proposed by code.

A value always comes from its cell: no formula is run. Only the supplier name, the
sheet number, the order number and the delivery date may be asked of a model, when code
leaves them missing (`sheet_name.py`). A hidden tab, row or column is hidden text and
never a source.
"""

import asyncio
import importlib
import io
import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal
from functools import reduce
from typing import Any, NamedTuple

from pydantic import BaseModel

from app.reading import Reading
from app.reading.above import read_delivered_on, read_number
from app.reading.header import (
    _DELIVERED,
    _FILLER,
    _ORDERED,
    _OTHER,
    _SENT,
    At,
    Cell,
    Layout,
    _known,
    _words,
    area,
    counts,
    search,
)
from app.reading.orders import read_orders
from app.reading.values import convert
from app.schemas.cases import HiddenText, ReadField
from app.statuses import DocumentType, FieldState, RunStatus
from app.truth import FIELD_NAMES, SheetColumns

# openpyxl carries no types, so it is loaded in a way the type checkers accept
openpyxl = importlib.import_module("openpyxl")
_KEYS = FIELD_NAMES[DocumentType.delivery_sheet].lines
_TOTAL = re.compile(r"(total|subtotal|sub-total|totais|soma)\b")
_NOTES = {word for word in _OTHER if word.startswith("obs")}


@dataclass
class _Span:
    """Lines one after another, added up as they come."""

    total: Decimal = Decimal(0)  # of the quantities that could be read
    count: int = 0
    unknown: bool = False  # one could not be read: the sum is not known

    def add(self, quantity: Decimal | None) -> None:
        self.count += 1
        if quantity is None:
            self.unknown = True
        else:
            self.total += quantity


class ColumnNotFound(ValueError):
    """The sheet does not have the named columns or header rows."""


class SheetHeader(BaseModel):
    """What code finds above the lines, and the columns it proposes."""

    supplier_name: ReadField  # code reads none: `read_sheet` asks the model
    number: ReadField
    order_number: ReadField
    second_order: ReadField | None  # order_number.2, of a column of orders
    delivered_on: ReadField
    columns: SheetColumns | None  # None: nothing to propose
    header_fingerprint: str  # empty when no header was found, or none to reuse

    @property
    def fields(self) -> list[ReadField]:
        orders = [self.order_number]
        if self.second_order:
            orders.append(self.second_order)
        return [self.supplier_name, self.number, *orders, self.delivered_on]

    @property
    def empty(self) -> list[str]:
        """The names of what has no value."""
        names = [field.name for field in self.fields if field.value is None]
        return names if self.columns else [*names, "columns"]


class Tab(NamedTuple):
    page: int
    visible: bool
    filled: dict[At, Cell]  # every cell with content, in reading order
    shown: dict[At, Cell]  # those of them that a person sees
    hidden_rows: set[int]
    merged: Any  # the merged ranges


def _cell(saved: Any, written: Any) -> Cell | None:
    """One cell, from its saved result and from what was written. None: empty."""
    value = saved.value
    if value is None and written.data_type == "f":
        return Cell(str(getattr(written.value, "text", written.value)), None, True)
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, float):  # 15 digits, as a spreadsheet shows, and no exponent
        return Cell(f"{Decimal(f'{value:.15g}'):f}", value)
    untrusted = saved.data_type == "e" or isinstance(value, bool)
    return Cell(str(value), None if untrusted else value)


def _tabs(content: bytes) -> list[Tab]:
    """Raises when the bytes are not a workbook that can be read."""
    written = openpyxl.load_workbook(io.BytesIO(content))  # knows the formulas
    saved = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
    tabs = []
    for page, name in enumerate(saved.sheetnames, start=1):
        sheet = saved[name]
        if sheet not in saved.worksheets:  # a chart has no cells
            tabs.append(Tab(page, False, {}, {}, set(), []))
            continue
        rows = {row for row, size in sheet.row_dimensions.items() if size.hidden}
        columns = {
            number
            for size in sheet.column_dimensions.values()
            if size.hidden
            for number in range(size.min, size.max + 1)  # one entry for a group
        }
        filled: dict[At, Cell] = {}
        # Only the cells of the file: iter_rows would make every one up to the last
        for at, raw in sorted(sheet._cells.items()):
            if cell := _cell(raw, written[name]._cells[at]):
                filled[at] = cell
        visible = sheet.sheet_state == "visible"
        shown = {
            (row, column): cell
            for (row, column), cell in filled.items()
            if visible and row not in rows and column not in columns
        }
        tabs.append(Tab(page, visible, filled, shown, rows, sheet.merged_cells.ranges))
    return tabs


def _hidden(tab: Tab) -> str:
    cells = (cell for at, cell in tab.filled.items() if at not in tab.shown)
    return " ".join(word for cell in cells for word in cell.text.split())


def _index(letters: str) -> int:
    return reduce(lambda number, letter: number * 26 + ord(letter) - 64, letters, 0)


def _titled(tab: Tab, row: int, column: int) -> bool:
    merged = area(tab.merged, row, column)
    at = (merged.min_row, merged.min_col) if merged else (row, column)
    return at in tab.filled


def _title_words(tab: Tab, columns: SheetColumns) -> set[str]:
    """The words over the quantity column, in every header row."""
    quantity = _index(columns.quantity or "")
    words: set[str] = set()
    for row in columns.header_rows:
        merged = area(tab.merged, row, quantity)
        at = (merged.min_row, merged.min_col) if merged else (row, quantity)
        if cell := tab.shown.get(at):
            words.update(_known(word) for word in _words(cell.text))
    return words


def _may_deliver(tab: Tab, columns: SheetColumns) -> bool:
    """Whether the tab may still be a table of deliveries."""
    names = {_index(name) for name in (columns.item, columns.description) if name}
    end = max(columns.header_rows)
    if not any(row > end and column in names for row, column in tab.shown):
        return False
    words = _title_words(tab, columns)
    return not (words & _NOTES and words <= _NOTES | _FILLER)  # else only a note


def _table(tabs: list[Tab], columns: SheetColumns) -> list[Tab]:
    """The visible tabs that fit the columns best: the first of them is read."""
    letters = [letter for key in _KEYS if (letter := getattr(columns, key))]

    def titled(tab: Tab, enough: Callable[[Iterable[bool]], bool]) -> bool:
        return enough(
            any(_titled(tab, row, _index(letter)) for row in columns.header_rows)
            for letter in letters
        )

    visible = [tab for tab in tabs if tab.visible]
    found = [(tab, search(tab.shown, tab.merged)) for tab in visible]
    rows = columns.header_rows
    full = [(tab, own) for tab, own in found if titled(tab, all)]
    known = [tab for tab, own in full if own.header_rows == rows]
    tiers = (
        [tab for tab, own in found if own.columns == columns],
        # where the named columns hold a table, also under titles code does not know
        [tab for tab in known if _holds(tab, columns)],
        [tab for tab, _ in full if _holds(tab, columns)],
        known,
        [tab for tab, _ in full],
        [tab for tab in visible if titled(tab, any)],
    )
    if not (fit := next((tier for tier in tiers if tier), None)):
        raise ColumnNotFound("no visible tab has a title in the named columns and rows")
    if not tiers[0] and fit in tiers[1:3]:  # chosen for what it holds: keep rivals
        fit = fit + [
            tab for tab, _ in full if tab not in fit and _may_deliver(tab, columns)
        ]
    table = fit[0]
    last = max(column for _, column in table.filled)
    if absent := [letter for letter in letters if _index(letter) > last]:
        raise ColumnNotFound(f"the sheet has no column {', '.join(absent)}")
    end = max(columns.header_rows)
    if end > max(row for row, _ in table.filled):
        raise ColumnNotFound(f"the sheet has no row {end}")
    return fit


def _printed(cell: Cell) -> str:
    """A quantity cell, with a number written the way `convert` expects it."""
    number = isinstance(cell.value, int | float)
    return cell.text.replace(".", ",") if number else cell.text


def _quantity(cell: Cell) -> Decimal | None:
    read = None if cell.value is None else convert("quantity", _printed(cell))
    return None if read is None else Decimal(read)


def _has_number(cell: Cell) -> bool:
    numeric = cell.unsaved or isinstance(cell.value, int | float)
    return numeric or _quantity(cell) is not None


def _holds(tab: Tab, columns: SheetColumns) -> bool:
    """Whether the named columns hold lines under the header rows."""
    end = max(columns.header_rows)
    below = [(column, cell) for (row, column), cell in tab.shown.items() if row > end]
    if columns.quantity:
        quantity = _index(columns.quantity)
        return any(column == quantity and _has_number(cell) for column, cell in below)
    names = [name for name in (columns.item, columns.description) if name]
    return {_index(name) for name in names} <= {column for column, _ in below}


def _starts_total(text: str) -> bool:
    decomposed = unicodedata.normalize("NFKD", text.strip().casefold())
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return _TOTAL.match(plain) is not None


def _is_total(
    cells: dict[int, Cell], names: list[int], number: Decimal, spans: list[_Span]
) -> bool:
    """Whether the number of a row only repeats the sum of lines above it."""
    present = [column for column in names if column in cells]
    if len(present) == 2:
        return False
    labels = [cells[column] for column in present] or list(cells.values())
    worded = any(_starts_total(cell.text) for cell in labels)
    if present and not worded:
        return False
    least = 1 if worded else 2  # with no word, one lot like the last is a line
    return any(
        span.count >= least and not span.unknown and span.total == number
        for span in spans
    )


def _is_unfilled_line(
    tab: Tab, row: int, cells: dict[int, Cell], names: list[int], together: bool
) -> bool:
    """A row with no quantity. `together`: no blank row since the header."""
    present = [column for column in names if column in cells]
    if any(cells[column].text.rstrip().endswith(":") for column in present):
        return False  # a label of the footer
    if len(present) == 2:
        return True
    if not present or any(_starts_total(cell.text) for cell in cells.values()):
        return False
    merged = area(tab.merged, row, present[0])
    if merged and merged.min_col != merged.max_col:
        return False  # a note
    text = cells[present[0]].text  # after a blank row, only what looks like a code
    return together or (len(text.split()) <= 2 and any(c.isdigit() for c in text))


def _field(tab: Tab, number: int, key: str, row: int, letter: str) -> ReadField:
    cell = tab.shown.get((row, _index(letter)))
    original: str | None = None
    value: str | None = None
    state = FieldState.missing
    if cell:
        original = _printed(cell) if key == "quantity" else cell.text
        if cell.value is not None:
            value = convert(key, original) if key == "quantity" else original.strip()
        state = FieldState.unclear if value is None else FieldState.found
    return ReadField(
        name=f"lines.{number}.{key}",
        value=value,
        original_text=original,
        state=state,
        page=tab.page,
        boxes=None,
        cell=f"{letter}{row}",
    )


def _fields(tab: Tab, columns: SheetColumns) -> list[ReadField]:
    letters = {key: letter for key in _KEYS if (letter := getattr(columns, key))}
    places = {key: _index(letter) for key, letter in letters.items()}
    names = [places[key] for key in ("item", "description") if key in places]
    rows: dict[int, dict[int, Cell]] = {}
    for (row, column), cell in tab.shown.items():
        rows.setdefault(row, {})[column] = cell
    lines: list[int] = []
    above = _Span()  # the lines so far that have something in the quantity column
    since = _Span()  # those of them after the last total
    together = True
    titles = {
        (column, cell.text.casefold())
        for (row, column), cell in tab.shown.items()
        if row in columns.header_rows
    }
    for row in range(max(columns.header_rows) + 1, max(rows, default=0) + 1):
        if row in tab.hidden_rows:
            continue
        if not (cells := rows.get(row)):
            together = False
            continue
        texts = {(n, cells[n].text.casefold()) for n in places.values() if n in cells}
        if len(texts) > 1 and texts <= titles:
            continue  # the header, printed again
        if filled := cells.get(places.get("quantity", 0)):
            number = _quantity(filled)
            if number is not None and _is_total(cells, names, number, [above, since]):
                since = _Span()
            else:
                lines.append(row)
                above.add(number)
                since.add(number)
        elif _is_unfilled_line(tab, row, cells, names, together):
            lines.append(row)
    return [
        _field(tab, number, key, row, letter)
        for number, row in enumerate(lines, start=1)
        for key, letter in letters.items()
    ]


def _has_quantities(tab: Tab, quantity: int) -> bool:
    """A number in the quantity column, or under any title of a quantity."""
    titles: list[At] = []
    for (row, column), cell in tab.shown.items():
        if counts(cell.text):
            merged = area(tab.merged, row, column)
            last = merged.max_col if merged else column
            titles += [(row, number) for number in range(column, last + 1)]
    return any(
        _has_number(cell)
        and (column == quantity or any(c == column and r < row for r, c in titles))
        for (row, column), cell in tab.shown.items()
    )


def _unread(tabs: list[Tab], fit: list[Tab], quantity: int) -> int:
    """Only one table is read: not its rivals, nor another tab with quantities."""
    table, *rivals = fit
    return sum(
        tab in rivals or _has_quantities(tab, quantity)
        for tab in tabs
        if tab is not table
    )


def _not_read(name: str) -> ReadField:
    return ReadField(
        name=name,
        value=None,
        original_text=None,
        state=FieldState.missing,
        page=None,
        boxes=None,
        cell=None,
    )


def _header(
    tabs: list[Tab], picked: list[tuple[Tab, int]] | None = None
) -> SheetHeader:
    """Of the first visible tab with a proposed quantity, or else with a header.

    `picked` receives that tab and its last header row.
    """
    found = [(tab, search(tab.shown, tab.merged)) for tab in tabs if tab.visible]
    headed = [(tab, own) for tab, own in found if own.header_rows]
    counted = [(t, own) for t, own in headed if own.columns and own.columns.quantity]
    nothing = (Tab(1, False, {}, {}, set(), []), Layout([], None, ""))
    tab, best = next(iter(counted or headed), nothing)
    if picked is not None:
        picked.append((tab, max(best.header_rows, default=0)))
    number, order_number = (
        read_number(name, tab.shown, tab.merged, best, tab.page)
        for name in ("number", "order_number")
    )
    order_number, second_order = read_orders(
        order_number, tab.shown, best.header_rows, tab.page
    )
    return SheetHeader(
        supplier_name=_not_read("supplier_name"),
        number=number,
        order_number=order_number,
        second_order=second_order,
        delivered_on=read_delivered_on(tab.shown, tab.merged, best, tab.page),
        columns=best.columns,
        header_fingerprint=best.fingerprint,
    )


def read_header(content: bytes) -> SheetHeader:
    """Code only. Bytes that are no workbook give an empty header, with no date."""
    try:
        tabs = _tabs(content)
    except Exception:  # openpyxl raises many kinds of error for a bad file
        tabs = []
    return _header(tabs)


def _read(
    content: bytes,
    columns: SheetColumns | None,
    picked: list[tuple[Tab, int]] | None = None,
) -> Reading:
    try:
        tabs = _tabs(content)
    except Exception:  # openpyxl raises many kinds of error for a bad file
        tabs, columns = [], None
    fields: list[ReadField] = []
    pages_read = 0
    if columns is None:
        header = _header(tabs, picked)
        columns = header.columns
        fields = header.fields if columns else []
    if columns is not None:
        fit = _table(tabs, columns)
        lines = _fields(fit[0], columns)
        # What was ordered is not given as delivered because a tab was passed over
        if _ORDERED & _title_words(fit[0], columns) and any(
            _may_deliver(tab, columns)
            and (
                not _ORDERED & (title := _title_words(tab, columns))
                or title & (_DELIVERED | _SENT)
            )
            for tab in fit[1:]
        ):
            lines = [
                _not_read(f.name) if f.name.endswith(".quantity") else f for f in lines
            ]
        fields += lines
        pages_read = len(tabs) - _unread(tabs, fit, _index(columns.quantity or ""))
    return Reading(
        status=RunStatus.reading_error if columns is None else RunStatus.done,
        pages_received=len(tabs),
        pages_read=pages_read,
        fields=fields,
        hidden_text=[
            HiddenText(page=tab.page, words=words)
            for tab in tabs
            if (words := _hidden(tab))
        ],
        model="",
        prompt_version="",
        model_calls=[],
    )


async def read_sheet(content: bytes, columns: SheetColumns | None = None) -> Reading:
    """Raises ColumnNotFound for columns or header rows that the sheet does not have.

    Without `columns`, those that `read_header` proposes are read, after the
    fields above the table; a proposal never raises. Those of these fields that code
    then leaves missing are asked of the model, in one call.

    Bytes that are no workbook raise nothing: the status of the reading says it.
    """
    picked: list[tuple[Tab, int]] = []  # filled only when code proposes
    reading = await asyncio.to_thread(_read, content, columns, picked)
    asked = [  # of the fields above the table: with `columns` given there is none
        field.name
        for field in reading.fields
        if field.state == FieldState.missing and not field.name.startswith("lines.")
    ]
    if not asked:
        return reading
    # Imported here: `safety.py` loads this module in a process with no settings
    from app.reading.sheet_name import read_missing

    return await read_missing(reading, asked, *picked[0])
