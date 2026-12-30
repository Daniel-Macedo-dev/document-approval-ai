"""The supplier name of a sheet: the one value that the model is asked for."""

import asyncio
import io
from datetime import date
from typing import Any

import openpyxl
import pytest
from openpyxl.workbook import Workbook

from app.core.config import settings
from app.reading import Reading, read_document, sheet
from app.reading.sheet import SheetHeader, read_header, read_sheet
from app.schemas.cases import ReadField
from app.statuses import DocumentType, FieldState, RunStatus
from app.truth import SheetColumns
from tests.reading.conftest import FakeModel

TITLES = ["Código", "Descrição", "Qtde entregue"]
LINE = ["P-1", "Tubo galvanizado", 5]
NAME = "Aços Fictícios Ltda."
NAMED = SheetColumns(item="A", description="B", quantity="C", header_rows=[4])


def book(*rows: list[Any]) -> Workbook:
    made = openpyxl.Workbook()
    for row in rows:
        made.worksheets[0].append(row)
    return made


def saved(made: Workbook) -> bytes:
    buffer = io.BytesIO()
    made.save(buffer)
    return buffer.getvalue()


def a_sheet() -> bytes:
    """Code finds a number and an order above the table, and no supplier name."""
    above = (["Romaneio:", "X-1"], ["Pedido:", "PO-4471"], [NAME])
    return saved(book(*above, TITLES, LINE))


def reading_of(content: bytes, columns: SheetColumns | None = None) -> Reading:
    return asyncio.run(read_sheet(content, columns))


def by_code(content: bytes) -> list[ReadField]:
    """The fields with no model: those above the table, then the lines."""
    header = read_header(content)
    return [*header.fields, *reading_of(content, header.columns).fields]


def empty_name(state: FieldState) -> ReadField:
    return ReadField(
        name="supplier_name",
        value=None,
        original_text=None,
        state=state,
        page=None,
        boxes=None,
        cell=None,
    )


def found_name(text: str, cell: str, page: int = 1) -> ReadField:
    return ReadField(
        name="supplier_name",
        value=NAME,
        original_text=text,
        state=FieldState.found,
        page=page,
        boxes=None,
        cell=cell,
    )


def sent(model: FakeModel) -> str:
    """The document of the only call."""
    ((_, question),) = model.asked
    return str(question.content).split("<document>\n")[1].split("\n</document>")[0]


def test_the_model_sees_only_the_shown_cells_down_to_the_titles(
    model: FakeModel,
) -> None:
    made = book(
        [f"CONFERÊNCIA DE CARGA · {NAME}", None, None, "coluna oculta"],
        ["linha oculta"],
        ["Emitente:", "  Metalúrgica \n  Fictícia "],
        ["x" * 201],
        TITLES,
        LINE,
        ["P-2", "Luva de reparo", 7],
    )
    made.worksheets[0].row_dimensions[2].hidden = True
    made.worksheets[0].column_dimensions["D"].hidden = True
    hidden = made.create_sheet()
    hidden.append(["aba oculta"])
    hidden.sheet_state = "hidden"
    made.create_sheet().append(["outra aba"])
    model.reply = {"supplier_name": None}

    reading_of(saved(made))

    assert sent(model) == (
        f"CONFERÊNCIA DE CARGA · {NAME}\n"
        "Emitente: | Metalúrgica Fictícia\n"
        "Código | Descrição | Qtde entregue"
    )


def test_the_model_sees_at_most_100_cells(model: FakeModel) -> None:
    notes = [f"nota solta {number}" for number in range(120)]
    model.reply = {"supplier_name": None}

    reading_of(saved(book(*([note] for note in notes), TITLES, LINE)))

    assert sent(model) == "\n".join(notes[:100])


@pytest.mark.parametrize("state", [FieldState.found, FieldState.unclear])
def test_a_name_or_a_doubt_from_code_costs_no_call(
    model: FakeModel, monkeypatch: pytest.MonkeyPatch, state: FieldState
) -> None:
    real = sheet._header
    value = NAME if state == FieldState.found else None
    own = empty_name(state).model_copy(update={"value": value})

    def filled(*args: Any) -> SheetHeader:
        return real(*args).model_copy(update={"supplier_name": own})

    monkeypatch.setattr(sheet, "_header", filled)

    reading = reading_of(a_sheet())

    assert model.asked == []
    assert reading.status == RunStatus.done
    assert reading.fields[0] == own
    assert (reading.model, reading.prompt_version, reading.model_calls) == ("", "", [])


@pytest.mark.parametrize(
    ("rows", "text", "cell"),
    [
        ([[NAME]], NAME, "A1"),
        ([["Fornecedor", NAME]], NAME, "B1"),
        ([["Aços  Fictícios\nLtda."]], "Aços  Fictícios\nLtda.", "A1"),
        ([[f"CONFERÊNCIA DE CARGA · {NAME}"]], f"CONFERÊNCIA DE CARGA · {NAME}", "A1"),
        ([[f"Emitente: {NAME}"]], f"Emitente: {NAME}", "A1"),
        ([[f"Carga · Emitente: {NAME}"]], f"Carga · Emitente: {NAME}", "A1"),
        ([["Aviso"], [f"Emitente: {NAME}"], [NAME]], f"Emitente: {NAME}", "A2"),
    ],
    ids=["alone", "beside", "spaces", "after a dot", "after a label", "both", "first"],
)
def test_a_name_that_stands_in_a_cell_is_found(
    model: FakeModel, rows: list[list[Any]], text: str, cell: str
) -> None:
    model.reply = {"supplier_name": NAME}

    reading = reading_of(saved(book(*rows, TITLES, LINE)))

    assert reading.status == RunStatus.done
    assert reading.fields[0] == found_name(text, cell)
    assert (reading.model, reading.prompt_version) == (settings.MODEL_NAME, "sheet-1")
    calls = [(call.step, call.status) for call in reading.model_calls]
    assert calls == [("read_sheet", "ok")]


def test_the_name_has_the_page_of_the_proposed_tab(model: FakeModel) -> None:
    made = book(["capa"])
    table = made.create_sheet()
    for row in ([NAME], TITLES, LINE):
        table.append(row)
    model.reply = {"supplier_name": NAME}

    assert reading_of(saved(made)).fields[0] == found_name(NAME, "A1", page=2)


@pytest.mark.parametrize(
    "answered",
    [
        "Inventada Comércio Ltda.",
        "Aços",
        "Fictícios Ltda.",
        "Tubo da Linha Ltda.",
        "Oculta Comércio Ltda.",
        "12345",
        "2026-03-04 00:00:00",
        "=A1",
        "#N/A",
        "4 de março de 2026",
        "CNPJ 12.345.678/0001-95",
        "12.345.678/0001-95",
    ],
    ids=[
        "invented",
        "start of a name",
        "end of a name",
        "only in a line",
        "only hidden",
        "a number cell",
        "a date cell",
        "a formula with no result",
        "an error",
        "a date in words",
        "a labelled CNPJ",
        "a CNPJ",
    ],
)
def test_a_value_that_is_not_a_name_in_a_cell_is_unclear(
    model: FakeModel, answered: str
) -> None:
    made = book(
        [f"Emitente: {NAME}", 12345, date(2026, 3, 4)],
        ["=A1", "#N/A", "4 de março de 2026"],
        ["CNPJ 12.345.678/0001-95", "12.345.678/0001-95"],
        ["Oculta Comércio Ltda."],
        TITLES,
        ["P-1", "Tubo da Linha Ltda.", 5],
    )
    made.worksheets[0].row_dimensions[4].hidden = True
    content = saved(made)
    model.reply = {"supplier_name": None}
    before = reading_of(content)
    model.reply = {"supplier_name": answered}

    reading = reading_of(content)

    assert reading.status == RunStatus.done
    assert reading.fields == [empty_name(FieldState.unclear), *before.fields[1:]]


@pytest.mark.parametrize("answered", [None, "", "  ", "null"])
def test_no_name_in_the_answer_leaves_it_missing(
    model: FakeModel, answered: str | None
) -> None:
    content = a_sheet()
    model.reply = {"supplier_name": answered}

    reading = reading_of(content)

    assert (reading.status, len(model.asked)) == (RunStatus.done, 1)
    assert reading.fields == by_code(content)


def test_with_columns_given_there_is_no_call(model: FakeModel) -> None:
    reading = reading_of(a_sheet(), NAMED)

    assert model.asked == []
    assert (reading.status, reading.model_calls) == (RunStatus.done, [])


@pytest.mark.parametrize(
    "content",
    [b"not a workbook", saved(book([NAME], ["P-1", 5]))],
    ids=["no workbook", "no header"],
)
def test_with_nothing_to_read_there_is_no_call(
    model: FakeModel, content: bytes
) -> None:
    reading = reading_of(content)

    assert model.asked == []
    assert (reading.status, reading.fields) == (RunStatus.reading_error, [])
    assert (reading.model, reading.prompt_version, reading.model_calls) == ("", "", [])


def assert_no_answer(reading: Reading, content: bytes, status: str) -> None:
    assert reading.status == RunStatus.model_error
    assert reading.fields == by_code(content)
    assert (reading.model, reading.prompt_version) == (settings.MODEL_NAME, "sheet-1")
    assert [call.status for call in reading.model_calls] == [status]


def test_a_model_that_does_not_answer_keeps_what_code_found(model: FakeModel) -> None:
    content = a_sheet()
    model.error = ConnectionError()

    assert_no_answer(reading_of(content), content, "the model does not answer")


@pytest.mark.parametrize(
    ("reply", "done_reason", "status"),
    [
        ({"supplier_name": NAME}, "length", "the answer was cut"),
        (
            {"supplier_name": NAME, "quantity": "50"},
            "stop",
            "the answer does not match the schema",
        ),
        ({"supplier_name": 5}, "stop", "the answer does not match the schema"),
    ],
    ids=["cut", "an extra field", "a number"],
)
def test_an_answer_that_cannot_be_used_keeps_what_code_found(
    model: FakeModel, reply: dict[str, object], done_reason: str, status: str
) -> None:
    content = a_sheet()
    model.reply, model.done_reason = reply, done_reason

    assert_no_answer(reading_of(content), content, status)


def test_with_no_recording_the_reading_keeps_what_code_found(
    model: FakeModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    content = a_sheet()
    monkeypatch.setattr(settings, "MODEL_MODE", "recorded")

    reading = reading_of(content)

    assert model.asked == []
    assert_no_answer(reading, content, "no recorded answer")


def test_the_same_file_read_twice_gives_the_same_fields(model: FakeModel) -> None:
    content = a_sheet()
    model.reply = {"supplier_name": NAME}

    first, second = reading_of(content), reading_of(content)

    assert first.fields == second.fields
    assert first.fields[0] == found_name(NAME, "A3")


def test_read_document_reads_a_delivery_sheet(model: FakeModel) -> None:
    content = a_sheet()
    model.reply = {"supplier_name": NAME}

    reading = asyncio.run(read_document(content, DocumentType.delivery_sheet))

    assert reading == reading_of(content)
    assert reading.fields[0] == found_name(NAME, "A3")
