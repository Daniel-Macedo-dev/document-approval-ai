"""The lines of a delivery sheet, read by code from columns already named."""

import asyncio
import io
import re
import zipfile
from decimal import Decimal
from typing import Any

import openpyxl
import pytest
from openpyxl.workbook import Workbook

from app.checks.common import as_decimal, read
from app.reading import Reading
from app.reading.sheet import ColumnNotFound, read_sheet
from app.statuses import FieldState, Reason, RunStatus
from app.truth import SheetColumns
from tests.data import documents

NAMES = list(documents.specs("delivery_sheets"))
HEADER = ["Código", "Descrição", "Qtde entregue"]


def columns(
    item: str | None = "A",
    description: str | None = "B",
    quantity: str | None = "C",
    header_rows: tuple[int, ...] = (1,),
) -> SheetColumns:
    return SheetColumns(
        item=item,
        description=description,
        quantity=quantity,
        header_rows=list(header_rows),
    )


def book(*rows: list[Any]) -> Workbook:
    """One tab: the header in row 1, then the rows from row 2."""
    made = openpyxl.Workbook()
    for row in [HEADER, *rows]:
        made.worksheets[0].append(row)
    return made


def saved(made: Workbook) -> bytes:
    buffer = io.BytesIO()
    made.save(buffer)
    return buffer.getvalue()


def reading_of(made: Workbook | bytes, named: SheetColumns | None) -> Reading:
    content = made if isinstance(made, bytes) else saved(made)
    return asyncio.run(read_sheet(content, named))


def column(reading: Reading, key: str) -> list[tuple[str | None, str | None]]:
    """(cell, value) of one column, line by line."""
    return [(f.cell, f.value) for f in reading.fields if f.name.endswith(f".{key}")]


def states(reading: Reading, key: str) -> list[tuple[FieldState, str | None]]:
    return [(f.state, f.value) for f in reading.fields if f.name.endswith(f".{key}")]


def patched(content: bytes, pattern: str, new: str) -> bytes:
    """Changes the XML of the first tab, for what openpyxl cannot save.

    It saves no result of a formula, and a number with at most 16 digits.
    """
    target = io.BytesIO()
    changed = 0
    with (
        zipfile.ZipFile(io.BytesIO(content)) as source,
        zipfile.ZipFile(target, "w") as copy,
    ):
        for name in source.namelist():
            data = source.read(name)
            if name == "xl/worksheets/sheet1.xml":
                data, changed = re.subn(pattern.encode(), new.encode(), data)
            copy.writestr(name, data)
    assert changed == 1
    return target.getvalue()


@pytest.mark.parametrize("name", NAMES)
def test_every_line_of_a_labelled_sheet_is_read_once_from_its_cells(name: str) -> None:
    truth = documents.truth(name)
    sheets = documents.workbook(name).worksheets

    reading = reading_of(documents.path(name).read_bytes(), truth.columns)

    wrong = []
    for field in reading.fields:
        expected = truth.fields.get(field.name)
        value = expected.value if expected else None
        if field.state == FieldState.found and field.value != value:
            wrong.append(f"{field.name} {field.cell}: {field.value!r}, not {value!r}")
        if field.name.endswith(".quantity") and field.state == FieldState.found:
            cell = sheets[0][field.cell].value
            if Decimal(str(field.value)) != Decimal(str(cell)):
                wrong.append(f"{field.name} {field.cell}: {field.value!r}, cell {cell}")
    assert not wrong, f"{name}, given with no sign of doubt:\n" + "\n".join(wrong)

    found = [(f.name, f.cell) for f in reading.fields if f.state == FieldState.found]
    assert sorted(found) == sorted(
        (field, true.cell)
        for field, true in truth.fields.items()
        if field.startswith("lines.")
    )
    for field in reading.fields:
        if field.state == FieldState.missing:
            assert sheets[0][field.cell].value is None, field.name
            assert field.name not in truth.fields
    assert reading.status == RunStatus.done
    assert reading.pages_received == reading.pages_read == len(sheets)
    assert bool(reading.hidden_text) == documents.hidden_text(name)
    assert (reading.model, reading.prompt_version, reading.model_calls) == ("", "", [])


def test_a_column_that_does_not_exist_is_refused() -> None:
    made = book(["P-1", "Tubo", 5])

    for named in (columns(quantity="D"), columns(item="AAAA")):
        with pytest.raises(ColumnNotFound, match="column"):
            reading_of(made, named)
    with pytest.raises(ColumnNotFound, match="row 9"):
        reading_of(made, columns(header_rows=(1, 9)))


def test_a_workbook_with_no_visible_tab_that_fits_is_refused() -> None:
    made = book(["P-1", "Tubo", 5])
    made.create_sheet("Vazia")
    made.worksheets[0].sheet_state = "hidden"
    made.active = 1

    with pytest.raises(ColumnNotFound, match="no visible tab"):
        reading_of(made, columns())


def test_the_first_tab_with_a_title_in_a_named_column_is_read() -> None:
    made = book(["P-1", "Tubo", 5])
    made.create_sheet("Capa", 0).append([None, None, None, "Capa"])

    reading = reading_of(made, columns())

    assert [(f.page, f.cell) for f in reading.fields] == [
        (2, "A2"),
        (2, "B2"),
        (2, "C2"),
    ]


def test_a_merged_title_counts_for_every_column_it_covers() -> None:
    made = book(["P-1", "Tubo"])
    sheet = made.worksheets[0]
    sheet["B1"], sheet["C1"] = None, None
    sheet.merge_cells("A1:B1")

    reading = reading_of(made, columns(item=None, quantity=None))

    assert column(reading, "description") == [("B2", "Tubo")]


def test_a_formula_without_a_result_and_a_value_that_is_no_number_are_unclear() -> None:
    made = book(
        ["P-1", "Tubo", "=1+2"],
        ["P-2", "Luva", "doze"],
        ["P-3", "Cano", "#N/A"],
        ["P-4", "Anel", True],
        ["P-5", "Fita", "12.5"],
        ["P-6", "Cola", 1.2345],
        [],
        ["P-7", "Arco", "=2+2"],
    )

    reading = reading_of(made, columns())

    assert states(reading, "quantity") == [(FieldState.unclear, None)] * 7
    assert reading.fields[2].original_text == "=1+2"


def test_an_error_or_a_boolean_is_unclear_in_any_column() -> None:
    made = book(["#REF!", False, 1], ['=A1&"x"', "Luva", 2])

    reading = reading_of(made, columns())

    assert states(reading, "item") == [(FieldState.unclear, None)] * 2
    assert states(reading, "description")[0] == (FieldState.unclear, None)


def test_a_formula_with_a_saved_result_gives_the_result() -> None:
    empty = r"<f>2\*3</f><v\s*(/>|></v>)"
    content = patched(saved(book(["P-1", "Tubo", "=2*3"])), empty, "<f>2*3</f><v>6</v>")

    reading = reading_of(content, columns())

    assert states(reading, "quantity") == [(FieldState.found, "6")]
    assert reading.fields[2].original_text == "6"


def test_a_number_is_read_as_the_spreadsheet_shows_it() -> None:
    made = book(
        [100.0, "Fio", 7.25],
        [204, "Cabo", "1.200"],
        ["007", "Tubo", "36 cx"],
        ["P-4", "Luva", 0],
        ["P-5", "Anel", -2.5],
    )
    noise = "<v>3.3000000000000003</v>"
    content = patched(saved(made), r"<v>7\.25</v>", noise)

    reading = reading_of(content, columns())

    assert [value for _, value in column(reading, "quantity")] == [
        "3.3",
        "1200",
        "36",
        "0",
        "-2.5",
    ]
    assert [value for _, value in column(reading, "item")][:3] == ["100", "204", "007"]
    assert reading.fields[2].original_text == "3,3"


def test_hidden_tabs_rows_and_columns_are_hidden_text_and_never_a_source() -> None:
    made = book(["P-1", "Tubo", 5], ["P-9", "Linha oculta", 99], ["P-2", "Luva", 7])
    sheet = made.worksheets[0]
    sheet.row_dimensions[3].hidden = True
    sheet["D1"], sheet["E1"], sheet["E2"] = "Interno", "Margem", "Nota interna"
    sheet.column_dimensions.group("D", "E", hidden=True)  # one entry for both
    old = made.create_sheet("Antiga", 0)
    old.append(HEADER)
    old.append(["X-1", "Velho", 1])
    old.sheet_state = "veryHidden"
    made.active = 1

    reading = reading_of(made, columns())

    assert column(reading, "item") == [("A2", "P-1"), ("A4", "P-2")]
    assert column(reading, "quantity") == [("C2", "5"), ("C4", "7")]
    assert [(found.page, found.words) for found in reading.hidden_text] == [
        (1, "Código Descrição Qtde entregue X-1 Velho 1"),
        (2, "Interno Margem Nota interna P-9 Linha oculta 99"),
    ]
    assert reading.pages_received == reading.pages_read == 2


def test_a_hidden_named_column_is_read_as_missing() -> None:
    made = book(["P-1", "Tubo", 5])
    made.worksheets[0].column_dimensions["C"].hidden = True

    reading = reading_of(made, columns())

    assert states(reading, "quantity") == [(FieldState.missing, None)]
    assert column(reading, "quantity") == [("C2", None)]
    assert [found.words for found in reading.hidden_text] == ["Qtde entregue 5"]


def test_totals_empty_rows_footers_and_notes_are_not_lines() -> None:
    made = book(
        ["P-1", "Tubo", 5],  # row 2
        ["P-2", "Luva", None],  # row 3: the quantity is missing
        ["P-3", None, None],  # a note: one name only
        [None, None, 7],  # a quantity of nothing
        ["Subtotal", None, 12],
        [None, "TÓTAIS", 12],
        ["sub-total", None, 12],
        [None, "Soma", 12],
        [],  # row 10
        ["P-4", "Cotovelo", 3],  # row 11: a line after the spacer
        ["P-5", "Sem quantidade", None],  # a note: the table had ended
        ["Conferido por:", "Maria", None],
        ["Motorista:", "João", 1],
        ["Entregar pela doca lateral."],
        ["TOTAL GERAL", None, 15],
        ["P-6", "Total Clean detergente", 2],  # row 17: a product
    )

    reading = reading_of(made, columns())

    assert column(reading, "item") == [
        ("A2", "P-1"),
        ("A3", "P-2"),
        ("A11", "P-4"),
        ("A17", "P-6"),
    ]
    assert states(reading, "quantity")[1] == (FieldState.missing, None)
    assert [f.name for f in reading.fields][::3] == [
        f"lines.{n}.item" for n in (1, 2, 3, 4)
    ]


def test_with_one_name_column_a_merged_note_is_not_a_line() -> None:
    made = book(
        [None, "Tubo", 5],
        [None, "Luva", None],
        [None, "Material conferido na saída", None],
    )
    made.worksheets[0].merge_cells("B4:C4")

    reading = reading_of(made, columns(item=None))

    assert column(reading, "description") == [("B2", "Tubo"), ("B3", "Luva")]


def test_with_no_name_column_every_quantity_is_a_line() -> None:
    made = book(
        [None, None, 4],
        ["P", "x", None],
        [],
        [None, None, 6],
        ["Total", 0, 10],
    )

    reading = reading_of(made, columns(item=None, description=None))

    assert column(reading, "quantity") == [("C2", "4"), ("C5", "6")]


def test_a_check_cannot_say_anything_about_a_column_that_is_not_named() -> None:
    reading = reading_of(book(["P-1", "Tubo", 5]), columns(quantity=None))

    assert column(reading, "quantity") == []
    assert column(reading, "item") == [("A2", "P-1")]
    assert read(reading, "lines.1.quantity", as_decimal) == (None, Reason.data_missing)


@pytest.mark.parametrize("content", [b"", b"not a workbook", b"PK\x05\x06" + bytes(18)])
def test_bytes_that_are_no_workbook_are_a_reading_error(content: bytes) -> None:
    reading = reading_of(content, columns())

    assert reading.status == RunStatus.reading_error
    assert (reading.pages_received, reading.pages_read, reading.fields) == (0, 0, [])


def test_without_columns_nothing_is_read_but_hidden_text_is_told() -> None:
    made = book(["P-1", "Tubo", 5])
    made.worksheets[0].row_dimensions[2].hidden = True

    reading = reading_of(made, None)

    assert reading.status == RunStatus.reading_error
    assert (reading.pages_received, reading.pages_read, reading.fields) == (1, 0, [])
    assert [found.words for found in reading.hidden_text] == ["P-1 Tubo 5"]
