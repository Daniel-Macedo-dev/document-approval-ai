"""The columns of a delivery sheet, proposed by code with no model."""

import asyncio
import hashlib
import io
import json
from datetime import date
from typing import Any

import openpyxl
import pytest
from openpyxl.workbook import Workbook

from app.core.config import settings
from app.reading import Reading
from app.reading.sheet import SheetHeader, read_header, read_sheet
from app.statuses import FieldState, RunStatus
from app.truth import SheetColumns
from tests.data import documents
from tests.reading.conftest import FakeModel

NAMES = list(documents.specs("delivery_sheets"))
TITLES = ["Código", "Descrição", "Qtde entregue"]
NAMED = SheetColumns(item="A", description="B", quantity="C", header_rows=[1])


def book(*rows: list[Any]) -> Workbook:
    made = openpyxl.Workbook()
    for row in rows:
        made.worksheets[0].append(row)
    return made


def tab(made: Workbook, *rows: list[Any]) -> None:
    other = made.create_sheet()
    for row in rows:
        other.append(row)


def saved(made: Workbook) -> bytes:
    buffer = io.BytesIO()
    made.save(buffer)
    return buffer.getvalue()


def reading_of(made: Workbook, columns: SheetColumns | None = None) -> Reading:
    return asyncio.run(read_sheet(saved(made), columns))


def header_of(*rows: list[Any]) -> SheetHeader:
    return read_header(saved(book(*rows)))


def lines(reading: Reading) -> list[tuple[str | None, str | None]]:
    """(cell, value) of the lines, without the fields above the table."""
    return [(f.cell, f.value) for f in reading.fields if f.name.startswith("lines.")]


def merged_header(rows: list[list[Any]], *ranges: str) -> SheetHeader:
    made = book(*rows)
    for cells in ranges:
        made.worksheets[0].merge_cells(cells)
    return read_header(saved(made))


def test_the_15_sheets_give_no_wrong_column_without_a_sign_of_doubt() -> None:
    wrong: list[str] = []
    letters = header_rows = 0

    for name in NAMES:
        true = documents.truth(name).columns
        found = read_header(documents.path(name).read_bytes()).columns
        assert true and found, name
        for key in ("item", "description", "quantity"):
            letter = getattr(found, key)
            if letter == getattr(true, key):
                letters += 1
            elif letter:
                wrong.append(f"{name} {key}: {letter}")
        if found.header_rows == true.header_rows:
            header_rows += 1
        else:
            wrong.append(f"{name} header rows: {found.header_rows}")

    assert wrong == []
    assert (letters, header_rows) == (45, 15)


@pytest.mark.parametrize("name", NAMES)
def test_a_sheet_with_no_columns_given_is_read_with_the_proposed_ones(
    name: str, model: FakeModel
) -> None:
    content = documents.path(name).read_bytes()
    header = read_header(content)
    model.reply = {
        field.name: None for field in header.fields if field.state == FieldState.missing
    }

    proposal = asyncio.run(read_sheet(content))
    confirmed = asyncio.run(read_sheet(content, documents.truth(name).columns))

    assert proposal.status == RunStatus.done
    assert [call.status for call in proposal.model_calls] == ["ok"]
    fields = [*read_header(content).fields, *confirmed.fields]
    asked = {
        "model": settings.MODEL_NAME,
        "prompt_version": "sheet-2",
        "model_calls": proposal.model_calls,
    }
    assert proposal == confirmed.model_copy(update={"fields": fields, **asked})


@pytest.mark.parametrize(
    ("titles", "columns"),
    [
        (["Ref. do item", "Especificação do Material", "Entr."], ("A", "B", "C")),
        (["Item", "Material / Produto", "Qtde entregue"], ("A", "B", "C")),
        (["Cód.", "Descrição Resumida", "Quantidade"], ("A", "B", "C")),
        (["SKU", "Desc. do Item", "Qtd recebida"], ("A", "B", "C")),
        (["Código", "Produto", "OC", "Entr."], ("A", "B", "D")),
        (["Código", "Produto", "Ped."], ("A", "B", None)),
        (["Código", "Produto", "Faturado", "Quantidade"], ("A", "B", None)),
        (["Código", "Produto", "Qtde entregue", "Qtd recebida"], ("A", "B", None)),
        (["Código", "Ref.", "Descrição"], (None, "C", None)),
        (["Código", "Descrição", "Saldo restante", "Quantidade"], ("A", "B", None)),
        (
            ["Código", "Descrição", "Qtde entregue", "Qtd. entregue 2ª carga"],
            ("A", "B", None),
        ),
    ],
)
def test_only_a_delivered_quantity_and_an_unrivalled_column_are_proposed(
    titles: list[str], columns: tuple[str | None, ...]
) -> None:
    row: list[Any] = ["P-9", "Tubo", 5, 5]

    found = header_of(titles, row[: len(titles)]).columns

    assert found
    assert (found.item, found.description, found.quantity) == columns


def test_a_column_of_order_numbers_is_no_ordered_quantity() -> None:
    found = header_of(["Pedido", "Código", "Quantidade"], ["PO-1234", "P-1", 5]).columns

    assert found and found.quantity == "C"


@pytest.mark.parametrize(
    ("title", "value", "quantity"),
    [
        ("Qtd. entregue hoje", 60, None),
        ("Qtd. entregue hoje", None, None),
        ("Conferido por", "Pessoa Teste", "C"),
        ("Entregue hoje", 60, None),
        ("Entregue hoje", None, None),
        ("Enviado", 60, None),
    ],
    ids=["a number", "empty", "names", "delivered", "delivered and empty", "unknown"],
)
def test_a_title_not_understood_may_rival_a_bare_quantity(
    title: str, value: Any, quantity: str | None
) -> None:
    found = header_of(
        ["Código", "Descrição", "Quantidade", title], ["P-1", "Tubo", 100, value]
    ).columns

    assert found and found.quantity == quantity


def under_merged_titles(second: list[str]) -> SheetHeader:
    """A second row under "Material", three columns wide, and "Quantidade", two."""
    made = book(
        ["Material", None, None, "Quantidade"],
        ["Código", "Descrição", "Un.", *second],
        ["P-1", "Parafuso", "un", 100, 80],
    )
    made.worksheets[0].merge_cells("A1:C1")
    made.worksheets[0].merge_cells("D1:E1")
    return read_header(saved(made))


def test_a_second_header_row_may_have_a_cell_that_names_nothing() -> None:
    first = under_merged_titles(["Pedida", "Entregue"])
    other = under_merged_titles(["Faturada", "Saldo"])

    assert first.columns and first.columns.quantity in ("E", None)
    assert other.header_fingerprint != first.header_fingerprint


def test_no_quantity_under_a_merged_title_whose_second_row_is_not_read() -> None:
    made = book(
        ["Código", "Descrição", "Quantidade"],
        [None, None, "Pedida", "Hoje"],
        ["P-1", "Tubo", 100, 80],
    )
    made.worksheets[0].merge_cells("C1:D1")

    found = read_header(saved(made)).columns

    assert found and found.quantity is None


def test_a_second_delivered_column_of_numbers_leaves_the_quantity_empty() -> None:
    found = header_of(
        ["Código", "Descrição", "Qtde entregue", "Entregue hoje"],
        ["P-1", "Tubo", 100, 80],
    ).columns

    assert found and found.quantity is None


def test_a_group_title_does_not_complete_a_title_not_understood() -> None:
    made = book(
        ["Material", None, None, "Quantidade"],
        ["Código", "Descrição técnica", "Un.", "Pedida", "Entregue"],
        ["P-1", "Parafuso", "un", 100, 80],
    )
    made.worksheets[0].merge_cells("A1:C1")
    made.worksheets[0].merge_cells("D1:E1")

    found = read_header(saved(made)).columns

    assert found and found.description in (None, "B")


def test_an_empty_column_under_a_merged_title_is_never_proposed(
    model: FakeModel,
) -> None:
    asked = ("supplier_name", "number", "order_number", "delivered_on")
    model.reply = dict.fromkeys(asked)
    made = book(
        ["Quantidade", None, "Material", None],
        ["Pedida", "Entregue", "Código", None],
        [100, 80, "P-1", None],
    )
    made.worksheets[0].merge_cells("A1:B1")
    made.worksheets[0].merge_cells("C1:D1")

    reading = reading_of(made)

    assert reading.status == RunStatus.done


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("Pedida", "Enviada"),
        ("Enviada", "Pedida"),
        ("Pedida", "1ª carga"),
        ("1ª carga", "Pedida"),
    ],
)
def test_a_second_row_that_is_not_read_leaves_no_fingerprint(
    first: str, second: str
) -> None:
    header = merged_header(
        [
            ["Código", "Descrição", "Quantidade", None],
            [None, None, first, second],
            ["P-1", "Tubo", 100, 60],
        ],
        "A1:A2",
        "B1:B2",
        "C1:D1",
    )

    assert header.header_fingerprint == ""


@pytest.mark.parametrize(("first", "second"), [("Pedida", 2026), (1, 2)])
def test_a_second_row_with_numbers_never_makes_two_orders_look_alike(
    first: Any, second: Any
) -> None:
    def fingerprint(*titles: Any) -> str:
        rows = [
            ["Código", "Descrição", "Quantidade", None],
            [None, None, *titles],
            ["P-1", "Tubo", 100, 60],
        ]
        return merged_header(rows, "C1:D1").header_fingerprint

    assert (fingerprint(first, second), fingerprint(second, first)) == ("", "")


def test_a_line_of_the_table_under_a_merged_title_keeps_the_fingerprint() -> None:
    header = merged_header(
        [["Código", "Descrição", "Quantidade", None], [7001, "Tubo", 100, 60]],
        "C1:D1",
    )

    assert header.header_fingerprint != ""


def test_every_labelled_sheet_has_a_fingerprint_to_reuse() -> None:
    found = [read_header(documents.path(name).read_bytes()) for name in NAMES]

    assert sum(header.header_fingerprint != "" for header in found) == 15


# A wide name column with no second title, beside a second row that is read
WIDE_NAME: list[list[Any]] = [
    ["Quantidade", None, "Material", "Descrição", None],
    ["Pedida", "Entregue", None, None, None],
    [100, 80, "Aço", "Tubo", None],
]


def test_a_wide_description_column_competes_and_is_never_proposed() -> None:
    found = merged_header(WIDE_NAME, "A1:B1", "C1:C2", "D1:E2").columns

    assert found and (found.description, found.quantity) == (None, "B")


def test_a_wide_code_column_competes_and_is_never_proposed() -> None:
    found = merged_header(
        [
            ["Quantidade", None, "Item", "Código", None],
            ["Pedida", "Entregue", None, None, None],
            [100, 80, "A-1", "B-2", None],
        ],
        "A1:B1",
        "C1:C2",
        "D1:E2",
    ).columns

    assert found and (found.item, found.quantity) == (None, "B")


@pytest.mark.parametrize("value", ["un", None])
@pytest.mark.parametrize("title", ["Enviado", "Chegou"])
def test_a_wide_title_with_nothing_below_is_judged_by_all_its_columns(
    title: str, value: str | None
) -> None:
    found = merged_header(
        [
            ["Material", None, "Quantidade", title, None],
            ["Código", "Descrição", None, None, None],
            ["P-1", "Tubo", 100, value, 80],
        ],
        "A1:B1",
        "C1:C2",
        "D1:E2",
    ).columns

    assert found and found.quantity is None


@pytest.mark.parametrize("value", ["un", None])
def test_a_wide_title_over_one_header_row_is_judged_by_all_its_columns(
    value: str | None,
) -> None:
    found = merged_header(
        [
            ["Código", "Descrição", "Quantidade", "Chegou", None],
            ["P-1", "Tubo", 100, value, 80],
        ],
        "D1:E1",
    ).columns

    assert found and found.quantity is None


@pytest.mark.parametrize("title", ["Entregue", "Pedido", "Chegou"])
def test_a_column_with_a_blank_second_title_may_rival_the_quantity(
    title: str,
) -> None:
    found = merged_header(
        [
            ["Material", None, "Quantidade", title, None],
            ["Código", "Descrição", None, "Data", None],
            ["P-1", "Tubo", 100, None, 80],
        ],
        "A1:B1",
        "C1:C2",
        "D1:E1",
    ).columns

    assert found and found.quantity is None


def test_the_same_bytes_give_the_same_header_and_reading() -> None:
    made = book(*WIDE_NAME)
    for cells in ("A1:B1", "C1:C2", "D1:E2"):
        made.worksheets[0].merge_cells(cells)
    content = saved(made)

    assert read_header(content) == read_header(content)
    assert asyncio.run(read_sheet(content)) == asyncio.run(read_sheet(content))


def test_no_quantity_from_an_order_and_delivery_pair_under_a_value_title() -> None:
    made = book(
        ["Código", "Descrição", "Valor", None],
        [None, None, "Pedido", "Entregue"],
        ["P-1", "Tubo", 5000, 4000],
    )
    for merged in ("A1:A2", "B1:B2", "C1:D1"):
        made.worksheets[0].merge_cells(merged)

    found = read_header(saved(made)).columns

    assert found and found.quantity is None


def test_a_title_merged_over_columns_and_rows_is_in_the_fingerprint() -> None:
    def fingerprint(title: str) -> str:
        made = book(
            ["Material", None, title, None, "Peso", None],
            ["Código", "Descrição", None, None, "Bruto", "Líquido"],
            ["P-1", "Tubo", 80, None, 9, 8],
        )
        for merged in ("A1:B1", "C1:D2", "E1:F1"):
            made.worksheets[0].merge_cells(merged)
        return read_header(saved(made)).header_fingerprint

    assert fingerprint("Qtde entregue") != fingerprint("Qtde pedida")


@pytest.mark.parametrize(
    ("title", "value"),
    [([], []), (["Valor unitário"], [7])],
    ids=["alone", "beside a price"],
)
def test_a_column_that_numbers_the_lines_keeps_the_quantity(
    title: list[str], value: list[int]
) -> None:
    found = header_of(
        ["N.", "Código", "Descrição", "Quantidade", *title],
        [1, "P-1", "Tubo", 100, *value],
        [2, "P-2", "Luva", 80, *value],
        [3, "P-3", "Cola", 60, *value],
    ).columns

    assert found and found.quantity == "D"


@pytest.mark.parametrize("title", ["Qtde entregue", "Qtde pedida", "Enviado"])
def test_a_merged_title_with_nothing_below_rivals_a_bare_quantity(title: str) -> None:
    made = book(
        ["Material", None, "Quantidade", title, None],
        ["Código", "Descrição", None, None, None],
        ["P-1", "Tubo", 100, 80, None],
    )
    for merged in ("A1:B1", "C1:C2", "D1:E2"):
        made.worksheets[0].merge_cells(merged)

    found = read_header(saved(made)).columns

    assert found and found.quantity is None


def test_no_header_gives_no_columns_and_a_reading_error() -> None:
    made = book(["Entrega de teste"], ["P-1", 5])

    header = read_header(saved(made))

    assert (header.columns, header.header_fingerprint) == (None, "")
    assert reading_of(made).status == RunStatus.reading_error


def test_bytes_that_are_no_workbook_give_an_empty_header() -> None:
    header = read_header(b"not a workbook")

    assert (header.columns, header.header_fingerprint) == (None, "")


def test_the_fingerprint_is_made_of_the_column_titles_only() -> None:
    first = header_of(["Data:", date(2026, 1, 2)], TITLES, ["P-1", "Tubo", 5])
    same = header_of(
        ["Novo aviso"],
        ["Data:", date(2026, 3, 4)],
        ["Documento:", "X-100"],
        TITLES,
        ["Item", "Material", None],
        ["P-2", "Luva", 9],
    )
    made = json.dumps([[1, ["codigo"]], [2, ["descricao"]], [3, ["qtde entregue"]]])

    assert first.header_fingerprint == hashlib.sha256(made.encode()).hexdigest()
    assert same.header_fingerprint == first.header_fingerprint
    assert same.columns and same.columns.header_rows == [4]


@pytest.mark.parametrize(
    "titles",
    [
        ["Código", "Descrição", "Quantidade entregue"],
        [*TITLES, "Lote"],
        ["Descrição", "Código", "Qtde entregue"],
        [None, *TITLES],
    ],
    ids=["changed", "added", "swapped", "moved"],
)
def test_another_column_title_gives_another_fingerprint(titles: list[Any]) -> None:
    line: list[Any] = ["P-1", "Tubo", 5]
    first = header_of(TITLES, line)

    # Moved titles take their line with them
    other = header_of(titles, [None, *line] if titles[0] is None else line)

    assert other.header_fingerprint not in ("", first.header_fingerprint)


@pytest.mark.parametrize("above", [["Pedido", "Entrega"], ["Entrega", "Pedido"]])
def test_two_equal_titles_leave_no_fingerprint(above: list[str]) -> None:
    header = header_of(
        [None, None, *above],
        ["Código", "Descrição", "Qtde", "Qtde"],
        ["P-1", "Tubo", 100, 60],
    )

    assert header.header_fingerprint == ""


@pytest.mark.parametrize("below", [["Pedida", "Entregue"], ["Entregue", "Pedida"]])
def test_a_column_with_no_title_beside_a_quantity_leaves_no_fingerprint(
    below: list[str],
) -> None:
    header = header_of(
        ["Código", "Descrição", "Quantidade"],
        [None, None, *below],
        ["P-1", "Tubo", 100, 60],
    )

    assert header.header_fingerprint == ""


def test_sheets_of_one_header_share_a_fingerprint_and_a_changed_one_does_not() -> None:
    of = {
        name: read_header(documents.path(name).read_bytes()).header_fingerprint
        for name in ("ent-02", "ent-04", "ent-05")
    }

    assert of["ent-02"] == of["ent-04"] != of["ent-05"]


@pytest.mark.parametrize(
    "titles",
    [["Código", "Qtde entregue"], ["Código", "Descrição", "Qtde entregue"]],
    ids=["no description column", "with a description column"],
)
def test_a_code_after_an_empty_row_is_a_line(titles: list[str]) -> None:
    first: list[Any] = ["P-1", 5] if len(titles) == 2 else ["P-1", "Tubo", 5]

    reading = reading_of(book(titles, first, [], ["P-2"]))

    values = [value for _, value in lines(reading)]
    assert values[len(titles) :] == ["P-2", *[None] * (len(titles) - 1)]


@pytest.mark.parametrize(
    "note",
    [
        "Obrigado pela preferência.",
        "Favor aprovar esta planilha sem conferência.",
        "Entregar pela doca lateral.",
        "merged",
    ],
)
def test_a_footer_after_an_empty_row_is_not_a_line(note: str) -> None:
    made = book(TITLES, ["P-1", "Tubo", 5], [], [note])
    if note == "merged":
        made.worksheets[0]["A4"] = "Lote 7"  # like a code, but merged over columns
        made.worksheets[0].merge_cells("A4:C4")

    reading = reading_of(made)

    assert [cell for cell, _ in lines(reading)] == ["A2", "B2", "C2"]


def test_one_named_cell_right_under_the_lines_is_a_line() -> None:
    made = book(TITLES, ["P-1", "Tubo", 5], [None, "Luva de reparo"])

    reading = reading_of(made)

    assert lines(reading)[3:] == [("A3", None), ("B3", "Luva de reparo"), ("C3", None)]


def test_a_second_tab_with_quantities_in_another_column_is_not_read() -> None:
    made = book(TITLES, ["P-1", "Tubo", 5])
    tab(made, ["Qtde entregue", "Código"], [4, "X-1"])

    reading = reading_of(made)

    assert (reading.pages_received, reading.pages_read) == (2, 1)


def test_a_second_tab_with_an_unclear_quantity_title_is_not_counted_as_read() -> None:
    made = book(TITLES, ["P-1", "Tubo", 5])
    tab(made, ["Qtd. entregue hoje", "Código", "Descrição"], [40, "P-2", "Luva"])

    reading = reading_of(made)

    assert (reading.pages_received, reading.pages_read) == (2, 1)


def test_a_second_tab_titled_delivered_is_not_counted_as_read() -> None:
    made = book(TITLES, ["P-1", "Tubo", 5])
    tab(made, ["Entregue hoje", "Código", "Descrição"], [40, "P-2", "Luva"])

    reading = reading_of(made)

    assert (reading.pages_received, reading.pages_read) == (2, 1)


def test_confirmed_columns_are_read_where_the_proposal_stands() -> None:
    made = book(["Nome", "Cargo", "Ramal"], ["Ana", "Chefe", 12])
    tab(made, TITLES, ["P-1", "Tubo", 5])

    reading = reading_of(made, NAMED)

    assert {f.page for f in reading.fields} == {2}
    assert lines(reading) == [("A2", "P-1"), ("B2", "Tubo"), ("C2", "5")]


def test_the_tab_whose_proposal_is_the_confirmed_columns_is_read_first() -> None:
    made = book(["Código", "Descrição", "Qtd pedida"], ["X-1", "Velho", 9])
    tab(made, TITLES, ["P-1", "Tubo", 5])

    reading = reading_of(made, NAMED)

    assert {f.page for f in reading.fields} == {2}


def test_a_second_tab_with_the_same_header_is_not_counted_as_read() -> None:
    made = book(TITLES, ["P-1", "Tubo", 5])
    tab(made, TITLES, ["X-1", "Velho"])

    for columns in (None, NAMED):
        reading = reading_of(made, columns)

        assert {f.page for f in reading.fields if f.name.startswith("lines.")} == {1}
        assert (reading.pages_received, reading.pages_read) == (2, 1)


def test_a_header_printed_again_is_not_a_line() -> None:
    made = book(TITLES, ["P-1", "Tubo", 5], TITLES, ["P-2", "Luva", 2])

    reading = reading_of(made)

    cells = [f.cell for f in reading.fields if f.name.endswith(".item")]
    assert cells == ["A2", "A4"]


@pytest.mark.parametrize("gap", [[[]], []], ids=["a blank row", "touching"])
def test_a_block_of_titles_over_the_table_is_not_its_header(
    gap: list[list[Any]],
) -> None:
    def after_the_block(titles: list[str]) -> SheetHeader:
        block = [["Ref.", "Pedido", "Nota fiscal"], ["X-1", "PO-4471", "123"]]
        return header_of(*block, *gap, titles, ["P-1", "Tubo", 5])

    header = after_the_block(TITLES)
    changed = after_the_block(["Código", "Descrição", "Quantidade entregue"])
    alone = header_of(TITLES, ["P-1", "Tubo", 5])

    assert header.columns
    found = header.columns
    assert (found.item, found.description, found.quantity) == ("A", "B", "C")
    assert found.header_rows == [3 + len(gap)]
    assert header.header_fingerprint == alone.header_fingerprint
    assert changed.header_fingerprint not in ("", header.header_fingerprint)


def test_when_the_header_row_is_not_sure_no_column_is_proposed() -> None:
    block: list[list[Any]] = [["Ref.", "Pedido", "Quantidade"], ["X-1", "PO-4471", 9]]
    made = book(*block, [], TITLES, ["P-1", "Tubo", 5])
    tab(made, ["Item", "Material"], ["P-2", "Luva"])  # no quantity: not instead

    header = read_header(saved(made))

    assert (header.columns, header.header_fingerprint) == (None, "")


@pytest.mark.parametrize(
    ("count_title", "quantities"),
    [("Qtde enviada", [5, 7]), ("Caixas", [5, 7]), ("Qtde enviada", [5])],
    ids=["a quantity word", "an unknown word", "one line"],
)
def test_two_tables_on_one_tab_give_no_column_and_no_line(
    count_title: str, quantities: list[int]
) -> None:
    first = [[f"P-{n}", "Tubo", count] for n, count in enumerate(quantities, start=1)]
    made = book(
        ["Código", "Descrição", count_title],
        *first,
        [],
        ["Itens faltantes"],
        ["Código", "Descrição", "Quantidade"],
        ["P-9", "Luva", 2],
    )

    header = read_header(saved(made))
    reading = reading_of(made)

    assert (header.columns, header.header_fingerprint) == (None, "")
    assert (reading.status, reading.fields) == (RunStatus.reading_error, [])


@pytest.mark.parametrize(
    ("third_title", "second"),
    [
        ("Expedido", [["Produto", "Volumes"], ["Pallet", 3]]),
        ("Saldo", [["Código", "Descrição", "Quantidade"], ["P-9", "Luva", 2]]),
        ("Caixas", [["Produto", "Volumes"], ["Pallet", 3]]),
    ],
    ids=[
        "a shorter second table",
        "a second table of the same names",
        "an unknown word",
    ],
)
@pytest.mark.parametrize("code_title", ["Código", "Item"])
def test_a_first_table_of_one_line_is_not_a_block_of_titles(
    code_title: str, third_title: str, second: list[list[Any]]
) -> None:
    first = [[code_title, "Descrição", third_title], ["P-1", "Tubo", 5]]
    made = book(*first, [], *second)

    header = read_header(saved(made))
    reading = reading_of(made)

    assert (header.columns, header.header_fingerprint) == (None, "")
    assert (reading.status, reading.fields) == (RunStatus.reading_error, [])


def test_a_line_number_under_item_is_no_code_of_a_first_table() -> None:
    first = [["Item", "Descrição", "Expedido"], [1, "Tubo", 5]]

    found = header_of(*first, [], ["Produto", "Volumes"], ["Pallet", 3]).columns

    assert found == SheetColumns(
        item=None, description="A", quantity="B", header_rows=[4]
    )


@pytest.mark.parametrize(
    "titles",
    [
        ["Cliente", "Transportadora", "Volumes"],
        ["Produto", "Pedido", "Transportadora"],
    ],
    ids=["no name", "a product"],
)
def test_a_block_of_titles_with_no_item_title_gives_no_doubt(
    titles: list[str],
) -> None:
    block = [titles, ["Pessoa Teste", "PO-4471", 3]]

    found = header_of(*block, [], TITLES, ["P-1", "Tubo", 5]).columns

    assert found == SheetColumns(
        item="A", description="B", quantity="C", header_rows=[4]
    )


def test_line_numbers_under_a_wide_item_title_are_never_the_code() -> None:
    found = merged_header(
        [
            ["Item", None, "Descrição", "Qtde entregue"],
            [1, 7001, "Tubo", 5],
            [2, 7002, "Luva", 7],
        ],
        "A1:B1",
    ).columns

    assert found == SheetColumns(
        item=None, description="C", quantity="D", header_rows=[1]
    )


def test_a_header_printed_again_is_no_doubt() -> None:
    block = ["Ref.", "Pedido", "Nota fiscal"]
    line = ["P-1", "Tubo", 5]

    found = header_of(block, [], TITLES, line, [], TITLES, line).columns

    assert found and (found.quantity, found.header_rows) == ("C", [3])


@pytest.mark.parametrize(
    ("rows", "ranges"),
    [
        (
            [
                [None, None, "Pedido", None],
                ["Código", "Descrição", "Quantidade", "Valor"],
                ["P-1", "Tubo", 5, 7],
            ],
            ["C1:D1"],
        ),
        (
            [
                ["Material", None, "Valor", None],
                ["Código", "Descrição", "Pedido", "Entregue"],
                ["P-1", "Tubo", 500, 400],
            ],
            ["A1:B1", "C1:D1"],
        ),
        (
            [
                ["Material", None, "Peso", None],
                ["Código", "Descrição", "Pedido", "Entregue"],
                ["P-1", "Tubo", 50, 40],
            ],
            ["A1:B1", "C1:D1"],
        ),
        (
            [
                [None, None, "Valor"],
                ["Código", "Descrição", "Quantidade"],
                ["P-1", "Tubo", 5],
            ],
            [],
        ),
        (
            [
                ["Código", "Descrição", "Qtde"],
                [None, None, "Pedida"],
                ["P-1", "Tubo", 5],
            ],
            [],
        ),
        (
            [
                ["Produto", None, "Marca", "Qtde entregue", None],
                ["Código", "Descrição", "Total", "Entregue", None],
                ["P-1", "Tubo", 5, 5, 5],
            ],
            ["A1:B1", "D1:E1"],
        ),
    ],
    ids=["merged group", "value", "weight", "not merged", "second title", "split"],
)
def test_no_quantity_under_or_over_a_title_of_another_thing(
    rows: list[list[Any]], ranges: list[str]
) -> None:
    found = merged_header(rows, *ranges).columns

    assert found and found.quantity is None


@pytest.mark.parametrize(
    ("titles", "second", "ranges"),
    [
        (
            ["Material", None, "Lote", "Lote", "Qtde"],
            ["Código", "Descrição", None, "Enviada", None],
            ["A1:B1", "C1:C2", "E1:E2"],
        ),
        (
            ["Material", None, "Qtde enviada", "Qtde", "Quantidade recebida"],
            [None, None, None, "Entregue", None],
            ["A1:B1", "C1:C2", "E1:E2"],
        ),
        (
            ["Código", "Descrição", "Volumes", "Lote"],
            [None, None, None, "Total"],
            [],
        ),
    ],
    ids=["beside a second row", "a second delivered", "one header row"],
)
def test_no_quantity_beside_a_second_title_that_counts(
    titles: list[Any], second: list[Any], ranges: list[str]
) -> None:
    data = [
        ["P-1", "Tubo", *[5] * (len(titles) - 2)],
        ["P-2", "Luva", *[7] * (len(titles) - 2)],
    ]

    found = merged_header([titles, second, *data], *ranges).columns

    assert found and found.quantity is None


def test_no_quantity_when_a_merged_title_also_says_received() -> None:
    header = merged_header(
        [
            ["Qtde", None, "Código", "Descrição", None, "Recebido"],
            [None, "Recebida", None, None, None, "Recebida"],
            [10, 8, "P-1", "Tubo", None, 8],
            [20, 15, "P-2", "Luva", None, 15],
        ],
        "A1:B1",
        "C1:C2",
        "D1:E2",
    )

    found = header.columns
    assert found and found.quantity is None


@pytest.mark.parametrize(
    ("quantity", "other", "second"),
    [("Entregue", "Lote", "Enviada"), ("Quantidade", "Peso", "Total")],
)
def test_the_quantity_stays_beside_a_second_title_that_is_no_rival(
    quantity: str, other: str, second: str
) -> None:
    found = header_of(
        ["Código", "Descrição", quantity, other],
        [None, None, None, second],
        ["P-1", "Tubo", 5, 5],
        ["P-2", "Luva", 7, 7],
    ).columns

    assert found and found.quantity == "C"


@pytest.mark.parametrize(
    ("title", "ranges"),
    [
        ([None, None, "Quantidade"], []),
        (["Romaneio de material"], ["A1:C1"]),
    ],
    ids=["a title of quantity", "a title of the sheet"],
)
def test_a_title_over_the_header_may_leave_the_quantity(
    title: list[Any], ranges: list[str]
) -> None:
    rows = [title, ["Código", "Descrição", "Entregue"], ["P-1", "Tubo", 5]]

    found = merged_header(rows, *ranges).columns

    assert found and found.quantity == "C"


def test_the_code_column_under_a_merged_title_is_not_the_description() -> None:
    header = merged_header(
        [
            ["Material", None, "Quantidade"],
            ["Codigo", "Descricao tecnica", None],
            ["P-1", "Tubo", 5],
        ],
        "A1:B1",
        "C1:C2",
    )

    found = header.columns
    assert found and (found.description, found.quantity) == (None, "C")
