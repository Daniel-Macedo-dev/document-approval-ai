"""A known layout gives the column letters of its supplier, and no header row."""

import asyncio
import hashlib
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from sqlmodel import Session

from app.flow.layout import confirmed_reading, shown_columns
from app.flow.store import run_checks
from app.models import Document
from app.reading.sheet import read_header
from app.statuses import CaseStatus, CheckOutcome, DocumentType, Rule
from tests.checks.labelled import BUYER
from tests.checks.make import VALE, reading_of
from tests.data import documents
from tests.flow.make import TITLES, add_layout, gathered, stored_case, workbook

SHEET = DocumentType.delivery_sheet
OTHER = "77888999000100"  # another supplier of the reference data
LAGOA = "13131313000100"  # the supplier of PO-4518, which orders 60 of US-01


def stored_file(folder: Path, content: bytes) -> str:
    """Named as an upload names it: the header of a name is read only once."""
    name = hashlib.sha256(content).hexdigest()
    (folder / name).write_bytes(content)
    return name


@pytest.mark.parametrize(
    ("confirmed", "read"),
    [("ent-06", "ent-12"), ("ent-06", "ent-13"), ("ent-02", "ent-04")],
)
def test_a_known_layout_reads_every_line_of_a_labelled_sheet(
    files: Path, confirmed: str, read: str
) -> None:
    columns = documents.truth(confirmed).columns
    assert columns
    header = read_header(documents.path(confirmed).read_bytes())
    known = {("supplier", header.header_fingerprint): columns.model_dump()}
    name = stored_file(files, documents.path(read).read_bytes())

    found = asyncio.run(confirmed_reading(known, name, "supplier"))

    assert found
    quantities = [f.value for f in found.fields if f.name.endswith(".quantity")]
    assert quantities == [line["quantity"] for line in documents.lines(read).values()]


@pytest.mark.parametrize(
    "above", [[["Romaneio:", "X-1"]], []], ids=["a row higher", "same row"]
)
@pytest.mark.usefixtures("erp", "files")
def test_a_known_layout_drops_no_line_of_a_file_with_its_header_elsewhere(
    session: Session, sender: uuid.UUID, above: list[list[str]]
) -> None:
    line = ["US-01", "Bucha usinada 20 mm"]
    add_layout(session, sender, LAGOA, workbook(*above, TITLES, [*line, 1]))
    content = workbook(TITLES, [*line, 40], [*line, 60])
    read = reading_of(
        {
            "supplier_cnpj": LAGOA,
            "recipient_cnpj": BUYER,
            "number": "ENT-1",
            "order_number": "PO-4518",
        }
    )
    case = stored_case(session, sender, read, SHEET, content=content)

    k4 = run_checks(gathered(session, case))[Rule.K4]

    assert k4.result == CheckOutcome.fail
    assert k4.findings[0].found["quantity"] == "100"
    document = session.get_one(Document, case.document_id)
    shown = shown_columns(session, document.fingerprint, LAGOA)
    assert shown and (shown.header_rows, shown.confirmed) == ([1], True)


def test_a_layout_does_not_count_where_code_proposes_no_header_row(
    files: Path,
) -> None:
    content = workbook(
        ["Código", "Ref.", "Qtde entregue", "Qtd recebida"], ["P-1", "X-1", 5, 5]
    )
    header = read_header(content)
    assert header.columns is None and header.header_fingerprint
    columns = {"item": "A", "description": None, "quantity": "C", "header_rows": [1]}
    known = {("supplier", header.header_fingerprint): columns}
    name = stored_file(files, content)

    assert asyncio.run(confirmed_reading(known, name, "supplier")) is None


@pytest.mark.usefixtures("erp", "files")
def test_each_sheet_is_counted_with_the_layout_of_its_own_supplier(
    session: Session, sender: uuid.UUID
) -> None:
    content = workbook(
        ["Código", "Descrição", "Qtde entregue", "Caixas"],
        ["P-204", "Flange usinada", 50, 20],
    )
    add_layout(session, sender, VALE, content, quantity="D")
    add_layout(session, sender, OTHER, content)  # the proposed column, C
    values: dict[str, object] = {"recipient_cnpj": BUYER, "order_number": "PO-4471"}
    for supplier in (VALE, OTHER):
        read = reading_of(values | {"supplier_cnpj": supplier})
        stored_case(
            session, sender, read, SHEET, CaseStatus.approved, supplier, content
        )
    later = stored_case(session, sender, reading_of(values | {"supplier_cnpj": VALE}))

    facts = gathered(session, later)

    counted = {
        other.supplier_cnpj: [line.quantity for line in other.lines]
        for other in facts.other_cases
    }
    assert counted == {VALE: [Decimal(20)], OTHER: [Decimal(50)]}
