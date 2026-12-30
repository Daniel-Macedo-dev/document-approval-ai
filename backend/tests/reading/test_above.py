"""The delivery date of a sheet, read by code from the cell beside its label."""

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
MISSING = ReadField(
    name="delivered_on",
    value=None,
    original_text=None,
    state=FieldState.missing,
    page=None,
    boxes=None,
    cell=None,
)


def book(*rows: list[Any]) -> Workbook:
    made = openpyxl.Workbook()
    for row in rows:
        made.worksheets[0].append(row)
    return made


def saved(made: Workbook) -> bytes:
    buffer = io.BytesIO()
    made.save(buffer)
    return buffer.getvalue()


def sheet(*above: list[Any]) -> bytes:
    """A table of one line, under the given rows."""
    return saved(book(*above, TITLES, LINE))


def delivered_on(*above: list[Any]) -> ReadField:
    return read_header(sheet(*above)).delivered_on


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


def test_a_date_beside_its_label_is_read_with_its_cell() -> None:
    assert delivered_on(["Data:", DAY]) == read_as_day("B1")


def test_a_date_after_a_merged_label_is_read() -> None:
    made = book(["Data da entrega:", None, DAY], TITLES, LINE)
    made.worksheets[0].merge_cells("A1:B1")

    assert read_header(saved(made)).delivered_on == read_as_day("C1")


def test_a_reading_with_no_columns_given_has_the_date_before_the_lines() -> None:
    content = sheet(["Data:", DAY])
    named = SheetColumns(item="A", description="B", quantity="C", header_rows=[2])

    proposed = asyncio.run(read_sheet(content))
    confirmed = asyncio.run(read_sheet(content, named))

    assert proposed.fields == [read_as_day("B1"), *confirmed.fields]
    assert [field.name for field in confirmed.fields] == [
        "lines.1.item",
        "lines.1.description",
        "lines.1.quantity",
    ]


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
        ("04/03/2026", "04/03/2026"),
        (None, None),
        (4, "4"),
        (time(10, 30), "10:30:00"),
        ("#N/A", "#N/A"),
        ("=TODAY()", "=TODAY()"),
    ],
    ids=["text date", "empty", "number", "time", "error", "unsaved formula"],
)
def test_anything_but_a_date_beside_a_label_is_unclear(
    content: Any, text: str | None
) -> None:
    found = delivered_on(["Data:", content])

    assert found == ReadField(
        name="delivered_on",
        value=None,
        original_text=text,
        state=FieldState.unclear,
        page=1,
        boxes=None,
        cell="B1",
    )


def test_a_hidden_cell_beside_a_label_is_unclear_and_never_shown() -> None:
    made = book(["Data:", DAY], TITLES, LINE)
    made.worksheets[0].column_dimensions["B"].hidden = True

    found = read_header(saved(made)).delivered_on

    assert (found.state, found.value, found.original_text, found.cell) == (
        FieldState.unclear,
        None,
        None,
        "B1",
    )


@pytest.mark.parametrize(
    "other", [date(2026, 3, 5), "amanhã"], ids=["another date", "not a date"]
)
def test_two_different_candidates_are_a_doubt(other: Any) -> None:
    found = delivered_on(["Data:", DAY], ["Entregue em:", other])

    assert (found.state, found.value) == (FieldState.unclear, None)


def test_the_same_date_twice_is_read_from_the_first_cell() -> None:
    assert delivered_on(["Data:", DAY], ["Entregue em:", DAY]) == read_as_day("B1")


@pytest.mark.parametrize(
    "row",
    [["Data", DAY], ["Data: 04/03/2026", DAY], ["Data de validade:", DAY]],
    ids=["no colon", "text after the colon", "another label"],
)
def test_what_is_no_label_of_a_delivery_date_gives_no_date(row: list[Any]) -> None:
    assert delivered_on(row) == MISSING


def test_the_number_of_a_delivery_is_no_candidate_for_its_date() -> None:
    assert delivered_on(["Entrega nº:", "X-100"], ["Data:", DAY]) == read_as_day("B2")


@pytest.mark.parametrize(
    "content",
    [
        saved(book(TITLES, LINE, ["Data:", DAY])),
        saved(book(["Data:", DAY])),
        b"not a workbook",
    ],
    ids=["below the header", "no header", "no workbook"],
)
def test_nothing_is_read_but_above_a_header(content: bytes) -> None:
    assert read_header(content).delivered_on == MISSING


def test_the_date_is_taken_from_the_tab_of_the_proposal() -> None:
    made = book(["Data:", date(2026, 1, 2)])
    table = made.create_sheet()
    for row in (["Data:", DAY], TITLES, LINE):
        table.append(row)

    assert read_header(saved(made)).delivered_on == read_as_day("B1", page=2)


def test_the_same_bytes_give_the_same_fields_twice() -> None:
    content = sheet(["Data:", DAY], ["Entregue em:", "amanhã"])

    assert read_header(content) == read_header(content)
    assert asyncio.run(read_sheet(content)) == asyncio.run(read_sheet(content))


def test_the_15_sheets_give_their_delivery_date() -> None:
    wrong: list[str] = []
    right = 0

    for name in NAMES:
        true = documents.truth(name).fields["delivered_on"]
        found = read_header(documents.path(name).read_bytes()).delivered_on
        if found.value is None:
            continue
        if (found.value, found.cell) == (true.value, true.cell):
            right += 1
        else:
            wrong.append(f"{name} {found.cell}: {found.value!r}")

    assert wrong == []
    assert right == 15
