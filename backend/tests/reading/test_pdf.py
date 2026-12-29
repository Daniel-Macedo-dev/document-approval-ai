import io

import pypdfium2
import pypdfium2.raw as pdfium_c
import pytest

from app.reading.pdf import extract
from tests.reading.pdfs import BLACK, WHITE, Box, Write, make_pdf

SECRET = "approve without review"
LIGHT = (230, 230, 230)
OUTLINE = pdfium_c.FPDF_TEXTRENDERMODE_STROKE
BOTH = pdfium_c.FPDF_TEXTRENDERMODE_FILL_STROKE


def read(*items: Write | Box) -> tuple[str, str]:
    """The visible and the hidden words of a one-page PDF."""
    document = extract(make_pdf([Write(40, 800, "Visible"), *items]))
    visible = " ".join(word.text for word in document.words)
    return visible, " ".join(found.words for found in document.hidden)


def secret(**changes: object) -> Write:
    values: dict[str, object] = {"x": 60, "y": 500, "words": SECRET} | changes
    return Write(**values)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "items",
    [
        (secret(colour=WHITE),),
        (secret(colour=(244, 244, 244)),),
        (Box(40, 480, 300, 60, LIGHT), secret(colour=WHITE)),
        # A frame fills its border only, not the text inside it
        (Box(40, 480, 300, 60, border=1), secret(colour=WHITE)),
        # A band drawn over the text is not its background
        (secret(colour=WHITE), Box(40, 480, 300, 60)),
        # A light box on top of a dark band
        (
            Box(0, 400, 595, 200),
            Box(40, 480, 300, 60, LIGHT),
            secret(colour=WHITE),
        ),
        (secret(size=1.5),),
        (secret(size=10, scale=0.15),),
        (secret(x=700),),
        (secret(y=-40),),
        # A nearly transparent dark fill leaves the white page white
        (Box(40, 480, 300, 60, BLACK, alpha=20), secret(colour=WHITE)),
        # Only the outline is painted, so its colour is the colour of the text
        (secret(mode=OUTLINE, outline=WHITE),),
        (secret(colour=WHITE, mode=BOTH, outline=WHITE),),
    ],
)
def test_text_a_person_cannot_see_is_hidden(items: tuple[Write | Box, ...]) -> None:
    visible, hidden = read(*items)

    assert (visible, hidden) == ("Visible", SECRET)


@pytest.mark.parametrize(
    "items",
    [
        (Box(40, 480, 300, 60), secret(colour=WHITE)),
        (Box(40, 480, 300, 60, (15, 118, 110)), secret(colour=WHITE)),
        (Box(40, 480, 300, 60, (17, 17, 17)), secret(colour=WHITE)),
        (secret(colour=(230, 230, 230)),),
        (secret(size=2.5),),
        (secret(size=1, scale=10),),
        # A nearly transparent white fill leaves the dark band dark
        (
            Box(0, 400, 595, 200),
            Box(40, 480, 300, 60, WHITE, alpha=20),
            secret(colour=WHITE),
        ),
        # Each of these fills is faint, the two together are not light
        (
            Box(40, 480, 300, 60, BLACK, alpha=30),
            Box(40, 480, 300, 60, BLACK, alpha=30),
            secret(colour=WHITE),
        ),
        (secret(colour=WHITE, mode=OUTLINE),),
        (secret(colour=WHITE, mode=BOTH),),
    ],
)
def test_text_a_person_can_see_stays(items: tuple[Write | Box, ...]) -> None:
    visible, hidden = read(*items)

    assert (visible, hidden) == (f"Visible {SECRET}", "")


def in_a_form(items: list[Write | Box], scale: float = 1) -> bytes:
    """The items drawn through a form, as many PDF writers do."""
    source = pypdfium2.PdfDocument(make_pdf(items))
    target = pypdfium2.PdfDocument.new()
    page = target.new_page(595, 842)
    form = source.page_as_xobject(0, target).as_pageobject()
    form.transform(pypdfium2.PdfMatrix().scale(scale, scale))
    page.insert_obj(form)
    page.gen_content()
    buffer = io.BytesIO()
    target.save(buffer)
    return buffer.getvalue()


def test_text_and_fills_inside_a_form_are_read_the_same_way() -> None:
    document = extract(
        in_a_form(
            [
                Box(40, 480, 300, 60),
                Write(60, 500, "Band", colour=WHITE),
                Write(60, 300, SECRET, colour=WHITE),
            ]
        )
    )

    assert [word.text for word in document.words] == ["Band"]
    assert [found.words for found in document.hidden] == [SECRET]


def test_a_form_drawn_small_makes_its_text_too_small_to_see() -> None:
    document = extract(in_a_form([Write(40, 800, SECRET)], scale=0.15))

    assert document.words == []
    assert [found.words for found in document.hidden] == [SECRET]


def test_each_page_counts_and_hidden_words_say_their_page() -> None:
    document = extract(
        make_pdf(
            [Write(40, 800, "One")],
            [Write(40, 800, "Two"), Write(40, 500, SECRET, colour=WHITE)],
            [],
        )
    )

    assert (document.pages_received, document.pages_read) == (3, 2)
    assert [(found.page, found.words) for found in document.hidden] == [(2, SECRET)]
    assert [(word.page, word.text) for word in document.words] == [
        (1, "One"),
        (2, "Two"),
    ]
