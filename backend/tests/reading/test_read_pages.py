"""An invoice of several pages: one question for each page, and the answers joined."""

import asyncio

import pytest

from app.core.config import settings
from app.reading import Reading, read_document, recordings
from app.schemas.cases import ReadField
from app.statuses import DocumentType, FieldState, RunStatus
from tests.reading.conftest import FakeModel
from tests.reading.pdfs import WHITE, Box, Write, answer, invoice_page, make_pdf


def read(content: bytes) -> Reading:
    return asyncio.run(read_document(content, DocumentType.invoice))


def fields(reading: Reading) -> dict[str, ReadField]:
    return {field.name: field for field in reading.fields}


def asked(model: FakeModel) -> list[str]:
    """The questions about the documents, without the rules."""
    return [str(human.content) for _system, human in model.asked]


def on_page(**shown: object) -> dict[str, object]:
    """The answer about a page that shows only what is given."""
    nothing = dict.fromkeys(answer())
    lists: dict[str, object] = {"due_dates": [], "order_numbers": [], "lines": []}
    return nothing | lists | shown


THIRD_LINE = {
    "item": "CT-7",
    "description": "Cantoneira",
    "quantity": "4",
    "unit_price": "10,00",
    "line_total": "40,00",
}
SECOND_PAGE: list[Write | Box] = [
    *(
        Write(x, 680, words)
        for x, words in zip((40, 110, 300, 390, 480), THIRD_LINE.values(), strict=True)
    ),
    Write(40, 640, "Pedido PO-9000"),
    Write(390, 610, "Total R$ 1.280,40"),
]
IMAGE_PAGE: list[Write | Box] = [Box(40, 40, 100, 100)]
HIDDEN_PAGE: list[Write | Box] = [Write(40, 500, "only hidden", colour=WHITE)]


def two_pages() -> bytes:
    return make_pdf(invoice_page(), SECOND_PAGE)


def test_each_page_is_one_question_and_the_lines_follow_in_page_order(
    model: FakeModel,
) -> None:
    second = on_page(lines=[THIRD_LINE], order_numbers=["PO-9000"])
    model.replies = [answer(), second]

    reading = read(two_pages())

    first_question, second_question = asked(model)
    assert "P-204" in first_question and "CT-7" not in first_question
    assert "CT-7" in second_question and "P-204" not in second_question
    assert (reading.status, reading.pages_received, reading.pages_read) == (
        RunStatus.done,
        2,
        2,
    )
    assert [call.status for call in reading.model_calls] == ["ok", "ok"]
    found = fields(reading)
    assert [name for name in found if name.endswith(".item")] == [
        "lines.1.item",
        "lines.2.item",
        "lines.3.item",
    ]
    items = [found[f"lines.{number}.item"] for number in (1, 2, 3)]
    assert [(f.value, f.state, f.page) for f in items] == [
        ("P-204", FieldState.found, 1),
        ("AR-10", FieldState.found, 1),
        ("CT-7", FieldState.found, 2),
    ]
    orders = [found["order_number"].value, found["order_number.2"].value]
    assert orders == ["PO-4471", "PO-9000"]


@pytest.mark.parametrize(
    "pages",
    [
        [invoice_page(), IMAGE_PAGE],
        [IMAGE_PAGE, invoice_page()],
        [invoice_page(), HIDDEN_PAGE],
    ],
    ids=["an image after", "an image before", "only hidden text"],
)
def test_a_page_with_no_visible_text_is_not_asked_and_not_counted(
    model: FakeModel, pages: list[list[Write | Box]]
) -> None:
    read(make_pdf(invoice_page()))

    reading = read(make_pdf(*pages))

    alone, among_others = asked(model)
    assert among_others == alone
    assert (reading.status, reading.pages_received, reading.pages_read) == (
        RunStatus.done,
        2,
        1,
    )
    hidden = [(text.page, text.words) for text in reading.hidden_text]
    assert hidden == ([(2, "only hidden")] if HIDDEN_PAGE in pages else [])


@pytest.mark.parametrize(
    ("name", "first", "second"),
    [
        ("number", "000123", "000999"),
        ("supplier_name", "Fornecedor Exemplo Ltda.", "Outra Empresa Ltda."),
        # Code would take the one of the block of the issuer, had it no answer
        ("supplier_cnpj", "00.000.014/0001-00", "22.222.222/0001-22"),
        ("recipient_cnpj", "11.111.111/0001-11", "22.222.222/0001-22"),
        ("issue_date", "17/11/2026", "18/11/2026"),
        ("freight", "1,00", "2,00"),
        ("other_charges", "1,00", "2,00"),
        ("taxes", "1,00", "2,00"),
        ("discount", "1,00", "2,00"),
        ("total", "1.280,40", "1.320,40"),
        # Another sign is another amount
        ("total", "-10,00", "10,00"),
        ("total", "10,00", "\u221210,00"),
    ],
)
def test_two_pages_that_give_different_values_leave_the_field_unclear(
    model: FakeModel, name: str, first: str, second: str
) -> None:
    model.replies = [answer(**{name: first}), on_page(**{name: second})]

    found = fields(read(two_pages()))

    doubted = found[name]
    assert doubted.state == FieldState.unclear
    assert (doubted.value, doubted.original_text) == (None, None)
    assert (doubted.page, doubted.boxes) == (None, None)
    # What only one page shows stays
    other = "issue_date" if name == "number" else "number"
    assert found[other].state == FieldState.found


@pytest.mark.parametrize(
    ("name", "first", "second", "value"),
    [
        ("total", "1.280,40", "R$ 1.280,40", "1280.40"),
        ("number", "000123", "123", "000123"),
        ("supplier_cnpj", "00.000.014/0001-00", "00000014000100", "00000014000100"),
        (
            "supplier_name",
            "Fornecedor Exemplo Ltda.",
            "FORNECEDOR EXEMPLO LTDA",
            "Fornecedor Exemplo Ltda.",
        ),
        # A page that gives nothing takes nothing from the other
        ("total", None, "1.280,40", "1280.40"),
        ("total", "1.280,40", "", "1280.40"),
    ],
)
def test_one_value_written_two_ways_is_no_conflict(
    model: FakeModel, name: str, first: str | None, second: str, value: str
) -> None:
    model.replies = [answer(**{name: first}), on_page(**{name: second})]

    found = fields(read(two_pages()))[name]

    assert (found.state, found.value) == (FieldState.found, value)
    assert found.original_text == (first or second)


@pytest.mark.parametrize(
    ("failure", "status"),
    [
        (ConnectionError("refused"), "the model does not answer"),
        ('{"number": "000', "the answer does not match the schema"),
    ],
    ids=["no answer", "broken"],
)
@pytest.mark.parametrize("answered", [0, 1])
def test_the_first_failed_answer_ends_the_reading_with_no_field(
    model: FakeModel, answered: int, failure: str | Exception, status: str
) -> None:
    model.replies = [*[answer()] * answered, failure]

    reading = read(make_pdf(invoice_page(), SECOND_PAGE, SECOND_PAGE))

    assert (reading.status, reading.fields) == (RunStatus.model_error, [])
    assert (reading.pages_received, reading.pages_read) == (3, answered)
    calls = [call.status for call in reading.model_calls]
    assert calls == ["ok"] * answered + [status]
    assert len(model.asked) == answered + 1


def test_reading_the_same_file_again_gives_the_same_fields(
    model: FakeModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    model.replies = [answer(), on_page(lines=[THIRD_LINE])]
    content = two_pages()
    monkeypatch.setattr(recordings, "recording", True)
    first = read(content)
    monkeypatch.setattr(recordings, "recording", False)
    monkeypatch.setattr(settings, "MODEL_MODE", "recorded")

    again = read(content)

    assert first.status == RunStatus.done
    assert again == first
    assert len(model.asked) == 2
    assert len(list(recordings.DIRECTORY.iterdir())) == 2
