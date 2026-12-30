"""The fields above the table of a sheet that the model is asked for."""

import asyncio
import io
import re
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
NAMED = SheetColumns(item="A", description="B", quantity="C", header_rows=[5])
ASKED = ("supplier_name", "number", "order_number", "delivered_on")
ISO = "2026-03-04"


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
    """Code finds a number, an order and a date above the table, no supplier name."""
    above = (
        ["Romaneio:", "X-1"],
        ["Pedido:", "PO-4471"],
        [NAME],
        ["Data:", date(2026, 3, 4)],
    )
    return saved(book(*above, TITLES, LINE))


def reply(**given: str | None) -> dict[str, object]:
    """An answer to a question about all four fields."""
    return {name: given.get(name) for name in ASKED}


def reply_to(content: bytes, **given: str) -> dict[str, object]:
    """An answer to a question about what code leaves missing."""
    fields = read_header(content).fields
    return {f.name: given.get(f.name) for f in fields if f.state == FieldState.missing}


def reading_of(content: bytes, columns: SheetColumns | None = None) -> Reading:
    return asyncio.run(read_sheet(content, columns))


def by_code(content: bytes) -> list[ReadField]:
    """The fields with no model: those above the table, then the lines."""
    header = read_header(content)
    return [*header.fields, *reading_of(content, header.columns).fields]


def field_of(reading: Reading, name: str) -> ReadField:
    return next(field for field in reading.fields if field.name == name)


def empty_field(state: FieldState, name: str = "supplier_name") -> ReadField:
    return ReadField(
        name=name,
        value=None,
        original_text=None,
        state=state,
        page=None,
        boxes=None,
        cell=None,
    )


def found_field(
    name: str, value: str, text: str, cell: str, page: int = 1
) -> ReadField:
    return ReadField(
        name=name,
        value=value,
        original_text=text,
        state=FieldState.found,
        page=page,
        boxes=None,
        cell=cell,
    )


def found_name(text: str, cell: str, page: int = 1) -> ReadField:
    return found_field("supplier_name", NAME, text, cell, page)


def sent(model: FakeModel) -> str:
    """The document of the only call."""
    ((_, question),) = model.asked
    return str(question.content).split("<document>\n")[1].split("\n</document>")[0]


def asked_fields(model: FakeModel) -> list[str]:
    """The fields that the rules of the only call describe."""
    ((rules, _),) = model.asked
    return re.findall(r"^- (\w+):", str(rules.content), re.MULTILINE)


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
    model.reply = reply()

    reading_of(saved(made))

    assert sent(model) == (
        f"CONFERÊNCIA DE CARGA · {NAME}\n"
        "Emitente: | Metalúrgica Fictícia\n"
        "Código | Descrição | Qtde entregue"
    )


def test_the_model_sees_at_most_100_cells(model: FakeModel) -> None:
    notes = [f"nota solta {number}" for number in range(120)]
    model.reply = reply()

    reading_of(saved(book(*([note] for note in notes), TITLES, LINE)))

    assert sent(model) == "\n".join(notes[:100])


@pytest.mark.parametrize("state", [FieldState.found, FieldState.unclear])
def test_a_sheet_with_nothing_missing_costs_no_call(
    model: FakeModel, monkeypatch: pytest.MonkeyPatch, state: FieldState
) -> None:
    real = sheet._header
    value = NAME if state == FieldState.found else None
    own = empty_field(state).model_copy(update={"value": value})

    def filled(*args: Any) -> SheetHeader:
        return real(*args).model_copy(update={"supplier_name": own})

    monkeypatch.setattr(sheet, "_header", filled)

    reading = reading_of(a_sheet())

    assert model.asked == []
    assert reading.status == RunStatus.done
    assert reading.fields[0] == own
    assert (reading.model, reading.prompt_version, reading.model_calls) == ("", "", [])


def test_only_what_code_left_missing_is_asked(model: FakeModel) -> None:
    above = (["Romaneio:", "sem número"], ["Pedido:", "PO-4471"])
    content = saved(book(*above, TITLES, LINE))
    model.reply = {"supplier_name": None, "delivered_on": None}

    reading = reading_of(content)

    assert asked_fields(model) == ["supplier_name", "delivered_on"]
    ((_, question),) = model.asked
    assert str(question.content).startswith(
        "Give the supplier name, delivery date of the delivery sheet below."
    )
    assert reading.status == RunStatus.done
    assert field_of(reading, "number").state == FieldState.unclear
    assert field_of(reading, "order_number").value == "PO-4471"
    assert reading.fields == by_code(content)


@pytest.mark.parametrize(
    ("name", "row", "answered", "value", "cell"),
    [
        ("number", ["Ficha", 8815], "8815", "8815", "B1"),
        ("number", ["Carga · ENT-0457"], "ENT-0457", "ENT-0457", "A1"),
        ("order_number", ["Carga: PO-4471"], "PO-4471", "PO-4471", "A1"),
        ("order_number", ["Ficha", "PO.4471"], "PO.4471", "PO.4471", "B1"),
        ("delivered_on", ["Chegada", date(2026, 3, 4)], "04/03/2026", ISO, "B1"),
        ("delivered_on", ["Chegada: 04/03/2026"], "04/03/2026", ISO, "A1"),
    ],
    ids=[
        "a number cell",
        "after a dot",
        "after a label",
        "a whole cell",
        "a date cell",
        "a date in a text",
    ],
)
def test_a_value_that_code_left_empty_is_found_in_a_cell(
    model: FakeModel,
    name: str,
    row: list[Any],
    answered: str,
    value: str,
    cell: str,
) -> None:
    content = saved(book(row, TITLES, LINE, ["P-2", "Luva de reparo", 7]))
    model.reply = reply(**{name: answered})

    reading = reading_of(content)

    assert reading.status == RunStatus.done
    assert field_of(reading, name) == found_field(name, value, answered, cell)
    assert answered in sent(model)
    assert sent(model).endswith("\n" + " | ".join(TITLES))


@pytest.mark.parametrize(
    ("name", "answered"),
    [
        ("number", "88 15"),
        ("number", "ENT-04A7"),
        ("number", "12345678000195"),
        ("number", "04/03/2026"),
        ("number", "ENT-0458"),
        ("number", "881"),
        ("number", "ENT-9999"),
        ("number", "ENT-7777"),
        ("order_number", "PO 4471"),
        ("order_number", "12345678000195"),
        ("order_number", "PO-4472"),
        ("delivered_on", "4 de março de 2026"),
        ("delivered_on", "31/02/2026"),
        ("delivered_on", "2026-03-04"),
        ("delivered_on", "04/03/26"),
        ("delivered_on", "05/03/2026"),
    ],
)
def test_another_form_or_a_value_in_no_cell_is_unclear(
    model: FakeModel, name: str, answered: str
) -> None:
    made = book(
        ["Ficha", 8815, "88 15", "ENT-04A7", "12345678000195", "PO 4471"],
        ["Chegada", "4 de março de 2026", "31/02/2026", "2026-03-04", "04/03/26"],
        ["04/03/2026"],
        ["ENT-9999"],
        TITLES,
        ["P-1", "ENT-7777", 5],
    )
    made.worksheets[0].row_dimensions[4].hidden = True
    model.reply = reply(**{name: answered})

    reading = reading_of(saved(made))

    assert reading.status == RunStatus.done
    assert field_of(reading, name) == empty_field(FieldState.unclear, name)
    others = [field_of(reading, other) for other in ASKED if other != name]
    assert {field.state for field in others} == {FieldState.missing}


def test_the_sheet_number_is_not_taken_again_as_the_order_number(
    model: FakeModel,
) -> None:
    content = saved(book(["Romaneio:", "RM-15"], ["Ficha", "RM-15"], TITLES, LINE))
    model.reply = reply_to(content, order_number="RM-15")

    reading = reading_of(content)

    assert reading.status == RunStatus.done
    assert field_of(reading, "number") == found_field("number", "RM-15", "RM-15", "B1")
    order = empty_field(FieldState.unclear, "order_number")
    assert field_of(reading, "order_number") == order


def test_one_value_given_for_two_fields_is_taken_for_neither(model: FakeModel) -> None:
    model.reply = reply(number="8815", order_number="8815")

    reading = reading_of(saved(book(["Ficha", "8815"], TITLES, LINE)))

    assert reading.status == RunStatus.done
    for name in ("number", "order_number"):
        assert field_of(reading, name) == empty_field(FieldState.unclear, name)


@pytest.mark.parametrize(
    ("name", "rows", "answered"),
    [
        ("number", [["NF", "8815"]], "8815"),
        ("number", [["NF"], ["8815"]], "8815"),
        ("number", [["Ficha", "NF"], ["7-A", "8815"]], "8815"),
        ("number", [["Nº do contrato: 8815"]], "8815"),
        ("number", [["Seu pedido:", "PO-77"]], "PO-77"),
        ("order_number", [["NF:", "8815"]], "8815"),
        ("order_number", [["Romaneio", "RM-15"], ["Romaneio", "RM-16"]], "RM-15"),
        ("delivered_on", [["Data do pedido", "04/03/2026"]], "04/03/2026"),
        ("delivered_on", [["Data de emissão:", date(2026, 3, 4)]], "04/03/2026"),
        ("delivered_on", [["Vencimento: 04/03/2026"]], "04/03/2026"),
        ("delivered_on", [["Validade"], [date(2026, 3, 4)]], "04/03/2026"),
        ("delivered_on", [["Nota fiscal", date(2026, 3, 4)]], "04/03/2026"),
    ],
)
def test_a_value_behind_the_label_of_another_is_unclear(
    model: FakeModel, name: str, rows: list[list[Any]], answered: str
) -> None:
    content = saved(book(*rows, TITLES, LINE))
    model.reply = reply_to(content, **{name: answered})

    reading = reading_of(content)

    assert reading.status == RunStatus.done
    assert field_of(reading, name) == empty_field(FieldState.unclear, name)


def test_a_label_over_merged_cells_is_seen(model: FakeModel) -> None:
    made = book(["Contrato", None, "8815"], TITLES, LINE)
    made.worksheets[0].merge_cells("A1:B1")
    model.reply = reply(number="8815")

    reading = reading_of(saved(made))

    assert field_of(reading, "number") == empty_field(FieldState.unclear, "number")


@pytest.mark.parametrize(
    ("name", "rows", "answered", "value", "cell"),
    [
        ("number", [["Romaneio · RM-15"]], "RM-15", "RM-15", "A1"),
        ("number", [["Nota de entrega", "8815"]], "8815", "8815", "B1"),
        ("number", [["NF", "8815"], ["Ficha", "8815"]], "8815", "8815", "B2"),
        ("order_number", [["Pedido · PO-4471"]], "PO-4471", "PO-4471", "A1"),
        ("order_number", [["Seu pedido:", "PO-77"]], "PO-77", "PO-77", "B1"),
        ("delivered_on", [["Entregue em · 04/03/2026"]], "04/03/2026", ISO, "A1"),
        ("delivered_on", [["Data · 04/03/2026"]], "04/03/2026", ISO, "A1"),
    ],
)
def test_a_value_behind_its_own_or_an_unknown_label_is_found(
    model: FakeModel,
    name: str,
    rows: list[list[Any]],
    answered: str,
    value: str,
    cell: str,
) -> None:
    content = saved(book(*rows, TITLES, LINE))
    model.reply = reply_to(content, **{name: answered})

    reading = reading_of(content)

    assert reading.status == RunStatus.done
    assert field_of(reading, name) == found_field(name, value, answered, cell)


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
    model.reply = reply(supplier_name=NAME)

    reading = reading_of(saved(book(*rows, TITLES, LINE)))

    assert reading.status == RunStatus.done
    assert reading.fields[0] == found_name(text, cell)
    assert (reading.model, reading.prompt_version) == (settings.MODEL_NAME, "sheet-2")
    calls = [(call.step, call.status) for call in reading.model_calls]
    assert calls == [("read_sheet", "ok")]


def test_the_name_has_the_page_of_the_proposed_tab(model: FakeModel) -> None:
    made = book(["capa"])
    table = made.create_sheet()
    for row in ([NAME], TITLES, LINE):
        table.append(row)
    model.reply = reply(supplier_name=NAME)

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
        "04/03/2026",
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
    model.reply = reply()
    before = reading_of(content)
    model.reply = reply(supplier_name=answered)

    reading = reading_of(content)

    assert reading.status == RunStatus.done
    assert reading.fields == [empty_field(FieldState.unclear), *before.fields[1:]]


@pytest.mark.parametrize("answered", [None, "", "  ", "null"])
def test_no_value_in_the_answer_leaves_the_field_missing(
    model: FakeModel, answered: str | None
) -> None:
    content = saved(book([NAME], TITLES, LINE))
    model.reply = dict.fromkeys(ASKED, answered)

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
    assert (reading.model, reading.prompt_version) == (settings.MODEL_NAME, "sheet-2")
    assert [call.status for call in reading.model_calls] == [status]


def test_a_model_that_does_not_answer_keeps_what_code_found(model: FakeModel) -> None:
    content = a_sheet()
    model.error = ConnectionError()

    assert_no_answer(reading_of(content), content, "the model does not answer")


@pytest.mark.parametrize(
    ("answer", "done_reason", "status"),
    [
        ({"supplier_name": NAME}, "length", "the answer was cut"),
        (
            {"supplier_name": NAME, "quantity": "50"},
            "stop",
            "the answer does not match the schema",
        ),
        (
            {"supplier_name": NAME, "number": "X-2"},
            "stop",
            "the answer does not match the schema",
        ),
        ({}, "stop", "the answer does not match the schema"),
        ({"supplier_name": 5}, "stop", "the answer does not match the schema"),
    ],
    ids=["cut", "an extra field", "a field not asked", "a field left out", "a number"],
)
def test_an_answer_that_cannot_be_used_keeps_what_code_found(
    model: FakeModel, answer: dict[str, object], done_reason: str, status: str
) -> None:
    content = a_sheet()
    model.reply, model.done_reason = answer, done_reason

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
    above = ([NAME], ["Ficha", 8815], ["Carga: PO-4471"], [date(2026, 3, 4)])
    content = saved(book(*above, TITLES, LINE))
    model.reply = reply(
        supplier_name=NAME,
        number="8815",
        order_number="PO-4471",
        delivered_on="04/03/2026",
    )

    first, second = reading_of(content), reading_of(content)

    assert first.fields == second.fields
    assert first.fields[:4] == [
        found_name(NAME, "A1"),
        found_field("number", "8815", "8815", "B2"),
        found_field("order_number", "PO-4471", "PO-4471", "A3"),
        found_field("delivered_on", "2026-03-04", "04/03/2026", "A4"),
    ]


def test_read_document_reads_a_delivery_sheet(model: FakeModel) -> None:
    content = a_sheet()
    model.reply = {"supplier_name": NAME}

    reading = asyncio.run(read_document(content, DocumentType.delivery_sheet))

    assert reading == reading_of(content)
    assert reading.fields[0] == found_name(NAME, "A3")
