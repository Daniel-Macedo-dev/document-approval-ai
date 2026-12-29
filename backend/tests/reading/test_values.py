import pytest

from app.reading.values import convert


@pytest.mark.parametrize(
    ("name", "printed", "value"),
    [
        ("total", "1.890,00", "1890.00"),
        ("total", "R$ 6.195,00", "6195.00"),
        ("unit_price", "18,9000", "18.90"),
        ("unit_price", "0,125", "0.125"),
        ("unit_price", "33,3350", "33.335"),
        ("freight", "0,00", "0.00"),
        ("discount", "-5,00", "-5.00"),
        ("line_total", "1890", "1890.00"),
        ("quantity", "100,0000", "100"),
        ("quantity", "1.200", "1200"),
        ("quantity", "36 cx", "36"),
        ("quantity", "2,5000 kg", "2.5"),
        ("quantity", "4 m²", "4"),
        ("issue_date", "17/11/2026", "2026-11-17"),
        ("due_date", "05/01/2027", "2027-01-05"),
        ("due_date.2", "05/01/2027", "2027-01-05"),
        ("valid_from", "01/01/2026", "2026-01-01"),
        ("valid_until", "31/12/2026", "2026-12-31"),
        ("delivered_on", "09/11/2026", "2026-11-09"),
        ("total", "1.250,0000", "1250.00"),
        ("lines.1.unit_price", "0,1234", "0.1234"),
        ("lines.1.quantity", "1,2500", "1.25"),
        ("quantity", "0,125 kg", "0.125"),
        # Three digits after the comma are decimals here: no thousands mark fits
        ("total", "1.250,000", "1250.00"),
        ("unit_price", "1,250", "1.25"),
        ("quantity", "1,250 kg", "1.25"),
        ("supplier_cnpj", "00.000.014/0001-00", "00000014000100"),
        ("recipient_cnpj", "11111111000111", "11111111000111"),
        ("number", "000812", "000812"),
        ("order_number", "PO-4471", "PO-4471"),
    ],
)
def test_a_printed_value_is_written_as_in_the_truth_files(
    name: str, printed: str, value: str
) -> None:
    assert convert(name, printed) == value


@pytest.mark.parametrize(
    ("name", "printed"),
    [
        ("total", "1890.00"),
        ("total", "0.125"),
        ("total", "1.89,00"),
        ("total", "—"),
        # More decimals than the kind of value has
        ("total", "1,250"),
        ("total", "10,000"),
        ("freight", "R$ 5,500"),
        ("lines.1.line_total", "12,345"),
        ("discount", "0,001"),
        ("lines.1.unit_price", "0,12345"),
        ("lines.1.quantity", "1,2345"),
        ("valid_from", "2026-01-01"),
        ("quantity", "12 x 3"),
        ("quantity", "cx"),
        ("issue_date", "2026-11-17"),
        ("issue_date", "31/02/2026"),
        ("issue_date", "7/1/2026"),
        ("supplier_cnpj", "00.000.014/0001-0"),
        ("recipient_cnpj", "111.111.110/0001-11"),
    ],
)
def test_a_value_that_would_need_a_guess_is_not_converted(
    name: str, printed: str
) -> None:
    assert convert(name, printed) is None
