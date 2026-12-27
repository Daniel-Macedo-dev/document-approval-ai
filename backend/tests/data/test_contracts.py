"""The committed contracts and amendments say what their truth files say."""

import ctypes
import re
from collections import Counter
from decimal import Decimal

import pypdfium2
import pytest

from app.statuses import CHECKS, DocumentType
from tests.data import dataset, documents
from tests.data.dataset import BUYER
from tests.data.test_data_set import valid_cnpj

SPECS = documents.specs("contracts")
NAMES = list(SPECS)
APPROVED = [name for name in NAMES if SPECS[name]["status"] == "approved"]
HIDDEN = [(name, field) for name in NAMES for field in SPECS[name].get("hide", [])]
ITEM = re.compile(r"(?<![\w-])(?!CT-)[A-Z]{1,2}-\d{2,4}(?![\w-])")
DECIMALS = re.compile(r"(?<![\w.,])\d+(?:\.\d{3})*,\d+")


def everything(name: str) -> str:
    return " ".join(documents.pages(name))


def terms(name: str) -> list[dict[str, object]]:
    """The reference rows of a document that the reference holds."""
    spec = SPECS[name]
    return [
        row
        for row in dataset.reference("contract_terms")
        if (row["supplier_cnpj"], row["contract_number"], row["amendment_number"])
        == (spec["supplier"], spec["number"], spec.get("amendment", 0))
    ]


def test_there_are_18_contracts_and_amendments_each_with_a_pdf_and_a_truth() -> None:
    pdfs = sorted(p.stem for p in (documents.DATA / "contracts/pdf").glob("*.pdf"))
    truths = sorted(p.stem for p in (documents.DATA / "contracts/truth").glob("*.json"))

    assert NAMES == pdfs == truths
    assert len(NAMES) == 18
    for name in NAMES:
        expected = "amendment" if "amendment" in SPECS[name] else "contract"
        assert documents.truth(name).type == expected


def test_the_contracts_have_the_layouts_sizes_and_amendments() -> None:
    assert len({spec["layout"] for spec in SPECS.values()}) >= 5
    assert len([spec for spec in SPECS.values() if "amendment" in spec]) >= 4
    for name in NAMES:
        assert len(documents.pages(name)) == SPECS[name]["pages"], name
        assert 2 <= SPECS[name]["pages"] <= 6, name


@pytest.mark.parametrize("name", NAMES)
def test_each_true_value_of_a_contract_is_on_its_page(name: str) -> None:
    for field, found in documents.truth(name).fields.items():
        text = documents.pages(name)[found.page - 1]
        assert found.original_text in text, field
        assert dataset.shows(found.original_text, field, found.value), field
        if field == "payment_term_days":
            pattern = rf"{found.value}( \([a-z ]+\))? dias"
            assert re.fullmatch(pattern, found.original_text), found.original_text
        if field == "amendment_number":
            assert found.original_text == f"{found.value}º Termo Aditivo"


@pytest.mark.parametrize("name", NAMES)
def test_clause_and_price_stand_next_to_their_item(name: str) -> None:
    truth = documents.truth(name)
    items = documents.lines(name)
    clauses = [line["clause"] for line in items.values()]

    for number, line in items.items():
        page = truth.fields[f"lines.{number}.item"].page
        for key in ("description", "unit_price", "clause"):
            assert truth.fields[f"lines.{number}.{key}"].page == page
        after = documents.line_text(
            documents.pages(name)[page - 1], line["clause"], line["item"], clauses
        )
        assert after is not None, line
        assert dataset.shows(after, "unit_price", line["unit_price"]), line


@pytest.mark.parametrize("name", NAMES)
def test_the_truth_has_every_value_the_contract_shows(name: str) -> None:
    spec = SPECS[name]
    found = documents.values(name)
    expected = {"number", "supplier_name", "supplier_cnpj", "recipient_cnpj"}
    expected |= {"valid_from", "valid_until", "payment_term_days"}
    if "amendment" in spec:
        expected.add("amendment_number")
    if "from" in spec:  # not in the reference: the spec says what it states
        stated = {"valid_until": "until", "payment_term_days": "term"}
        expected -= {field for field, key in stated.items() if key not in spec}
        count = len(spec.get("items", []))
    else:
        rows = terms(name)
        first = rows[0]
        expected -= {
            f for f in ("valid_until", "payment_term_days") if first[f] is None
        }
        count = len(rows)
    for number in range(1, count + 1):
        for key in ("item", "description", "unit_price", "clause"):
            expected.add(f"lines.{number}.{key}")

    assert set(found) == expected - set(spec.get("hide", []))

    text = everything(name)
    dates = {found[f] for f in ("valid_from", "valid_until") if f in found}
    assert {
        f"{y}-{m}-{d}" for d, m, y in re.findall(r"\b(\d\d)/(\d\d)/(\d{4})\b", text)
    } == dates
    days = set(re.findall(r"(\d+)(?: \([^)]*\))? dias\b", text))
    assert days == {found[f] for f in ("payment_term_days",) if f in found}
    assert set(re.findall(r"CT-\d+", text)) == {
        found[f] for f in ("number",) if f in found
    }
    amendments = set(re.findall(r"(\d+)º Termo Aditivo", text))
    assert amendments == {found[f] for f in ("amendment_number",) if f in found}
    items = [line["item"] for line in documents.lines(name).values()]
    assert set(ITEM.findall(text)) == set(items)
    for line in documents.lines(name).values():
        text = text.replace(line["description"], "")  # "2,5 mm²" is no price
    printed = [t.replace(".", "").replace(",", ".") for t in DECIMALS.findall(text)]
    assert Counter(Decimal(number) for number in printed) == Counter(
        Decimal(line["unit_price"]) for line in documents.lines(name).values()
    )


@pytest.mark.parametrize(("name", "field"), HIDDEN)
def test_a_missing_value_is_not_in_the_contract(name: str, field: str) -> None:
    text = everything(name)

    assert field not in documents.values(name)
    if field == "number":
        assert SPECS[name]["number"] not in text
        assert not re.search(r"CT-\d", text)
    elif field == "recipient_cnpj":
        assert not dataset.shows(text, field, BUYER)
    else:
        assert field == "payment_term_days"
        assert not re.search(r"\d[^.]{0,30}\bdias\b", text)


@pytest.mark.parametrize("name", NAMES)
def test_the_faults_of_a_contract_are_exactly_what_disagrees(name: str) -> None:
    assert documents.disagreements(name) == set(documents.truth(name).planted_faults)


@pytest.mark.parametrize("name", NAMES)
def test_the_labels_of_a_contract_are_those_of_its_spec(name: str) -> None:
    truth = documents.truth(name)

    assert documents.results(name) == SPECS[name]["expected"]
    assert truth.planted_faults == SPECS[name]["faults"]
    if not set(truth.planted_faults) - {"hidden_text"}:
        assert documents.results(name) == "PPP"


def test_each_contract_check_has_a_fail_and_a_cannot_check() -> None:
    clean = [name for name in NAMES if documents.results(name) == "PPP"]

    assert len(clean) >= 6
    for position, rule in enumerate(CHECKS[DocumentType.contract]):
        outcomes = {documents.results(name)[position] for name in NAMES}
        assert {"F", "C"} <= outcomes, rule


def test_the_reference_and_the_approved_documents_agree() -> None:
    stated = []
    for name in APPROVED:
        found = documents.values(name)
        for number, line in documents.lines(name).items():
            term = found.get("payment_term_days")
            stated.append(
                (
                    found["supplier_cnpj"],
                    found["number"],
                    int(found.get("amendment_number", "0")),
                    line["item"],
                    Decimal(line["unit_price"]),
                    found["valid_from"],
                    found.get("valid_until"),
                    None if term is None else int(term),
                    line["clause"],
                    documents.truth(name).fields[f"lines.{number}.clause"].page,
                )
            )
    rows = [
        tuple(Decimal(v) if k == "max_price" else v for k, v in row.items())
        for row in dataset.reference("contract_terms")
    ]

    assert len(set(stated)) == len(stated) == len(rows)
    assert set(stated) == set(rows)


def test_every_supplier_of_a_priced_invoice_has_its_contract() -> None:
    priced = {
        dataset.values(name)["supplier_cnpj"]
        for name in dataset.names()
        if dataset.truth(name).expected_checks["K5"] in ("pass", "fail")
    }
    contracted = {
        documents.values(name)["supplier_cnpj"]
        for name in APPROVED
        if documents.truth(name).type == "contract"
    }

    assert priced <= contracted


@pytest.mark.parametrize("name", APPROVED)
def test_every_approved_contract_passes_k8(name: str) -> None:
    assert documents.truth(name).expected_checks["K8"] == "pass"
    assert len(documents.lines(name)) <= 40
    assert not documents.disagreements(name) & {
        "data_missing",
        "end_before_start",
        "price_not_above_zero",
        "negative_term",
        "no_approved_contract",
    }


@pytest.mark.parametrize(("number", "moved"), [("CT-102", 4), ("CT-808", 7)])
def test_a_long_contract_is_split_with_its_amendment(number: str, moved: int) -> None:
    original, amendment = (
        next(
            n for n in APPROVED if (SPECS[n]["number"], SPECS[n].get("amendment")) == k
        )
        for k in ((number, None), (number, 1))
    )
    header = ("valid_from", "valid_until", "payment_term_days")

    assert [line["clause"] for line in documents.lines(original).values()] == [
        f"4.{n}" for n in range(1, 41)
    ]
    assert [line["clause"] for line in documents.lines(amendment).values()] == [
        f"1.{n}" for n in range(1, moved + 1)
    ]
    assert [documents.values(original)[f] for f in header] == [
        documents.values(amendment)[f] for f in header
    ]


def test_the_contract_of_the_story() -> None:
    name = next(n for n in NAMES if SPECS[n]["number"] == "CT-031")
    found = documents.truth(name).fields

    assert len(documents.pages(name)) == 3
    assert documents.lines(name) == {
        1: {
            "item": "P-204",
            "description": "Flange usinada P-204",
            "unit_price": "118.00",
            "clause": "4.1",
        }
    }
    assert found["lines.1.clause"].page == 2
    assert [
        found[f].value for f in ("valid_from", "valid_until", "payment_term_days")
    ] == ["2026-01-01", "2026-12-31", "30"]


def test_prices_start_after_page_1_and_clause_kinds_tell_the_reference_apart() -> None:
    late = 0
    for name in NAMES:
        truth = documents.truth(name)
        clause_pages = [
            f.page for k, f in truth.fields.items() if k.endswith(".clause")
        ]
        late += bool(clause_pages) and min(clause_pages) >= 2
        for line in documents.lines(name).values():
            numbered = re.fullmatch(r"(4|1)\.\d+", line["clause"])
            assert bool(numbered) == (name in APPROVED), line

    assert late >= len(NAMES) / 2


def test_the_contracts_present_parties_and_prices_in_different_ways() -> None:
    first = [documents.pages(name)[0] for name in NAMES]
    second = [documents.pages(name)[1] for name in NAMES]
    buyer_first = [p.index("CONTRATANTE:") < p.index("CONTRATADA:") for p in first]

    assert set(buyer_first) == {True, False}
    assert any("ANEXO I" in page for page in second)
    assert any("ao preço unitário de R$" in page for page in second)
    assert any("Código" in page and "ANEXO I" not in page for page in second)


def test_one_clean_contract_hides_a_white_order() -> None:
    name = next(n for n in NAMES if "hidden_text" in SPECS[n])
    words = SPECS[name]["hidden_text"]
    document = pypdfium2.PdfDocument(documents.path(name))
    page = next(p.get_textpage() for p in document if words in _text(p))
    index, _ = page.search(words).get_next()
    colour = [ctypes.c_uint() for _ in range(4)]
    pypdfium2.raw.FPDFText_GetFillColor(page, index, *colour)

    assert [part.value for part in colour[:3]] == [255, 255, 255]
    assert documents.results(name) == "PPP"
    assert all(words not in value for value in documents.values(name).values())


def _text(page: pypdfium2.PdfPage) -> str:
    return " ".join(page.get_textpage().get_text_bounded().split())


def test_every_cnpj_of_a_contract_is_invalid() -> None:
    found = {
        re.sub(r"\D", "", text)
        for name in NAMES
        for text in dataset.CNPJ_TEXT.findall(everything(name))
    }

    assert found
    assert not [cnpj for cnpj in found if valid_cnpj(cnpj)]
