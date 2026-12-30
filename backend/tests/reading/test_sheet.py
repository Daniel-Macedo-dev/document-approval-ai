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
ABOVE = [("P-1", "Parafuso"), ("P-2", "Porca")]  # the lines above a row under test
UNCLEAR = "unclear"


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
        ["P-3", None, None],  # row 4: one name right under the lines is a line
        [None, None, 7],  # row 5: a line with no names
        ["Subtotal", None, 12],
        [None, "TÓTAIS", 12],
        ["sub-total", None, 12],
        [None, "Soma", 12],
        [],  # row 10
        ["P-4", "Cotovelo", 3],  # row 11: a line after the spacer
        ["P-5", "Sem quantidade", None],  # row 12: both names make it a line
        ["Conferido por:", "Maria", None],  # a label of the footer
        ["Motorista:", "João", 1],  # row 14: it has a number, so it is a line
        ["Entregar pela doca lateral."],
        ["TOTAL GERAL", None, 16],
        ["P-6", "Total Clean detergente", 2],  # row 17: a product
    )

    reading = reading_of(made, columns())

    assert column(reading, "item") == [
        ("A2", "P-1"),
        ("A3", "P-2"),
        ("A4", "P-3"),
        ("A5", None),
        ("A11", "P-4"),
        ("A12", "P-5"),
        ("A14", "Motorista:"),
        ("A17", "P-6"),
    ]
    assert column(reading, "quantity") == [
        ("C2", "5"),
        ("C3", None),
        ("C4", None),
        ("C5", "7"),
        ("C11", "3"),
        ("C12", None),
        ("C14", "1"),
        ("C17", "2"),
    ]
    assert [f.name for f in reading.fields][::3] == [
        f"lines.{n}.item" for n in range(1, 9)
    ]


def case(
    name: str,
    row: list[Any],
    values: tuple[str | None, ...] | None,  # None: the row is not a line
    above: tuple[float, ...] = (10, 20),
    spaced: bool = False,  # an empty row comes before the row
) -> Any:
    return pytest.param(row, values, above, spaced, id=name)


@pytest.mark.parametrize(
    ("row", "values", "above", "spaced"),
    [
        # A number makes a line, whatever the names and the remarks say
        case("product", [None, "Total Flex 5L", 7], (None, "Total Flex 5L", "7")),
        case(
            "product, spaced",
            [None, "Total Flex 5L", 7],
            (None, "Total Flex 5L", "7"),
            spaced=True,
        ),
        case(
            "remark",
            [None, "Porca", 20, "Total entregue"],
            (None, "Porca", "20"),
            above=(10,),
        ),
        case(
            "remark, the sum",
            [None, "Porca", 10, "Total entregue"],
            (None, "Porca", "10"),
            above=(10,),
        ),
        case("sum, no word", [None, "Porca", 30], (None, "Porca", "30")),
        case("colon", ["P-2", "Kit com:", 20], ("P-2", "Kit com:", "20")),
        case("colon, one name", ["Motorista:", None, 1], ("Motorista:", None, "1")),
        case("colon, no sum", ["Total:", None, 31], ("Total:", None, "31")),
        case("bare", [None, None, 7], (None, None, "7")),
        case("bare, spaced", [None, None, 7], (None, None, "7"), spaced=True),
        case("same lot", [None, None, 10], (None, None, "10"), above=(10,)),
        case(
            "same lot, spaced",
            [None, None, 10],
            (None, None, "10"),
            above=(10,),
            spaced=True,
        ),
        case("word, no sum", [None, "Total", 31], (None, "Total", "31")),
        case("no sum, spaced", [None, "Total", 31], (None, "Total", "31"), spaced=True),
        case(
            "bare word, no sum",
            [None, None, 11, "Total"],
            (None, None, "11"),
            above=(10,),
        ),
        case("both names", ["TOTAL", "2 itens", 30], ("TOTAL", "2 itens", "30")),
        # What cannot be added up is never a total
        case("formula", [None, "Total", "=10+20"], (None, "Total", UNCLEAR)),
        case("bare formula", [None, None, "=10+20"], (None, None, UNCLEAR)),
        case("no number", ["Total", None, "doze"], ("Total", None, UNCLEAR)),
        # Both names make a line without a quantity, wherever it is
        case("no quantity", ["P-2", "Porca", None], ("P-2", "Porca", None)),
        case(
            "no quantity, spaced",
            ["P-2", "Porca", None],
            ("P-2", "Porca", None),
            spaced=True,
        ),
        case(
            "under the header",
            ["P-1", "Parafuso", None],
            ("P-1", "Parafuso", None),
            above=(),
        ),
        case(
            "under the header, spaced",
            ["P-1", "Parafuso", None],
            ("P-1", "Parafuso", None),
            above=(),
            spaced=True,
        ),
        case("footer", ["Conferido por:", "Maria", None], None),
        case("footer, spaced", ["Conferido por:", "Maria", None], None, spaced=True),
        case("one name", ["P-3", None, None], ("P-3", None, None)),
        # Totals: the number is the sum, and the row says so or adds two lines
        case("total", ["Total", None, 30], None),
        case("total, spaced", ["Total", None, 30], None, spaced=True),
        case("subtotal", ["Subtotal", None, 30], None),
        case("sub-total", [None, "sub-total geral", 30], None),
        case("totais", [None, "TOTAIS", 30], None),
        case("soma", [None, "Soma", 30], None),
        case("accent", [None, "Tótal:", 30], None),
        case("total as text", ["Total", None, "30"], None),
        case("one line", [None, "TOTAL", 10], None, above=(10,)),
        case("one line, spaced", [None, "TOTAL", 10], None, above=(10,), spaced=True),
        case("decimals", [None, "Total", 0.3], None, above=(0.1, 0.2)),
        case("bare total", [None, None, 30], None),
        case("bare total, spaced", [None, None, 30], None, spaced=True),
        case("bare word", [None, None, 10, "Total"], None, above=(10,)),
    ],
)
def test_a_row_is_left_out_only_when_nothing_is_lost(
    row: list[Any],
    values: tuple[str | None, ...] | None,
    above: tuple[float, ...],
    spaced: bool,
) -> None:
    rows = [[*names, q] for names, q in zip(ABOVE, above, strict=False)]
    rows += [[], row] if spaced else [row]
    number = len(rows) + 1  # the row under test

    reading = reading_of(book(*rows), columns())

    line = tuple(
        UNCLEAR if f.state == FieldState.unclear else f.value
        for f in reading.fields
        if f.cell in (f"A{number}", f"B{number}", f"C{number}")
    )
    assert (line or None) == values
    assert len(reading.fields) == 3 * (len(above) + (values is not None))


@pytest.mark.parametrize(
    ("subtotal", "total"),
    [("Subtotal", "Total"), (None, None)],
    ids=["labelled", "bare"],
)
def test_group_subtotals_and_the_total_are_not_lines(
    subtotal: str | None, total: str | None
) -> None:
    made = book(
        ["P-1", "Parafuso", 10],  # row 2
        ["P-2", "Porca", 20],
        [None, subtotal, 30],
        ["P-3", "Arruela", 12],  # row 5
        ["P-4", "Anel", 18],
        [None, subtotal, 30],
        [None, total, 60],
    )

    reading = reading_of(made, columns())

    assert column(reading, "quantity") == [
        ("C2", "10"),
        ("C3", "20"),
        ("C5", "12"),
        ("C6", "18"),
    ]


@pytest.mark.parametrize(
    ("row", "pages_read"),
    [
        (["X-1", "Velho", 1], 1),
        (["X-1", "Velho", "20"], 1),
        (["X-1", "Velho", "=1+2"], 1),
        ([None, None, 4], 1),
        (["Descarregar pela doca lateral."], 2),
        (["X-1", "Velho", "doze"], 2),
        (["X-1", "Velho", None, 7], 2),  # a number in another column
    ],
    ids=["number", "text", "formula", "bare", "note", "word", "other column"],
)
def test_a_second_table_is_not_counted_as_read(row: list[Any], pages_read: int) -> None:
    made = book(["P-1", "Tubo", 5])
    other = made.create_sheet("Outra")
    other.append(["X", "Y", "Z"])  # no titles: not a rival of the table
    other.append(row)

    reading = reading_of(made, columns())

    assert column(reading, "quantity") == [("C2", "5")]
    assert reading.status == RunStatus.done
    assert (reading.pages_received, reading.pages_read) == (2, pages_read)


@pytest.mark.parametrize("hidden", ["row", "column", "tab"])
def test_a_number_that_nobody_sees_leaves_its_tab_read(hidden: str) -> None:
    made = book(["P-1", "Tubo", 5])
    other = made.create_sheet("Outra")
    other.append(["X", "Y", "Z"])  # no titles: not a rival of the table
    other.append(["X-1", "Velho", 1])
    if hidden == "row":
        other.row_dimensions[2].hidden = True
    elif hidden == "column":
        other.column_dimensions["C"].hidden = True
    else:
        other.sheet_state = "hidden"

    reading = reading_of(made, columns())

    assert (reading.pages_received, reading.pages_read) == (2, 2)


def test_with_no_quantity_column_a_second_table_is_still_not_read() -> None:
    made = book(["P-1", "Tubo", 5])
    other = made.create_sheet("Outra")
    other.append(HEADER)
    other.append(["X-1", "Velho", 1])

    reading = reading_of(made, columns(quantity=None))

    assert (reading.pages_received, reading.pages_read) == (2, 1)


@pytest.mark.parametrize(
    "cover",
    [["Romaneio de entrega"], ["Fornecedor", "Fictício Ltda."]],
    ids=["one cell", "two cells"],
)
def test_a_cover_tab_is_not_taken_for_the_table(cover: list[str]) -> None:
    made = book(["P-1", "Tubo", 5])
    made.create_sheet("Capa", 0).append(cover)

    reading = reading_of(made, columns())

    assert column(reading, "quantity") == [("C2", "5")]
    assert {f.page for f in reading.fields} == {2}
    assert (reading.pages_received, reading.pages_read) == (2, 2)


def test_with_no_tab_titled_in_every_column_the_first_with_a_title_is_read() -> None:
    made = book(["P-1", "Tubo", 5])
    made.worksheets[0]["C1"] = None
    other = made.create_sheet("Outra")
    other.append(["Código"])
    other.append(["X-1", "Velho", 1])

    reading = reading_of(made, columns())

    assert column(reading, "quantity") == [("C2", "5")]
    assert {f.page for f in reading.fields} == {1}
    assert (reading.pages_received, reading.pages_read) == (2, 1)


def untitled_table_and_notes() -> Workbook:
    """A table under titles code does not know, then notes under titles it knows."""
    made = openpyxl.Workbook()
    made.worksheets[0].append(["Part#", "Peça", "Envio"])
    made.worksheets[0].append(["P-1", "Tubo", 5])
    notes = made.create_sheet("Notas")
    notes.append(["Item", "Material", "Obs."])
    notes.append(["P-9", "Luva", "conferir"])
    return made


def test_the_tab_where_the_columns_hold_a_table_is_read_whatever_its_titles() -> None:
    made = untitled_table_and_notes()

    reading = reading_of(made, columns())

    assert column(reading, "quantity") == [("C2", "5")]
    assert {f.page for f in reading.fields} == {1}
    assert (reading.pages_received, reading.pages_read) == (2, 2)


@pytest.mark.parametrize("quantity", [None, "a conferir"], ids=["blank", "words"])
@pytest.mark.parametrize("title", ["Envio", "Qtd. medida", "Peso"])
def test_a_table_with_no_readable_quantity_is_not_counted_as_read(
    title: str, quantity: str | None
) -> None:
    made = book(["P-1", "Tubo", quantity], ["P-2", "Luva", quantity])
    made.worksheets[0]["C1"] = title
    ordered = made.create_sheet("Pedido")
    ordered.append(["Código", "Descrição", "Qtde pedida"])
    ordered.append(["P-1", "Tubo", 10])
    ordered.append(["P-2", "Luva", 20])

    reading = reading_of(made, columns())

    assert (reading.pages_received, reading.pages_read) == (2, 1)


def test_a_cell_above_the_header_does_not_say_what_the_quantity_column_is() -> None:
    made = openpyxl.Workbook()
    delivery = made.worksheets[0]
    delivery.append([None, None, "Data"])
    delivery.append(["Código", "Descrição", "Envio"])
    delivery.append(["P-1", "Tubo", None])
    ordered = made.create_sheet("Pedido")
    ordered.append([])
    ordered.append(["Código", "Descrição", "Qtde pedida"])
    ordered.append(["P-1", "Tubo", 10])

    reading = reading_of(made, columns(header_rows=(2,)))

    assert (reading.pages_received, reading.pages_read) == (2, 1)


@pytest.mark.parametrize(
    ("titles", "quantity", "ordered_title"),
    [
        (["Código", "Descrição", title], quantity, "Qtde pedida")
        for title in [
            "Envio obs.",
            "Data de entrega",
            "Medida",
            "Obs. de envio",
            "Data",
        ]
        for quantity in [None, "a conferir"]
    ]
    + [(["Ref", "Artigo", "Volume real"], 5, "Pedido")],
)
def test_an_ordered_quantity_is_not_given_because_a_tab_was_passed_over(
    titles: list[str], quantity: str | int | None, ordered_title: str
) -> None:
    made = book(["P-1", "Tubo", quantity], ["P-2", "Luva", quantity])
    for letter, title in zip("ABC", titles, strict=True):
        made.worksheets[0][f"{letter}1"] = title
    ordered = made.create_sheet("Pedido")
    ordered.append([*titles[:2], ordered_title])
    ordered.append(["P-1", "Tubo", 10])
    ordered.append(["P-2", "Luva", 20])

    reading = reading_of(made, columns())

    assert states(reading, "quantity") == [(FieldState.missing, None)] * 2
    assert column(reading, "item") == [("A2", "P-1"), ("A3", "P-2")]
    assert {f.page for f in reading.fields if f.name.endswith(".item")} == {2}
    assert (reading.pages_received, reading.pages_read) == (2, 1)


@pytest.mark.parametrize("ordered_first", [True, False], ids=["first", "blank-first"])
@pytest.mark.parametrize(
    "title", ["Qtde recebida NF", "Entregue do pedido", "Enviado NF"]
)
def test_an_order_word_in_a_delivery_title_does_not_pass_the_tab_over(
    title: str, ordered_first: bool
) -> None:
    ordered = ("Qtd pedida", 10, 20)
    tables: list[tuple[str, int | None, int | None]] = (
        [ordered, (title, 5, 6)] if ordered_first else [(title, None, None), ordered]
    )
    made = openpyxl.Workbook()
    made.remove(made.worksheets[0])
    for heading, one, two in tables:
        tab = made.create_sheet()
        tab.append([*HEADER[:2], heading])
        tab.append(["P-1", "Tubo", one])
        tab.append(["P-2", "Luva", two])

    reading = reading_of(made, columns())

    page = 1 if ordered_first else 2  # of the ordered tab, the one that is read
    assert {f.page for f in reading.fields if f.name.endswith(".item")} == {page}
    assert states(reading, "quantity") == [(FieldState.missing, None)] * 2
    assert (reading.pages_received, reading.pages_read) == (2, 1)


@pytest.mark.parametrize("note", [None, "Obs.", "Observação"])
def test_a_confirmed_ordered_column_keeps_its_values(note: str | None) -> None:
    made = book(["P-1", "Tubo", 10], ["P-2", "Luva", 20])
    made.worksheets[0]["C1"] = "Qtde pedida"
    if note:
        notes = made.create_sheet("Notas")
        notes.append([*HEADER[:2], note])
        notes.append(["P-1", "Tubo", "conferir"])

    reading = reading_of(made, columns())

    tabs = 2 if note else 1
    assert column(reading, "quantity") == [("C2", "10"), ("C3", "20")]
    assert (reading.pages_received, reading.pages_read) == (tabs, tabs)


@pytest.mark.parametrize("first", [True, False], ids=["first", "second"])
@pytest.mark.parametrize("unreadable", ["doze", None], ids=["words", "blank"])
def test_a_rival_under_the_same_unknown_titles_is_not_counted_as_read(
    unreadable: str | None, first: bool
) -> None:
    tables = [(10, 20), (unreadable, unreadable)]
    made = openpyxl.Workbook()
    made.remove(made.worksheets[0])
    for one, two in reversed(tables) if first else tables:
        tab = made.create_sheet()
        tab.append(["Part#", "Peça", "Envio"])
        tab.append(["P-1", "Tubo", one])
        tab.append(["P-2", "Luva", two])

    reading = reading_of(made, columns())

    assert (reading.pages_received, reading.pages_read) == (2, 1)
    assert column(reading, "quantity") == [("C2", "10"), ("C3", "20")]


def test_the_same_bytes_read_twice_give_the_same_reading() -> None:
    content = saved(untitled_table_and_notes())

    first = reading_of(content, columns())
    second = reading_of(content, columns())

    assert first == second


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


def test_with_no_proposal_nothing_is_read_but_hidden_text_is_told() -> None:
    made = book(["P-1", "Tubo", 5])
    made.worksheets[0].row_dimensions[2].hidden = True
    made.worksheets[0]["A1"], made.worksheets[0]["B1"] = "X", "Y"  # no titles
    made.worksheets[0]["C1"] = "Z"

    reading = reading_of(made, None)

    assert reading.status == RunStatus.reading_error
    assert (reading.pages_received, reading.pages_read, reading.fields) == (1, 0, [])
    assert [found.words for found in reading.hidden_text] == ["P-1 Tubo 5"]
