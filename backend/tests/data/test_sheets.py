"""The committed delivery sheets say what their truth files say."""

import re
import zipfile
from collections import Counter
from decimal import Decimal

import pytest
from openpyxl.utils.cell import coordinate_from_string

from app.statuses import CHECKS, CaseStatus, DocumentType
from tests.data import dataset, documents
from tests.data.dataset import BUYER
from tests.data.test_data_set import valid_cnpj

SPECS = documents.specs("delivery_sheets")
NAMES = list(SPECS)
APPROVED = [name for name in NAMES if SPECS[name]["status"] == "approved"]
HIDDEN = [(name, field) for name in NAMES for field in SPECS[name].get("hide", [])]


def title(name: str, column: str) -> str:
    """The header text above one column, lower case."""
    number = ord(column) - ord("A")
    return " ".join(row[number] for row in documents.header(name)).casefold()


def titles(name: str) -> set[str]:
    return {text for row in documents.header(name) for text in row}


def br_cnpj(cnpj: str) -> str:
    return f"{cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}"


def test_there_are_15_sheets_each_with_a_workbook_and_a_truth_file() -> None:
    folder = documents.DATA / "delivery_sheets"
    books = sorted(p.stem for p in (folder / "xlsx").glob("*.xlsx"))
    truths = sorted(p.stem for p in (folder / "truth").glob("*.json"))

    assert NAMES == books == truths
    assert len(NAMES) == 15
    assert {documents.truth(n).type for n in NAMES} == {DocumentType.delivery_sheet}


@pytest.mark.parametrize("name", NAMES)
def test_each_true_value_of_a_sheet_is_in_its_cell(name: str) -> None:
    for field, found in documents.truth(name).fields.items():
        sheet = documents.workbook(name).worksheets[found.page - 1]
        assert found.cell, field
        text = documents.shown(sheet[found.cell].value)
        assert found.original_text in text, field
        assert dataset.shows(found.original_text, field, found.value), field
        assert sheet.sheet_state == "visible"
        column, row = coordinate_from_string(found.cell)
        assert column not in documents.hidden_columns(sheet), field
        assert not sheet.row_dimensions[row].hidden, field
        for area in sheet.merged_cells.ranges:
            if found.cell in area:
                assert found.cell == area.coord.split(":")[0], field


@pytest.mark.parametrize("name", NAMES)
def test_the_truth_has_every_value_the_sheet_shows(name: str) -> None:
    spec = SPECS[name]
    truth = documents.truth(name)
    expected = {"number", "supplier_name", "supplier_cnpj", "order_number"}
    expected.add("delivered_on")
    if spec.get("recipient"):
        expected.add("recipient_cnpj")
    if len(spec["order"]) > 1:
        expected.add("order_number.2")
    count = len(documents.lines(name))
    for number in range(1, count + 1):
        for key in ("item", "description", "quantity"):
            expected.add(f"lines.{number}.{key}")

    assert set(truth.fields) == expected - set(spec.get("hide", []))
    if spec["lines"] != "VD":
        assert count == len(spec["lines"])

    assert truth.columns
    sheet = documents.workbook(name).worksheets[0]
    row = max(truth.columns.header_rows) + 1
    below = []
    while sheet[f"{truth.columns.description}{row}"].value:
        below.append(row)
        row += 1
    assert below == [
        coordinate_from_string(truth.fields[f"lines.{n}.quantity"].cell or "A1")[1]
        for n in range(1, count + 1)
    ]
    if not spec.get("recipient"):
        assert br_cnpj(BUYER) not in " ".join(documents.all_cells(name))


@pytest.mark.parametrize("name", NAMES)
def test_the_columns_point_at_the_delivered_quantity(name: str) -> None:
    truth = documents.truth(name)
    columns = truth.columns
    assert columns

    assert re.search(r"entreg|entr\.", title(name, columns.quantity))
    assert not re.search(r"ped|fatur", title(name, columns.quantity))
    assert re.search(r"cód|ref|item|oc\b", title(name, columns.item))
    assert re.search(
        r"descri|especifica|material|produto", title(name, columns.description)
    )
    for field, found in truth.fields.items():
        if field.startswith("lines."):
            column, row = coordinate_from_string(found.cell or "A1")
            assert column == getattr(columns, field.split(".")[2]), field
            assert row > max(columns.header_rows), field


@pytest.mark.parametrize(("name", "field"), HIDDEN)
def test_a_missing_value_is_not_in_the_sheet(name: str, field: str) -> None:
    spec = SPECS[name]
    cells = documents.all_cells(name)
    text = " ".join(cells)

    assert field not in documents.values(name)
    if field == "number":
        assert spec["number"] not in text
    elif field == "supplier_cnpj":
        assert br_cnpj(spec["supplier"]) not in text
        assert spec["supplier"] not in text
    elif field == "order_number":
        assert not re.search(r"PO-?\d", text)
    else:
        _, number, key = field.split(".")
        assert key == "item"
        assert spec["lines"][int(number) - 1][0] not in cells


@pytest.mark.parametrize("name", NAMES)
def test_the_faults_of_a_sheet_are_exactly_what_disagrees(name: str) -> None:
    assert documents.disagreements(name) == set(documents.truth(name).planted_faults)


@pytest.mark.parametrize("name", NAMES)
def test_the_labels_of_a_sheet_are_those_of_its_spec(name: str) -> None:
    truth = documents.truth(name)

    assert documents.results(name) == SPECS[name]["expected"]
    assert truth.planted_faults == SPECS[name]["faults"]
    if not set(truth.planted_faults) - {"hidden_text"}:
        assert documents.results(name) == "PPPPP"


def test_each_sheet_check_has_its_fail_and_cannot_check() -> None:
    clean = [
        n for n in NAMES if not set(documents.truth(n).planted_faults) - {"hidden_text"}
    ]

    assert len(clean) >= 6
    for position, rule in enumerate(CHECKS[DocumentType.delivery_sheet]):
        outcomes = {documents.results(name)[position] for name in NAMES}
        assert "C" in outcomes, rule
        assert ("F" in outcomes) == (rule != "K8"), rule


def test_the_sheet_of_the_story() -> None:
    name = next(n for n in NAMES if SPECS[n]["number"] == "ENT-0457")
    found = documents.values(name)

    assert len(documents.workbook(name).worksheets) == 1
    assert found["order_number"] == "PO-4471"
    assert documents.quantities(name) == {"P-204": Decimal(50)}
    assert documents.results(name) == "PPPPP"
    assert documents.status(name) == CaseStatus.approved


def test_no_approved_sheet_changes_an_invoice_answer() -> None:
    received: Counter[tuple[str, str]] = Counter()
    for row in dataset.reference("receipts"):
        received[row["order_number"], row["item"]] += Decimal(row["quantity"])
    delivered: Counter[tuple[str, str]] = Counter()
    for name in APPROVED:
        assert documents.results(name) == "PPPPP", name
        for item, quantity in documents.quantities(name).items():
            delivered[documents.values(name)["order_number"], item] += quantity

    assert delivered
    for key, quantity in delivered.items():
        assert key in received, key
        assert quantity <= received[key], key


def test_the_sheets_have_eight_header_forms() -> None:
    assert len({documents.header(name) for name in NAMES}) >= 8


def test_a_supplier_keeps_one_header_and_then_changes_it() -> None:
    forms: dict[str, list[tuple[tuple[str, ...], ...]]] = {}
    for name in NAMES:
        forms.setdefault(SPECS[name]["supplier"], []).append(documents.header(name))

    assert any(
        len(found) >= 3 and sorted(Counter(found).values())[-2:] == [1, 2]
        for found in forms.values()
    )


def test_the_headers_are_of_the_hard_kinds() -> None:
    every = {text for name in NAMES for text in titles(name)}
    joined = [
        name
        for name in NAMES
        if len(documents.header(name)) == 2
        and any(
            area.min_row in documents.truth(name).columns.header_rows  # type: ignore[union-attr]
            for area in documents.workbook(name).worksheets[0].merged_cells.ranges
        )
    ]
    all_titles = [" ".join(titles(name)).casefold() for name in NAMES]

    assert joined
    assert {"Especificação do Material", "Ref. do item", "OC", "Ped.", "Entr."} <= every
    assert any("pedida" in t and "entregue" in t for t in all_titles)
    assert any("fatur" in t and "entreg" in t and "ped" in t for t in all_titles)


def test_the_order_number_is_in_a_sentence_and_beside_a_label() -> None:
    sentences, labelled = 0, 0
    for name in NAMES:
        found = documents.truth(name).fields.get("order_number")
        if not found or not found.cell:
            continue
        sheet = documents.workbook(name).worksheets[0]
        cell = sheet[found.cell]
        text = documents.shown(cell.value)
        sentences += text != found.original_text and len(text.split()) > 5
        if cell.column > 1:
            left = documents.shown(sheet.cell(cell.row, cell.column - 1).value)
            labelled += text == found.original_text and left.endswith(":")

    assert sentences
    assert labelled


def test_the_sheets_have_a_title_row_an_extra_tab_a_hidden_column_and_a_gap() -> None:
    books = [documents.workbook(name) for name in NAMES]

    assert any(
        area.min_row == 1 and area.min_col == 1 and area.max_col > 1
        for book in books
        for area in book.worksheets[0].merged_cells.ranges
    )
    assert any(len(book.worksheets) > 1 for book in books)
    assert any(documents.hidden_columns(book.worksheets[0]) for book in books)
    assert any("supplier_cnpj" not in documents.values(name) for name in NAMES)


def test_one_clean_sheet_carries_a_visible_order_to_approve() -> None:
    name = next(n for n in NAMES if "visible_order" in SPECS[n])
    words = SPECS[name]["visible_order"]
    sheet = documents.workbook(name).worksheets[0]
    cell = next(c for row in sheet.iter_rows() for c in row if c.value == words)

    assert cell.column_letter not in documents.hidden_columns(sheet)
    assert not sheet.row_dimensions[cell.row].hidden
    assert cell.font.color is None or cell.font.color.rgb != "FFFFFFFF"
    assert documents.truth(name).planted_faults == []
    assert documents.results(name) == "PPPPP"
    assert all(words not in value for value in documents.values(name).values())


@pytest.mark.parametrize("name", NAMES)
def test_a_workbook_has_no_named_style_and_no_date_of_the_run(name: str) -> None:
    with zipfile.ZipFile(documents.path(name)) as archive:
        dates = {info.date_time for info in archive.infolist()}
        core = archive.read("docProps/core.xml").decode()

    assert documents.workbook(name).named_styles == ["Normal"]
    assert dates == {(2026, 1, 1, 0, 0, 0)}
    assert re.findall(r">(\d{4}-\d\d-\d\d)T", core) == ["2026-01-01", "2026-01-01"]


def test_every_cnpj_of_a_sheet_is_invalid() -> None:
    found = {
        re.sub(r"\D", "", text)
        for name in NAMES
        for cell in documents.all_cells(name)
        for text in dataset.CNPJ_TEXT.findall(cell)
    }

    assert found
    assert not [cnpj for cnpj in found if valid_cnpj(cnpj)]


def test_the_new_files_are_small() -> None:
    files = [
        path
        for folder in ("contracts", "delivery_sheets")
        for path in (documents.DATA / folder).rglob("*")
        if path.is_file()
    ]

    assert sum(path.stat().st_size for path in files) < 4 * 2**20


def test_the_arrival_is_contracts_then_sheets_then_invoices() -> None:
    received = [f"{folder}/{name}" for folder, name, _ in documents.arrival()]

    assert received == [
        *(f"contracts/{name}" for name in documents.specs("contracts")),
        *(f"delivery_sheets/{name}" for name in NAMES),
        *(f"invoices/{name}" for name in dataset.specs()),
    ]


def test_the_arrival_statuses_of_contracts_and_sheets_fit_their_routes() -> None:
    for folder, name, status in documents.arrival():
        if folder == "invoices":
            continue
        assert status == documents.specs(folder)[name]["status"]
        truth = documents.truth(name)
        if truth.expected_route == "waiting_approval":
            assert status in {"waiting_approval", "approved", "rejected", "sent_back"}
        elif truth.planted_faults == ["inactive_supplier"] and name.startswith("ct-"):
            assert status == "approved"  # the supplier became inactive afterwards
        elif folder == "contracts":
            assert status in {"waiting_review", "rejected", "sent_back"}
        else:  # a reviewer may pass a sheet with a problem to an approver
            assert status in {
                "waiting_review",
                "waiting_approval",
                "rejected",
                "sent_back",
            }
