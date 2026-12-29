import pytest

from app.reading.pdf import extract
from app.reading.search import Text
from tests.reading.pdfs import Write, make_pdf


def text_of(*items: Write) -> Text:
    return Text(extract(make_pdf(list(items))).words)


@pytest.mark.parametrize(
    ("page", "value"),
    [
        ("Total 1.250,00", "50"),
        ("Total 16.195,00", "6.195,00"),
        ("Total 6.195,005", "6.195,00"),
        ("Data 17/11/2026", "11"),
        ("Pedido PO-4471", "4471"),
        ("Pedido PO-4471", "PO"),
        ("CNPJ 00.000.014/0001-00", "0001"),
        ("Desconto -5,00", "5,00"),
        ("Desconto 5,00-", "5,00"),
        ("Nota 000812", "812"),
        ("Fornecedor Exemplo", "Exemp"),
    ],
)
def test_a_part_of_a_word_or_number_is_not_the_value(page: str, value: str) -> None:
    assert text_of(Write(40, 700, page)).find(value) == []


@pytest.mark.parametrize(
    ("page", "value"),
    [
        ("Total R$ 6.195,00.", "6.195,00"),
        ("Pedido: PO-4471, urgente", "PO-4471"),
        ("Vencimento em 20/12/2026.", "20/12/2026"),
        ("Fornecedor Exemplo Ltda. - filial", "Exemplo Ltda."),
        ("Qtde 50 un", "50"),
    ],
)
def test_a_whole_word_or_number_is_found(page: str, value: str) -> None:
    assert len(text_of(Write(40, 700, page)).find(value)) == 1


def test_baselines_a_hair_apart_are_one_line() -> None:
    text = text_of(Write(40, 700.45, "Flange"), Write(90, 700.55, "usinada"))

    (place,) = text.find("Flange usinada")

    assert len(place.boxes) == 1


def test_a_hyphen_at_the_end_of_a_line_is_still_a_hyphen() -> None:
    text = text_of(Write(100, 700, "Porca auto-"), Write(100, 688, "travante"))

    assert len(text.find("Porca auto- travante")) == 1


def test_a_value_on_two_lines_has_two_boxes() -> None:
    text = text_of(Write(100, 700, "Flange usinada"), Write(100, 688, "modelo pesado"))

    (place,) = text.find("Flange usinada modelo pesado")

    assert place.page == 1
    first, second = place.boxes
    assert first[0] == pytest.approx(100, abs=2)
    assert first[1] > second[3]
    for left, bottom, right, top in place.boxes:
        assert left < right
        assert bottom < top
