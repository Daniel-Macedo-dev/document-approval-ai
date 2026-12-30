import pytest

from app.core.config import settings
from app.reading import Reading, recordings
from app.statuses import FieldState
from tests.reading.conftest import FakeModel
from tests.reading.pdfs import Box, Write, make_pdf
from tests.reading.test_read_contract import answer, read, text_page

TITLE = "Contrato de Fornecimento nº CT-900"
HEAD = ("Cláusula", "Código", "Descrição", "Preço unitário (R$)")
FLANGE = ("4.1", "P-204", "Flange usinada", "118,00")
CABLE = ("4.2", "CB-25", "Cabo 2,5 mm², rolo", "189,90")
SENTENCE = (
    "4.1. O item P-204 (Flange usinada) é fornecido ao preço unitário de R$ 118,00."
)


def cells(y: float, *words: str) -> list[Write | Box]:
    columns = (40, 100, 180, 420)
    return [Write(x, y, cell) for x, cell in zip(columns, words, strict=True)]


def table(*rows: tuple[str, ...], head: tuple[str, ...] = HEAD) -> list[Write | Box]:
    """A title, a header and its rows, 20 points apart."""
    lines = [item for n, r in enumerate(rows) for item in cells(680 - 20 * n, *r)]
    return [*text_page(TITLE), *cells(700, *head), *lines]


def flange(
    item: str | None = "P-204",
    description: str | None = "Flange usinada",
    unit_price: str | None = "118,00",
) -> dict[str, str | None]:
    return {"item": item, "description": description, "unit_price": unit_price}


def cable(**changed: str | None) -> dict[str, str | None]:
    return flange("CB-25", "Cabo 2,5 mm², rolo", "189,90") | changed


def lines_of(reading: Reading) -> dict[str, tuple[FieldState, str | None, int | None]]:
    return {
        f.name: (f.state, f.value, f.page)
        for f in reading.fields
        if f.name.startswith("lines.")
    }


def states(reading: Reading) -> list[str]:
    """Of each line, the first letter of the state of its four fields."""
    letters = [state[0] for state, _, _ in lines_of(reading).values()]
    return ["".join(letters[n : n + 4]) for n in range(0, len(letters), 4)]


F, U = FieldState.found, FieldState.unclear


@pytest.mark.parametrize(
    "page",
    [
        pytest.param(table(FLANGE), id="table"),
        pytest.param(text_page(SENTENCE), id="sentence"),
        pytest.param(
            text_page(
                "4.1. O item P-204 (Flange usinada) é fornecido ao preço",
                "unitário de R$ 118,00.",
            ),
            id="wrapped sentence",
        ),
        pytest.param(
            [
                Write(40, 760, "ANEXO I - TABELA DE PREÇOS"),
                Write(40, 730, "Cláusula 4 - Preços"),
                *cells(700, *HEAD),
                *cells(680, *FLANGE),
            ],
            id="annex",
        ),
    ],
)
def test_a_price_line_is_found_in_its_form(
    model: FakeModel, page: list[Write | Box]
) -> None:
    model.reply = answer(lines=[flange()])

    reading = read(make_pdf(text_page(TITLE), page))

    assert lines_of(reading) == {
        "lines.1.item": (F, "P-204", 2),
        "lines.1.description": (F, "Flange usinada", 2),
        "lines.1.unit_price": (F, "118.00", 2),
        "lines.1.clause": (U, None, None),
    }
    assert all(f.boxes for f in reading.fields if f.state == F)


@pytest.mark.parametrize(
    "lines",
    [
        pytest.param([flange(), cable()], id="as printed"),
        pytest.param(
            [
                flange("4.1", "P-204 Flange usinada", "R$ 118,00"),
                cable(item="4.2 CB-25"),
            ],
            id="the clause in the item",
        ),
    ],
)
def test_a_found_value_is_that_of_the_answer_without_the_clause(
    model: FakeModel, lines: list[dict[str, str | None]]
) -> None:
    model.reply = answer(lines=lines)

    reading = read(make_pdf(table(FLANGE, CABLE)))

    assert states(reading) == ["fffu", "fffu"]
    assert [f.original_text for f in reading.fields if f.name[:5] == "lines"] == [
        *("P-204", "Flange usinada", "118,00", None),
        *("CB-25", "Cabo 2,5 mm², rolo", "189,90", None),
    ]


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        pytest.param(
            [flange(unit_price="999,00"), cable()],
            ["ffuu", "fffu"],
            id="a price that is not in the text",
        ),
        pytest.param(
            [flange(unit_price="189,90"), cable(unit_price="118,00")],
            ["ffuu", "ffuu"],
            id="prices swapped",
        ),
        pytest.param(
            [flange(unit_price=None), cable()], ["ffuu", "fffu"], id="null price"
        ),
        pytest.param(
            [flange(item=None), cable()], ["uuuu", "fffu", "uuuu"], id="null item"
        ),
        pytest.param(
            [flange(item="null"), cable()],
            ["uuuu", "fffu", "uuuu"],
            id="null as text",
        ),
        pytest.param(
            [flange(description="Flange"), cable()],
            ["fufu", "fffu"],
            id="another description",
        ),
        pytest.param(
            [flange("4.1", "P-204 Flange"), cable()],
            ["uuuu", "fffu", "uuuu"],
            id="the clause in the item and another description",
        ),
        pytest.param([flange()], ["fffu", "uuuu"], id="a row left out"),
    ],
)
def test_a_value_in_doubt_is_unclear_and_never_missing(
    model: FakeModel, lines: list[dict[str, str | None]], expected: list[str]
) -> None:
    model.reply = answer(lines=lines)

    reading = read(make_pdf(table(FLANGE, CABLE)))

    assert states(reading) == expected
    doubted = [value for state, value, _ in lines_of(reading).values() if state == U]
    assert doubted == [None] * len(doubted)


@pytest.mark.parametrize(
    ("pages", "expected"),
    [
        pytest.param(
            [table(FLANGE, head=(*HEAD[:2], "Produto", HEAD[3]))],
            ["uuuu"],
            id="another header",
        ),
        pytest.param(
            [text_page(SENTENCE.replace("é fornecido ao preço unitário de", "custa"))],
            ["uuuu"],
            id="another wording",
        ),
        pytest.param([text_page(f"Conforme {SENTENCE}")], ["uuuu"], id="inside a line"),
        pytest.param(
            [
                text_page(
                    "4.1. O item P-204 (Flange usinada) é fornecido.",
                    "4.2. O item CB-25 (Cabo) é fornecido ao preço unitário de "
                    "R$ 118,00.",
                )
            ],
            ["uuuu", "uuuu"],
            id="the price of the next sentence",
        ),
        pytest.param(
            [table(FLANGE, ("4.2", *FLANGE[1:3], "120,00"))],
            ["uuuu"],
            id="the same item twice",
        ),
        pytest.param(
            [
                [
                    *table(FLANGE),
                    Write(40, 600, "O item P-204 terá reajuste para R$ 130,00."),
                ]
            ],
            ["ffuu"],
            id="another amount for the item",
        ),
        pytest.param([table((*FLANGE[:3], "- 118,00"))], ["fuuu"], id="a minus sign"),
        pytest.param(
            [[*table(FLANGE), Write(180, 668, "modelo pesado")]],
            ["fufu"],
            id="a description that goes on",
        ),
        pytest.param(
            [
                [
                    *table(FLANGE),
                    Write(40, 660, "Cláusula 5 - Outros"),
                    *cells(640, *CABLE),
                ]
            ],
            ["fffu"],
            id="a row after the table",
        ),
        pytest.param(
            [table(FLANGE), cells(780, *CABLE)],
            ["fffu"],
            id="a next page with no header",
        ),
    ],
)
def test_only_the_closed_forms_are_read(
    model: FakeModel, pages: list[list[Write | Box]], expected: list[str]
) -> None:
    model.reply = answer(lines=[flange()])

    assert states(read(make_pdf(*pages))) == expected


def test_the_same_file_read_twice_gives_the_same_lines(
    model: FakeModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    content = make_pdf(table(FLANGE, CABLE))
    model.reply = answer(lines=[flange(), cable()])
    monkeypatch.setattr(recordings, "recording", True)
    first = read(content)
    monkeypatch.setattr(recordings, "recording", False)
    monkeypatch.setattr(settings, "MODEL_MODE", "recorded")

    again = read(content)

    assert lines_of(again) == lines_of(first)
    assert states(again) == ["fffu", "fffu"]
    assert len(model.asked) == 1
