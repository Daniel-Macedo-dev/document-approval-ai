"""The orders that a column of the table of a sheet holds, read by code."""

from typing import Any

import pytest

from app.reading.sheet import SheetHeader, read_header
from app.schemas.cases import ReadField
from app.statuses import FieldState
from tests.data import documents
from tests.reading.test_above import LINE, NAMES, TITLES, book, place, saved

COLUMN_TITLES = [
    "OC",
    "PO",
    "Pedido",
    "Ped compra",
    "Pedido de compra",
    "Ordem de compra",
]
# Forms that are no order number; an unsaved formula is one more
OTHER_FORMS = [4471, "PO 4471", "PO-1/PO-2", "a confirmar", "=A1"]


def table(
    *orders: Any,
    title: str = "OC",
    above: tuple[list[Any], ...] = (),
    below: tuple[list[Any], ...] = (),
) -> bytes:
    """A table with a column of orders in A, one line for each."""
    lines = [[order, *LINE] for order in orders]
    return saved(book(*above, [title, *TITLES], *lines, *below))


def read(*orders: Any, **parts: Any) -> SheetHeader:
    return read_header(table(*orders, **parts))


def second(header: SheetHeader) -> ReadField:
    assert header.second_order
    return header.second_order


@pytest.mark.parametrize("title", COLUMN_TITLES)
def test_each_column_title_gives_the_order_with_its_cell(title: str) -> None:
    header = read("PO-4471", title=title)

    assert header.order_number == ReadField(
        name="order_number",
        value="PO-4471",
        original_text="PO-4471",
        state=FieldState.found,
        page=1,
        boxes=None,
        cell="A2",
    )
    assert header.second_order is None


@pytest.mark.parametrize("title", COLUMN_TITLES)
def test_a_second_different_order_is_given_apart(title: str) -> None:
    header = read("PO-4471", "PO-9", title=title)

    assert place(header.order_number) == (FieldState.found, "PO-4471", "A2")
    assert second(header) == ReadField(
        name="order_number.2",
        value="PO-9",
        original_text="PO-9",
        state=FieldState.found,
        page=1,
        boxes=None,
        cell="A3",
    )
    assert [field.name for field in header.fields] == [
        "supplier_name",
        "number",
        "order_number",
        "order_number.2",
        "delivered_on",
    ]


def test_a_repeated_order_gives_no_second_one() -> None:
    header = read("PO-4471", "po-4471", "PO-4471")

    assert place(header.order_number) == (FieldState.found, "PO-4471", "A2")
    assert header.second_order is None
    assert len(header.fields) == 4


@pytest.mark.parametrize("form", OTHER_FORMS)
def test_a_value_of_another_form_alone_leaves_the_order_unclear(form: Any) -> None:
    header = read(form)

    assert place(header.order_number) == (FieldState.unclear, None, "A2")
    assert header.order_number.original_text == str(form)
    assert header.second_order is None


@pytest.mark.parametrize("form", OTHER_FORMS)
def test_a_value_of_another_form_beside_an_order_is_not_lost(form: Any) -> None:
    header = read("PO-4471", form)

    assert place(header.order_number) == (FieldState.found, "PO-4471", "A2")
    assert place(second(header)) == (FieldState.unclear, None, "A3")
    assert second(header).name == "order_number.2"
    assert second(header).original_text == str(form)


def test_three_different_orders_leave_the_second_unclear() -> None:
    header = read("PO-1", "PO-2", "PO-3")

    assert place(header.order_number) == (FieldState.found, "PO-1", "A2")
    assert place(second(header)) == (FieldState.unclear, None, "A4")
    assert second(header).original_text == "PO-3"


@pytest.mark.parametrize("label", ["PO-9", "a confirmar"], ids=["other", "unclear"])
def test_a_label_that_differs_from_the_column_is_a_doubt(label: str) -> None:
    header = read("PO-4471", above=(["Pedido:", label],))

    assert place(header.order_number) == (FieldState.unclear, None, "B1")


def test_a_label_beside_a_column_with_no_order_is_a_doubt() -> None:
    header = read("a confirmar", above=(["Pedido:", "PO-4471"],))

    assert place(header.order_number) == (FieldState.unclear, None, "B1")
    assert header.second_order is None


def test_a_label_equal_to_the_column_is_found_at_the_label() -> None:
    header = read("po-4471", "PO-9", above=(["Pedido:", "PO-4471"],))

    assert place(header.order_number) == (FieldState.found, "PO-4471", "B1")
    assert place(second(header)) == (FieldState.found, "PO-9", "A4")


def test_a_footer_a_total_and_a_header_printed_again_are_no_doubt() -> None:
    header = read(
        "PO-4471",
        below=(
            ["Total", None, None, 5],
            ["OC", *TITLES],
            ["PO-9", *LINE],
            ["Subtotal"],
            [],
            ["Emitido por:", "Pessoa Teste"],
        ),
    )

    assert place(header.order_number) == (FieldState.found, "PO-4471", "A2")
    assert place(second(header)) == (FieldState.found, "PO-9", "A5")


def test_numbers_ordered_beside_delivered_are_no_order() -> None:
    content = saved(
        book(
            ["Código", "Descrição", "Pedido", "Entregue"],
            ["P-1", "Tubo", 100, 80],
            [None, None, "Total", 80],
        )
    )

    header = read_header(content)

    assert header.order_number.state == FieldState.missing
    assert header.second_order is None


@pytest.mark.parametrize("form", ["PO 4471", "PO-1/PO-2", "a confirmar", "=A1"])
def test_what_is_no_plain_number_beside_delivered_is_not_lost(form: str) -> None:
    content = saved(
        book(["Código", "Descrição", "Pedido", "Entregue"], ["P-1", "Tubo", form, 80])
    )

    found = read_header(content).order_number

    assert place(found) == (FieldState.unclear, None, "C2")
    assert found.original_text == form


@pytest.mark.parametrize(
    ("title", "quantity"),
    [("OC", "Entregue"), ("PO", "Entregue"), ("Pedido", "Quantidade")],
    ids=["oc", "po", "nothing says delivered"],
)
def test_numbers_under_a_column_of_orders_are_unclear(
    title: str, quantity: str
) -> None:
    content = saved(
        book(["Código", "Descrição", title, quantity], ["P-1", "Tubo", 100, 80])
    )

    found = read_header(content).order_number

    assert place(found) == (FieldState.unclear, None, "C2")


def test_the_column_is_read_when_the_header_row_is_not_sure() -> None:
    block: list[list[Any]] = [["Ref.", "Descrição", "Quantidade"], ["X-1", "Luva", 9]]
    titles = ["Código", "Descrição", "Pedido", "Qtde entregue"]
    content = saved(book(*block, [], titles, ["P-1", "Tubo", "PO-4471", 5]))

    header = read_header(content)

    assert header.columns is None
    assert place(header.order_number) == (FieldState.found, "PO-4471", "C5")


def test_the_same_bytes_give_the_same_orders_twice() -> None:
    content = table("PO-1", "PO-2", "a confirmar")

    first, again = read_header(content), read_header(content)

    assert first.fields == again.fields


def test_the_15_sheets_give_their_orders_from_labels_and_columns() -> None:
    wrong: list[str] = []

    for name in NAMES:
        truth = documents.truth(name).fields
        header = read_header(documents.path(name).read_bytes())
        if "order_number.2" in truth and not header.second_order:
            wrong.append(f"{name}: no order_number.2")
        for field in (header.order_number, header.second_order):
            if field is None or field.value is None:
                continue
            true = truth.get(field.name)
            read_as = (field.value, field.original_text, field.cell)
            if not true or read_as != (true.value, true.original_text, true.cell):
                wrong.append(f"{name} {field.name} {field.cell}: {field.value!r}")

    assert wrong == []


def test_the_sheet_with_two_orders_gives_both_from_its_column() -> None:
    header = read_header(documents.path("ent-09").read_bytes())

    assert place(header.order_number) == (FieldState.found, "PO-4509", "A7")
    assert place(second(header)) == (FieldState.found, "PO-4519", "A8")
