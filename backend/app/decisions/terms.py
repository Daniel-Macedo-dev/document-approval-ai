"""What an approved contract or amendment makes the rule for later invoices."""

from decimal import ROUND_DOWN, Decimal
from typing import Any

from sqlmodel import Session

from app.checks.common import (
    as_amendment_number,
    as_date,
    as_decimal,
    line_numbers,
    printed,
    read,
)
from app.checks.k8 import _days  # the term is read here as K8 reads it
from app.flow.store import stored_reading
from app.models import ContractTerm, Document, WorkCase
from app.statuses import DocumentType

# The scale of contract_term.max_price
PLACES = Decimal("0.0001")


def add_terms(session: Session, case: WorkCase, document: Document) -> None:
    """Adds the rows of a contract or amendment that is being approved, and
    nothing for another type. The caller commits them with the approval.

    It may be approved only with K8 passed, so what a row needs is there. What an
    amendment does not state stays empty.
    """
    if document.type not in (DocumentType.contract, DocumentType.amendment):
        return
    reading = stored_reading(session, case, document)
    amendment: int | None = 0
    if document.type == DocumentType.amendment:
        amendment = read(reading, "amendment_number", as_amendment_number)[0]
    header: dict[str, Any] = {
        "case_id": case.id,
        "supplier_cnpj": case.supplier_cnpj,
        "contract_number": printed(reading, "number"),
        "amendment_number": amendment,
        "valid_from": read(reading, "valid_from", as_date)[0],
        "valid_until": read(reading, "valid_until", as_date)[0],
        "payment_term_days": read(reading, "payment_term_days", _days)[0],
    }
    numbers = line_numbers(reading)
    if not numbers:  # an amendment of the end date or the term alone
        session.add(ContractTerm(**header))
    pages = {field.name: field.page for field in reading.fields}
    for n in numbers:
        price_field = f"lines.{n}.unit_price"
        price = read(reading, price_field, as_decimal)[0]
        assert price is not None
        term = ContractTerm(
            **header,
            item=printed(reading, f"lines.{n}.item"),
            # A ceiling is never rounded up
            max_price=price.quantize(PLACES, ROUND_DOWN),
            clause=read(reading, f"lines.{n}.clause", str)[0],
            page=pages[price_field],
        )
        session.add(term)
