"""The values above the table of a sheet, read by code from what stands for a label."""

import asyncio
import io
from datetime import date, time
from typing import Any

import openpyxl
import pytest
from openpyxl.workbook import Workbook

from app.reading.sheet import read_header, read_sheet
from app.schemas.cases import ReadField
from app.statuses import FieldState
from app.truth import SheetColumns
from tests.data import documents

NAMES = list(documents.specs("delivery_sheets"))
TITLES = ["Código", "Descrição", "Qtde entregue"]
LINE = ["P-1", "Tubo", 5]
DAY = date(2026, 3, 4)
OTHER_DAY = date(2026, 3, 5)
# Missing with no label for them; the supplier name is not read at all yet
NO_LABEL = ["supplier_name", "number", "order_number"]
NUMBER_LABELS = [
    "Romaneio",
    "Romaneio de entrega",
    "Documento",
    "Comprovante",
    "Guia",
    "Guia de entrega",
    "Guia de remessa",
    "Remessa",
    "Entrega",
    "Aviso",
]
ORDER_LABELS = [
    "OC",
    "PO",
    "Pedido",
    "Ped",
    "Ped compra",
    "Pedido de compra",
    "Ordem de compra",
    "Pedido do cliente",
]


def not_read(name: str) -> ReadField:
    return ReadField(
        name=name,
        value=None,
        original_text=None,
        state=FieldState.missing,
        page=None,
        boxes=None,
        cell=None,
    )


MISSING = not_read("delivered_on")


def book(*rows: list[Any]) -> Workbook:
    made = openpyxl.Workbook()
    for row in rows:
        made.worksheets[0].append(row)
    return made


def saved(made: Workbook) -> bytes:
    buffer = io.BytesIO()
    made.save(buffer)
    return buffer.getvalue()


def sheet(*above: list[Any], below: tuple[list[Any], ...] = ()) -> bytes:
    """A table of one line, between the given rows."""
    return saved(book(*above, TITLES, LINE, [], *below))


def delivered_on(*above: list[Any], below: tuple[list[Any], ...] = ()) -> ReadField:
    return read_header(sheet(*above, below=below)).delivered_on


def read_as_day(cell: str, page: int = 1) -> ReadField:
    return ReadField(
        name="delivered_on",
        value="2026-03-04",
        original_text="04/03/2026",
        state=FieldState.found,
        page=page,
        boxes=None,
        cell=cell,
    )


def unclear(cell: str, text: str | None) -> ReadField:
    return ReadField(
        name="delivered_on",
        value=None,
        original_text=text,
        state=FieldState.unclear,
        page=1,
        boxes=None,
        cell=cell,
    )


@pytest.mark.parametrize(
    ("rows", "cell"),
    [
        ([["Data: 04/03/2026"]], "A1"),
        ([["Data: 04/03/2026", OTHER_DAY]], "A1"),
        ([["Data:", DAY]], "B1"),
        ([["Data", DAY]], "B1"),
        ([["Data:", "04/03/2026"]], "B1"),
        ([["Data", "04/03/2026"]], "B1"),
        ([["Data:"], [DAY]], "A2"),
        ([["Data"], ["04/03/2026"]], "A2"),
        ([["Data:", "Cliente:"], [DAY]], "A2"),
        ([["Data:", DAY], [OTHER_DAY]], "B1"),
        ([["Data", DAY], [DAY]], "B1"),
        ([["Data", DAY], ["12.345.678/0001-95"]], "B1"),
        ([["Data", DAY], ["Pessoa Teste"]], "B1"),
    ],
    ids=[
        "same cell",
        "only the same cell",
        "beside",
        "beside, no colon",
        "text beside",
        "text beside, no colon",
        "below",
        "below, no colon",
        "below, a label beside",
        "a colon does not look below a value",
        "beside and below",
        "a cnpj below",
        "a name below",
    ],
)
def test_a_date_is_read_from_each_place(rows: list[list[Any]], cell: str) -> None:
    assert delivered_on(*rows) == read_as_day(cell)


@pytest.mark.parametrize(
    ("merged", "rows", "cell"),
    [
        ("A1:B1", [["Data da entrega:", None, DAY]], "C1"),
        ("A1:A2", [["Data:"], [], [DAY]], "A3"),
    ],
    ids=["beside", "below"],
)
def test_a_date_of_a_merged_label_is_read(
    merged: str, rows: list[list[Any]], cell: str
) -> None:
    made = book(*rows, TITLES, LINE)
    made.worksheets[0].merge_cells(merged)

    assert read_header(saved(made)).delivered_on == read_as_day(cell)


@pytest.mark.parametrize(
    "form",
    [
        "4/3/26",
        "04-03-2026",
        "04.03.2026",
        "2026-03-04",
        "4/3",
        "4 de março",
        "4 MAR",
        "31/02/2026",
    ],
)
def test_another_form_of_a_date_is_unclear_in_each_place(form: str) -> None:
    assert delivered_on([f"Data: {form}"]) == unclear("A1", form)
    assert delivered_on(["Data:", form]) == unclear("B1", form)
    assert delivered_on(["Data:"], [form]) == unclear("A2", form)
    # also as a second candidate, below a date
    assert delivered_on(["Data", DAY], [form]) == unclear("B1", "04/03/2026")


@pytest.mark.parametrize(
    "label",
    [
        "Data da entrega:",
        "Entregue em:",
        "Recebido em:",
        "Data do recebimento:",
        "Entrega:",
        "Data:",
        "Expedição:",
        "Data de saída:",
        "Saída em:",
    ],
)
def test_each_label_of_a_delivery_date_is_known(label: str) -> None:
    assert delivered_on([label, DAY]) == read_as_day("B1")


@pytest.mark.parametrize(
    ("content", "text"),
    [
        (None, None),
        (4, "4"),
        (time(10, 30), "10:30:00"),
        ("amanhã", "amanhã"),
        ("Cliente:", "Cliente:"),
        ("#N/A", "#N/A"),
        ("=TODAY()", "=TODAY()"),
    ],
    ids=["empty", "number", "time", "words", "label", "error", "unsaved formula"],
)
def test_anything_but_a_date_beside_a_label_is_unclear(
    content: Any, text: str | None
) -> None:
    assert delivered_on(["Data:", content]) == unclear("B1", text)


def test_a_hidden_cell_beside_a_label_is_unclear_and_never_shown() -> None:
    made = book(["Data:", DAY], TITLES, LINE)
    made.worksheets[0].column_dimensions["B"].hidden = True

    assert read_header(saved(made)).delivered_on == unclear("B1", None)


@pytest.mark.parametrize(
    "rows",
    [
        [["Recebido em:", DAY], ["Entregue em:", OTHER_DAY]],
        [["Recebido em:", DAY], ["Entregue em:", "amanhã"]],
        [["Data", DAY], [OTHER_DAY]],
    ],
    ids=["another date", "not a date", "beside and below"],
)
def test_two_different_candidates_are_a_doubt(rows: list[list[Any]]) -> None:
    assert delivered_on(*rows) == unclear("B1", "04/03/2026")


def test_the_same_date_twice_is_read_from_the_first_cell() -> None:
    rows = [["Recebido em:", DAY], ["Entregue em:", DAY]]

    assert delivered_on(*rows) == read_as_day("B1")


@pytest.mark.parametrize(
    ("rows", "found"),
    [
        ([["Data:", OTHER_DAY], ["Entregue em:", DAY]], read_as_day("B2")),
        ([["Data:", DAY], ["Entregue em:", "amanhã"]], unclear("B2", "amanhã")),
        ([["Entregue em:"], [], ["Data:", DAY]], read_as_day("B3")),
    ],
    ids=["another date", "a strong doubt", "an empty strong label"],
)
def test_a_strong_label_wins_over_a_weak_one(
    rows: list[list[Any]], found: ReadField
) -> None:
    assert delivered_on(*rows) == found


@pytest.mark.parametrize(
    "row",
    [
        ["Pedido:", "PO-1", "Data:", DAY],
        ["OC 15", None, "Data:", DAY],
        ["Contrato", None, "Data:", DAY],
        ["NF 123", None, "Data:", DAY],
        ["Fatura:", "F-1", "Data:", DAY],
        ["Data: 04/03/2026", "Pedido 9"],
    ],
    ids=["order", "purchase order", "contract", "invoice", "bill", "same cell"],
)
def test_a_weak_label_beside_another_document_is_unclear(row: list[Any]) -> None:
    found = delivered_on(row)

    assert (found.state, found.value) == (FieldState.unclear, None)
    assert found.original_text == "04/03/2026"


@pytest.mark.parametrize(
    "row",
    [
        ["Fornecedor:", "Fictícia Ltda.", "Data:", DAY],
        ["Romaneio nº:", "X-100", "Data:", DAY],
        ["Nota de entrega 5", None, "Data:", DAY],
        ["Nota de remessa 5", None, "Data:", DAY],
        ["Pedido:", "PO-1", "Entregue em:", DAY],
    ],
    ids=["supplier", "number", "delivery note", "dispatch note", "a strong label"],
)
def test_a_date_beside_what_is_no_other_document_is_read(row: list[Any]) -> None:
    assert delivered_on(row) == read_as_day("D1")


@pytest.mark.parametrize(
    "below",
    [
        (["Entregue em:", OTHER_DAY],),
        (["Entregue em: 05/03/2026"],),
        (["Entregue em:"], [OTHER_DAY]),
        (["Entregue em", "=TODAY()"],),
    ],
    ids=["beside", "same cell", "below", "unsaved formula"],
)
def test_another_date_below_the_table_is_a_doubt(
    below: tuple[list[Any], ...],
) -> None:
    found = delivered_on(["Data:", DAY], below=below)

    assert found == unclear("B1", "04/03/2026")


@pytest.mark.parametrize(
    "below",
    [
        ["Entregue em:", DAY],
        ["Expedição:", "Cauã Fonseca"],
        ["Expedição:", OTHER_DAY],
        ["Recebido por:", "Pessoa Teste"],
        ["Entregue em:", "Cauã Fonseca"],
        ["Entregue em:"],
    ],
    ids=["same date", "a name", "a weak label", "another label", "no date", "empty"],
)
def test_what_is_below_the_table_leaves_the_date(below: list[Any]) -> None:
    assert delivered_on(["Data:", DAY], below=(below,)) == read_as_day("B1")


def test_a_strong_label_below_the_table_is_read_when_nothing_is_above() -> None:
    assert delivered_on(below=(["Entregue em:", DAY],)) == read_as_day("B4")


@pytest.mark.parametrize(
    "rows",
    [
        [["Data de validade:", DAY]],
        [["Entrega nº", DAY]],
        [["Entrega nº:"], [DAY]],
        [["Data"]],
        [["Data"], ["Cliente: Pessoa Teste"]],
    ],
    ids=[
        "another label",
        "a number",
        "a number, with a colon",
        "nothing",
        "a label below",
    ],
)
def test_what_is_no_label_or_has_nothing_gives_no_date(
    rows: list[list[Any]],
) -> None:
    assert delivered_on(*rows) == MISSING


def test_the_number_of_a_delivery_is_no_candidate_for_its_date() -> None:
    assert delivered_on(["Entrega nº:", "X-100"], ["Data:", DAY]) == read_as_day("B2")


@pytest.mark.parametrize(
    "content",
    [
        saved(book(TITLES, LINE, ["Data:", DAY])),
        saved(book(["Data:", DAY])),
        b"not a workbook",
    ],
    ids=["a weak label below the header", "no header", "no workbook"],
)
def test_nothing_is_read_with_no_header_or_weakly_below(content: bytes) -> None:
    assert read_header(content).delivered_on == MISSING


def test_the_date_is_taken_from_the_tab_of_the_proposal() -> None:
    made = book(["Data:", date(2026, 1, 2)])
    table = made.create_sheet()
    for row in (["Data:", DAY], TITLES, LINE):
        table.append(row)

    assert read_header(saved(made)).delivered_on == read_as_day("B1", page=2)


def test_the_header_has_four_fields_and_says_which_are_empty() -> None:
    header = read_header(sheet(["Data:", DAY]))
    nothing = read_header(b"not a workbook")

    assert header.fields == [*map(not_read, NO_LABEL), read_as_day("B1")]
    assert header.empty == NO_LABEL
    assert nothing.empty == [*NO_LABEL, "delivered_on", "columns"]


def test_a_reading_with_no_columns_given_has_the_fields_before_the_lines() -> None:
    content = sheet(["Data:", DAY])
    named = SheetColumns(item="A", description="B", quantity="C", header_rows=[2])

    proposed = asyncio.run(read_sheet(content))
    confirmed = asyncio.run(read_sheet(content, named))

    assert proposed.fields == [*read_header(content).fields, *confirmed.fields]
    assert [field.name for field in confirmed.fields] == [
        "lines.1.item",
        "lines.1.description",
        "lines.1.quantity",
    ]


def test_the_same_bytes_give_the_same_fields_twice() -> None:
    content = sheet(["Data:", DAY], ["Entregue em:", "amanhã"])

    assert read_header(content) == read_header(content)
    assert asyncio.run(read_sheet(content)) == asyncio.run(read_sheet(content))


def test_the_15_sheets_give_their_delivery_date() -> None:
    wrong: list[str] = []
    right = 0

    for name in NAMES:
        true = documents.truth(name).fields["delivered_on"]
        header = read_header(documents.path(name).read_bytes())
        assert header.supplier_name == not_read("supplier_name"), name
        found = header.delivered_on
        if found.value is None:
            continue
        if (found.value, found.cell) == (true.value, true.cell):
            right += 1
        else:
            wrong.append(f"{name} {found.cell}: {found.value!r}")

    assert wrong == []
    assert right == 15


def number_of(*above: list[Any]) -> ReadField:
    return read_header(sheet(*above)).number


def order_of(*above: list[Any]) -> ReadField:
    return read_header(sheet(*above)).order_number


def place(field: ReadField) -> tuple[FieldState, str | None, str | None]:
    return field.state, field.value, field.cell


@pytest.mark.parametrize(
    ("rows", "value", "cell"),
    [
        ([["Nº Pedido Compra", "PO-4471"]], "PO-4471", "B1"),
        ([["Pedido:", "PO4471"]], "PO4471", "B1"),
        ([["Pedido"], ["PO-4471"]], "PO-4471", "A2"),
        ([["Pedido:"], ["PO-4471"]], "PO-4471", "A2"),
        ([["Pedido: PO-4471"]], "PO-4471", "A1"),
        ([["Pedido: PO-4471", "PO-9"]], "PO-4471", "A1"),
        ([["Pedido:", "PO-4471"], ["PO-9"]], "PO-4471", "B1"),
    ],
    ids=[
        "beside, no colon",
        "beside",
        "below, no colon",
        "below",
        "same cell",
        "only the same cell",
        "a colon does not look below a value",
    ],
)
def test_an_order_is_read_from_each_place(
    rows: list[list[Any]], value: str, cell: str
) -> None:
    found = order_of(*rows)

    assert place(found) == (FieldState.found, value, cell)
    assert (found.name, found.original_text, found.page) == ("order_number", value, 1)


@pytest.mark.parametrize(
    ("merged", "rows", "cell"),
    [
        ("A1:B1", [["Nº do pedido:", None, "PO-4471"]], "C1"),
        ("A1:A2", [["Pedido:"], [], ["PO-4471"]], "A3"),
    ],
    ids=["beside", "below"],
)
def test_a_number_of_a_merged_label_is_read(
    merged: str, rows: list[list[Any]], cell: str
) -> None:
    made = book(*rows, TITLES, LINE)
    made.worksheets[0].merge_cells(merged)

    found = read_header(saved(made)).order_number

    assert place(found) == (FieldState.found, "PO-4471", cell)


@pytest.mark.parametrize("mark", ["", " nº"], ids=["bare", "with a number mark"])
@pytest.mark.parametrize("label", NUMBER_LABELS)
def test_each_label_of_a_sheet_number_is_known(label: str, mark: str) -> None:
    header = read_header(sheet([f"{label}{mark}:", "X-100"]))

    assert place(header.number) == (FieldState.found, "X-100", "B1")
    assert header.order_number == not_read("order_number")


@pytest.mark.parametrize("mark", ["", " nº"], ids=["bare", "with a number mark"])
@pytest.mark.parametrize("label", ORDER_LABELS)
def test_each_label_of_an_order_is_known(label: str, mark: str) -> None:
    header = read_header(sheet([f"{label}{mark}:", "PO-4471"]))

    assert place(header.order_number) == (FieldState.found, "PO-4471", "B1")
    assert header.number == not_read("number")


@pytest.mark.parametrize(
    ("content", "value"),
    [
        (8815, "8815"),
        ("8815", "8815"),
        ("ENT-0457", "ENT-0457"),
        ("PO4471", "PO4471"),
        ("E.5521", "E.5521"),
        ("ABCDEF/12-3.a", "ABCDEF/12-3.a"),
        (" RM-2210 ", "RM-2210"),
    ],
)
def test_each_form_of_a_number_is_read_as_written(content: Any, value: str) -> None:
    assert place(number_of(["Documento:", content])) == (FieldState.found, value, "B1")


@pytest.mark.parametrize(
    "form",
    ["ABCDEFG1", "ENT 0457", "sem número", "X--1", "É-12", "#N/A", "=A9"],
)
def test_another_form_of_a_number_is_unclear_in_each_place(form: str) -> None:
    beside = order_of(["Pedido:", form])
    below = order_of(["Pedido"], [form])

    assert place(beside) == (FieldState.unclear, None, "B1")
    assert place(below) == (FieldState.unclear, None, "A2")
    assert beside.original_text == below.original_text == form


def test_a_hidden_number_is_unclear_and_never_shown() -> None:
    made = book(["Pedido:", "PO-4471"], TITLES, LINE)
    made.worksheets[0].column_dimensions["B"].hidden = True

    found = read_header(saved(made)).order_number

    assert place(found) == (FieldState.unclear, None, "B1")
    assert found.original_text is None


@pytest.mark.parametrize(
    "content",
    [
        DAY,
        time(10, 30),
        "04/03/2026",
        "4/3",
        "4-mar-2026",
        "4 de março de 2026",
        "12.345.678/0001-95",
        "12345678000195",
    ],
)
@pytest.mark.parametrize("label", ["Entrega", "Documento"])
def test_a_date_or_a_cnpj_is_never_a_number(label: str, content: Any) -> None:
    alone = number_of([f"{label}:", content])
    other = number_of([f"{label}:", content], ["Romaneio:", "X-1"])

    assert alone.value is None
    assert place(other) == (FieldState.found, "X-1", "B2")


def test_a_number_label_with_only_a_date_or_a_cnpj_is_not_lost() -> None:
    cnpj = "12.345.678/0001-95"

    assert number_of(["Documento:", DAY]).state == FieldState.unclear
    assert number_of(["Documento:", cnpj]).state == FieldState.unclear
    assert number_of(["Entrega:", cnpj]).state == FieldState.unclear
    assert number_of(["Entrega:"]).state == FieldState.unclear
    # with a date, `Entrega` is the label of a date and of nothing else
    assert number_of(["Entrega:", DAY]) == not_read("number")
    assert number_of(["Entrega: 04/03/2026"]) == not_read("number")
    assert delivered_on(["Entrega:", DAY]) == read_as_day("B1")


@pytest.mark.parametrize(
    "label", ["Documento", "Nº OC", "PO", "Data", "Cliente:", "Remessa: 04/03/2026"]
)
def test_a_neighbour_that_is_a_label_is_never_a_value(label: str) -> None:
    beside = order_of(["Pedido:", label])
    below = order_of(["Pedido", label], ["PO-4471"])

    assert order_of(["Pedido", label]) == not_read("order_number")
    assert (beside.state, beside.value) == (FieldState.unclear, None)
    assert place(below) == (FieldState.found, "PO-4471", "A2")


@pytest.mark.parametrize(
    "rows",
    [
        [["Pedido:", "PO-1"], ["OC:", "PO-2"]],
        [["Pedido:", "PO-1"], ["OC:", "PO1"]],
        [["Pedido", "PO-1"], ["PO-2"]],
        [["Pedido:", "PO-1"], ["OC:", "a confirmar"]],
    ],
    ids=["another value", "another writing", "beside and below", "not a number"],
)
def test_two_different_numbers_are_a_doubt(rows: list[list[Any]]) -> None:
    found = order_of(*rows)

    assert place(found) == (FieldState.unclear, None, "B1")
    assert found.original_text == "PO-1"


def test_the_same_number_twice_is_read_from_the_first_cell() -> None:
    found = order_of(["Pedido:", "PO-1"], ["OC:", "PO-1"])

    assert place(found) == (FieldState.found, "PO-1", "B1")


def test_a_title_with_no_digit_under_it_is_set_aside_for_a_number() -> None:
    title = [["ROMANEIO DE ENTREGA"], ["Metalúrgica Fictícia Ltda."]]

    found = number_of(*title, ["Romaneio nº:", "ENT-0457"])

    assert place(found) == (FieldState.found, "ENT-0457", "B3")
    assert place(number_of(*title)) == (FieldState.unclear, None, "A2")


@pytest.mark.parametrize(
    ("label", "under"),
    [
        ("Romaneio:", "Metalúrgica Fictícia Ltda."),
        ("Romaneio", "Galpão 7"),
        ("Romaneio", "#N/A"),
    ],
    ids=["a label with a colon", "a digit", "not to be trusted"],
)
def test_what_else_is_unreadable_contests_a_number(label: str, under: str) -> None:
    found = number_of([label], [under], ["Documento:", "X-1"])

    assert place(found) == (FieldState.unclear, None, "A2")


@pytest.mark.parametrize(
    ("rows", "cell"),
    [
        ([["Entrega:", "EL-341"], ["Data:", DAY]], "B1"),
        ([["Entrega: EL-341"], ["Data:", DAY]], "A1"),
        ([["Entrega", "EL-341"], ["Data:", DAY]], "B1"),
    ],
    ids=["beside", "same cell", "no colon"],
)
def test_a_code_under_entrega_is_the_number_and_no_date(
    rows: list[list[Any]], cell: str
) -> None:
    header = read_header(sheet(*rows))

    assert place(header.number) == (FieldState.found, "EL-341", cell)
    assert header.delivered_on == read_as_day("B2")


def test_only_a_code_with_a_letter_under_entrega_is_no_date() -> None:
    assert delivered_on(["Entrega:", "EL-341"]) == MISSING
    assert delivered_on(["Entrega:", "4471"]) == unclear("B1", "4471")
    assert delivered_on(["Entregue em:", "EL-341"]) == unclear("B1", "EL-341")


def test_no_number_is_read_below_the_table_or_with_no_header() -> None:
    below = (["Pedido:", "PO-2"], ["Romaneio:", "X-1"])

    header = read_header(sheet(["Pedido:", "PO-1"], below=below))
    nothing = read_header(saved(book(["Pedido:", "PO-1"])))

    assert place(header.order_number) == (FieldState.found, "PO-1", "B1")
    assert header.number == not_read("number")
    assert nothing.order_number == not_read("order_number")


def test_the_same_bytes_give_the_same_number_and_order_twice() -> None:
    content = sheet(["Documento:", "X-1"], ["Pedido:", "PO-1"], ["OC:", "PO-2"])

    first, second = read_header(content), read_header(content)

    assert (first.number.value, first.order_number.state) == ("X-1", FieldState.unclear)
    assert (first.number, first.order_number) == (second.number, second.order_number)


def test_the_15_sheets_give_their_numbers_and_orders() -> None:
    wrong: list[str] = []
    right: dict[str, list[str]] = {"number": [], "order_number": []}

    for name in NAMES:
        truth = documents.truth(name).fields
        header = read_header(documents.path(name).read_bytes())
        for field in (header.number, header.order_number):
            if field.value is None:
                continue
            true = truth.get(field.name)
            read = (field.value, field.original_text, field.cell)
            if true and read == (true.original_text, true.original_text, true.cell):
                right[field.name].append(name.removeprefix("ent-"))
            else:
                wrong.append(f"{name} {field.name} {field.cell}: {field.value!r}")

    assert wrong == []
    assert right == {
        "number": "01 03 05 06 07 10 11 12 13 15".split(),
        "order_number": "01 03 05 06 07 09 11 12 13 15".split(),
    }
