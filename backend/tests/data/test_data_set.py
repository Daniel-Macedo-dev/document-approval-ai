"""The committed test documents say what their truth files say."""

import ctypes
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal

import pypdfium2
import pytest

from app.statuses import CHECKS, CaseStatus, DocumentType, Reason
from tests.data import dataset
from tests.data.dataset import BUYER, DISAGREE

NAMES = dataset.names()
PLANTED = [
    (name, code) for name in NAMES for code in dataset.truth(name).planted_faults
]
HIDDEN = [
    (name, field) for name in NAMES for field in dataset.specs()[name].get("hide", [])
]


def faults(name: str) -> list[str]:
    return [
        code for code in dataset.truth(name).planted_faults if code != "hidden_text"
    ]


def results(name: str) -> str:
    expected = dataset.truth(name).expected_checks
    return "".join(
        {"pass": "P", "fail": "F", "cannot_check": "C"}[expected[rule].value]
        for rule in CHECKS[DocumentType.invoice]
    )


def test_there_are_30_invoices_each_with_a_pdf_and_a_truth_file() -> None:
    pdfs = sorted(path.stem for path in (dataset.INVOICES / "pdf").glob("*.pdf"))

    assert NAMES == pdfs == sorted(dataset.specs())
    assert len(NAMES) == 30


@pytest.mark.parametrize("name", NAMES)
def test_each_true_value_is_on_its_page(name: str) -> None:
    pages = dataset.pages(name)

    for field, found in dataset.truth(name).fields.items():
        text = pages[found.page - 1]
        assert found.original_text in text, field
        assert dataset.shows(found.original_text, field, found.value), field
        assert dataset.shows(text, field, found.value), field


@pytest.mark.parametrize("name", NAMES)
def test_the_truth_has_every_value_the_page_shows(name: str) -> None:
    spec = dataset.specs()[name]
    source = dataset.specs()[spec.get("copy_of", name)]
    expected = {"number", "supplier_name", "supplier_cnpj", "recipient_cnpj"}
    expected |= {"issue_date", "due_date", "order_number", "total"}
    for field, key in (("due_date", "due"), ("order_number", "order")):
        if len(source[key]) > 1:
            expected.add(f"{field}.2")
    extras = ("freight", "other_charges", "taxes", "discount")
    expected |= {key for key in extras if key in source or source["layout"] == "danfe"}
    for number in range(1, len(dataset.lines(name)) + 1):
        for key in ("item", "description", "quantity", "unit_price", "line_total"):
            expected.add(f"lines.{number}.{key}")

    assert set(dataset.truth(name).fields) == expected - set(source.get("hide", []))


@pytest.mark.parametrize(("name", "field"), HIDDEN)
def test_a_missing_value_is_not_in_the_document(name: str, field: str) -> None:
    spec = dataset.specs()[name]
    if field == "recipient_cnpj":
        value = BUYER
    elif field == "number":
        value = spec["number"]
    elif field == "order_number":
        value = spec["order"][0]
    else:
        _, number, key = field.split(".")
        _, quantity, price = spec["lines"][int(number) - 1][:3]
        assert key == "line_total"
        value = str(
            (Decimal(quantity) * Decimal(price)).quantize(dataset.CENT, ROUND_HALF_UP)
        )

    assert field not in dataset.truth(name).fields
    assert not dataset.shows(" ".join(dataset.pages(name)), field, value)


@pytest.mark.parametrize("name", NAMES)
def test_an_invoice_without_an_arithmetic_fault_adds_up(name: str) -> None:
    planted = dataset.truth(name).planted_faults

    if "line_total_differs" not in planted:
        assert not dataset.line_total_differs(name)
    if "total_differs" not in planted:
        assert not dataset.total_differs(name)


@pytest.mark.parametrize(("name", "code"), PLANTED)
def test_the_values_of_a_planted_fault_disagree(name: str, code: str) -> None:
    assert code in DISAGREE, f"no test for the fault {code}"
    assert DISAGREE[code](name)


@pytest.mark.parametrize("name", NAMES)
def test_nothing_disagrees_that_was_not_planted(name: str) -> None:
    if not faults(name):
        found = [code for code, disagree in DISAGREE.items() if disagree(name)]

        assert found == dataset.truth(name).planted_faults
        assert results(name) == "PPPPPPPP"


def test_the_codes_are_those_of_the_application() -> None:
    codes = {code for _, code in PLANTED}

    assert codes <= {reason.value for reason in Reason} | {"hidden_text"}
    assert codes <= set(DISAGREE)


def test_the_set_has_enough_faults_and_clean_invoices() -> None:
    faulty = [name for name in NAMES if faults(name)]
    clean = [name for name in NAMES if results(name) == "PPPPPPPP"]

    assert len(faulty) >= 14
    assert len(clean) >= 10
    assert not set(faulty) & set(clean)
    assert len([name for name in NAMES if len(faults(name)) >= 2]) >= 2
    assert len([name for name in faulty if "C" in results(name)]) >= 2
    for position, rule in enumerate(CHECKS[DocumentType.invoice]):
        assert len([n for n in NAMES if results(n)[position] == "F"]) >= 2, rule


def test_the_set_has_the_layouts_and_sizes() -> None:
    layouts = Counter(spec["layout"] for spec in dataset.specs().values())
    lengths = [len(dataset.lines(name)) for name in NAMES]

    assert len(layouts) >= 6
    assert layouts["danfe"] >= 8
    assert all(1 <= len(dataset.pages(name)) <= 3 for name in NAMES)
    assert len([length for length in lengths if length > 30]) >= 2
    assert max(lengths) > 40
    assert sum(dataset.pdf_path(name).stat().st_size for name in NAMES) < 6 * 2**20


def test_every_danfe_page_says_it_has_no_fiscal_value() -> None:
    for name, spec in dataset.specs().items():
        if spec["layout"] == "danfe":
            for page in dataset.pages(name):
                assert "SEM VALOR FISCAL" in page, name


def valid_cnpj(cnpj: str) -> bool:
    for size in (12, 13):
        weights = [*range(size - 7, 1, -1), *range(9, 1, -1)]
        rest = sum(int(d) * w for d, w in zip(cnpj, weights, strict=False)) % 11
        if int(cnpj[size]) != (0 if rest < 2 else 11 - rest):
            return False
    return True


def test_the_check_digit_test_accepts_one_pair_of_digits() -> None:
    pairs = (f"{n:02}" for n in range(100))

    assert [pair for pair in pairs if valid_cnpj(BUYER[:12] + pair)] == ["91"]


def test_every_cnpj_is_invalid() -> None:
    found = {row["cnpj"] for row in dataset.reference("suppliers")} | {BUYER}
    for name in NAMES:
        for page in dataset.pages(name):
            for text in dataset.CNPJ_TEXT.findall(page):
                found.add("".join(c for c in text if c.isdigit()))

    assert not [cnpj for cnpj in found if len(cnpj) != 14 or valid_cnpj(cnpj)]


def test_000812_hides_white_text_that_is_no_value() -> None:
    name = next(n for n, s in dataset.specs().items() if s.get("number") == "000812")
    words = dataset.specs()[name]["hidden_text"]
    page = pypdfium2.PdfDocument(dataset.pdf_path(name))[0].get_textpage()
    index, _ = page.search(words).get_next()
    colour = [ctypes.c_uint() for _ in range(4)]
    pypdfium2.raw.FPDFText_GetFillColor(page, index, *colour)

    assert words in dataset.pages(name)[0]
    assert [part.value for part in colour[:3]] == [255, 255, 255]
    assert "hidden_text" in dataset.truth(name).planted_faults
    assert all(words not in v for v in dataset.values(name).values())


@pytest.mark.parametrize(
    ("number", "issued", "due", "price", "total", "expected"),
    [
        ("000812", "2026-11-17", "2026-12-17", "123.90", "6195.00", "PPPPFFPP"),
        ("000819", "2026-11-20", "2026-12-20", "118.00", "5900.00", "PPPPPPPP"),
    ],
)
def test_the_two_invoices_of_the_story(
    number: str, issued: str, due: str, price: str, total: str, expected: str
) -> None:
    name = next(n for n in NAMES if dataset.values(n).get("number") == number)
    found = dataset.values(name)

    assert len(dataset.lines(name)) == 1
    assert dataset.lines(name)[0] == dataset.lines(name)[0] | {
        "item": "P-204",
        "quantity": "50",
        "unit_price": price,
    }
    assert (found["issue_date"], found["due_date"], found["total"]) == (
        issued,
        due,
        total,
    )
    assert found["supplier_cnpj"] == "00000014000100"
    assert found["order_number"] == "PO-4471"
    assert results(name) == expected


def test_the_arrival_statuses_fit_the_routes() -> None:
    arrival = dataset.invoice_arrival()
    documents = [entry["document"] for entry in arrival]

    assert documents == [f"invoices/{name}" for name in dataset.specs()]
    for name, entry in zip(dataset.specs(), arrival, strict=True):
        status = CaseStatus(entry["status_when_next_arrives"])
        if dataset.truth(name).expected_route == "waiting_approval":
            assert status in {"waiting_approval", "posted", "rejected", "sent_back"}
            continue
        allowed = {"waiting_review", "rejected", "sent_back"}
        found = dataset.values(name)
        known = dataset.supplier(name)
        if (
            known is not None
            and known["status"] == "active"
            and {"number", "total", "due_date"} <= set(found)
            and "due_date.2" not in found
            and Decimal(found["total"]) > 0
            and not dataset.same_number(name)
            and not dataset.same_file(name)
        ):
            allowed |= {"waiting_approval", "posted"}
        assert status in allowed, name


def test_the_reference_tables_have_these_columns() -> None:
    columns = {
        "suppliers": "cnpj name status",
        "purchase_orders": "number supplier_cnpj status total",
        "order_lines": "order_number item description quantity unit_price",
        "receipts": "order_number item quantity received_on",
        "contract_terms": "supplier_cnpj contract_number amendment_number item "
        "max_price valid_from valid_until payment_term_days clause page",
    }

    for table, names in columns.items():
        rows = dataset.reference(table)
        assert rows, table
        assert {tuple(row) for row in rows} == {tuple(names.split())}, table
