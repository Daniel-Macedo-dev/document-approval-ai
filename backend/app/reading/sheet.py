"""The lines of a delivery sheet, read by code from columns already named.

A value always comes from its cell: no formula is run and no model is called. A
hidden tab, row or column is hidden text and never a source.
"""

import asyncio
import importlib
import io
import re
import unicodedata
from decimal import Decimal
from functools import reduce
from typing import Any, NamedTuple

from app.reading import Reading
from app.reading.values import convert
from app.schemas.cases import HiddenText, ReadField
from app.statuses import DocumentType, FieldState, RunStatus
from app.truth import FIELD_NAMES, SheetColumns

# openpyxl carries no types, so it is loaded in a way the type checkers accept
openpyxl = importlib.import_module("openpyxl")
_KEYS = FIELD_NAMES[DocumentType.delivery_sheet].lines
_TOTAL = re.compile(r"(total|subtotal|sub-total|totais|soma)\b")
At = tuple[int, int]  # row and column, from 1


class ColumnNotFound(ValueError):
    """The sheet does not have the named columns or header rows."""


class Cell(NamedTuple):
    text: str
    value: Any  # None if not to be trusted: no saved result, an error or a boolean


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
        return Cell(str(getattr(written.value, "text", written.value)), None)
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


def _area(tab: Tab, row: int, column: int) -> Any:
    """The merged range that covers the cell, or None."""
    return next(
        (
            area
            for area in tab.merged
            if area.min_row <= row <= area.max_row
            and area.min_col <= column <= area.max_col
        ),
        None,
    )


def _titled(tab: Tab, row: int, column: int) -> bool:
    area = _area(tab, row, column)
    return ((area.min_row, area.min_col) if area else (row, column)) in tab.filled


def _table(tabs: list[Tab], columns: SheetColumns) -> Tab:
    """The first visible tab with a title in a named column."""
    letters = [letter for key in _KEYS if (letter := getattr(columns, key))]
    for tab in tabs:
        if tab.visible and any(
            _titled(tab, row, _index(letter))
            for row in columns.header_rows
            for letter in letters
        ):
            break
    else:
        raise ColumnNotFound("no visible tab has a title in the named columns and rows")
    last = max(column for _, column in tab.filled)
    if absent := [letter for letter in letters if _index(letter) > last]:
        raise ColumnNotFound(f"the sheet has no column {', '.join(absent)}")
    end = max(columns.header_rows)
    if end > max(row for row, _ in tab.filled):
        raise ColumnNotFound(f"the sheet has no row {end}")
    return tab


def _is_total(text: str) -> bool:
    decomposed = unicodedata.normalize("NFKD", text.strip().casefold())
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return _TOTAL.match(plain) is not None


def _is_line(
    tab: Tab, row: int, cells: dict[int, Cell], places: dict[str, int], together: bool
) -> bool:
    """`together` says that no blank row came since the header."""
    names = [places[key] for key in ("item", "description") if key in places]
    present = [column for column in names if column in cells]
    if len(present) < 2 and any(_is_total(cell.text) for cell in cells.values()):
        return False
    if any(cells[column].text.rstrip().endswith(":") for column in present):
        return False  # a label of the footer
    if places.get("quantity") in cells:
        return bool(present) or not names
    # With no quantity it is a line only inside the table, and when it is no note
    if not together or not present:
        return False
    if len(names) == 2:
        return len(present) == 2
    area = _area(tab, row, present[0])
    return area is None or area.min_col == area.max_col


def _field(tab: Tab, number: int, key: str, row: int, letter: str) -> ReadField:
    cell = tab.shown.get((row, _index(letter)))
    original: str | None = None
    value: str | None = None
    state = FieldState.missing
    if cell:
        original = cell.text
        if key == "quantity" and isinstance(cell.value, int | float):
            original = original.replace(".", ",")  # the way `convert` expects it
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


def _fields(tabs: list[Tab], columns: SheetColumns) -> list[ReadField]:
    tab = _table(tabs, columns)
    letters = {key: letter for key in _KEYS if (letter := getattr(columns, key))}
    places = {key: _index(letter) for key, letter in letters.items()}
    rows: dict[int, dict[int, Cell]] = {}
    for (row, column), cell in tab.shown.items():
        rows.setdefault(row, {})[column] = cell
    lines: list[int] = []
    together = True
    for row in range(max(columns.header_rows) + 1, max(rows, default=0) + 1):
        if row in tab.hidden_rows:
            continue
        if not (cells := rows.get(row)):
            together = False
        elif _is_line(tab, row, cells, places, together):
            lines.append(row)
    return [
        _field(tab, number, key, row, letter)
        for number, row in enumerate(lines, start=1)
        for key, letter in letters.items()
    ]


def _read(content: bytes, columns: SheetColumns | None) -> Reading:
    try:
        tabs = _tabs(content)
    except Exception:  # openpyxl raises many kinds of error for a bad file
        tabs, columns = [], None
    return Reading(
        status=RunStatus.reading_error if columns is None else RunStatus.done,
        pages_received=len(tabs),
        pages_read=0 if columns is None else len(tabs),
        fields=[] if columns is None else _fields(tabs, columns),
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

    Bytes that are no workbook raise nothing: the status of the reading says it.
    """
    return await asyncio.to_thread(_read, content, columns)
