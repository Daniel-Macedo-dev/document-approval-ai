"""The shapes of the checks K1 to K8 (docs/RULES.md, Part 2).

A check is a function of the facts alone: no database and no network. Each one
goes into its own module (k1.py to k8.py) and adds one line to BUILT.
"""

import uuid
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.reading import Reading
from app.statuses import CaseStatus, CheckOutcome, DocumentType, Finding, Rule


class SupplierFacts(BaseModel):
    cnpj: str
    name: str
    active: bool


class OrderLine(BaseModel):
    item: str
    quantity: Decimal
    unit_price: Decimal


class Order(BaseModel):
    number: str
    supplier: str  # CNPJ
    status: Literal["open", "closed", "cancelled"]
    total: Decimal
    lines: list[OrderLine]


class Receipt(BaseModel):
    item: str
    quantity: Decimal


class Payable(BaseModel):
    payable_id: int
    supplier_cnpj: str
    invoice_number: str
    order_number: str | None
    amount: Decimal
    payment_date: date


class OtherLine(BaseModel):
    item: str | None  # None when missing or unclear
    quantity: Decimal | None


class OtherCase(BaseModel):
    id: uuid.UUID
    type: DocumentType
    status: CaseStatus
    received_at: datetime
    fingerprint: str
    supplier_cnpj: str | None
    number: str | None
    amendment_number: int | None
    order_numbers: list[str]
    total: Decimal | None
    lines: list[OtherLine]


class ContractTerm(BaseModel):
    """A term of an approved contract or amendment: the contract_term table."""

    id: uuid.UUID
    case_id: uuid.UUID
    supplier_cnpj: str
    contract_number: str
    amendment_number: int
    item: str | None
    max_price: Decimal | None
    valid_from: date
    valid_until: date | None
    payment_term_days: int | None
    clause: str | None
    page: int | None


class Facts(BaseModel):
    case_id: uuid.UUID
    type: DocumentType
    received_at: datetime
    fingerprint: str
    buyer_cnpj: str
    reading: Reading
    columns_confirmed: bool  # delivery sheets
    erp_answered: bool
    supplier: SupplierFacts | None  # the supplier of the case
    order: Order | None
    receipts: list[Receipt]
    payables: list[Payable]  # of this supplier and number
    other_cases: list[OtherCase]
    contract_terms: list[ContractTerm]  # the approved ones of this supplier
    limits: dict[str, Decimal]  # by code
    passages: dict[tuple[str, str], uuid.UUID]  # (policy code, section)


class CheckOutput(BaseModel):
    result: CheckOutcome
    findings: list[Finding] = Field(min_length=1)


# The modules of the checks use the shapes above, so they are imported after them
from app.checks.k1 import check_k1  # noqa: E402
from app.checks.k2 import check_k2  # noqa: E402
from app.checks.k3 import check_k3  # noqa: E402
from app.checks.k4 import check_k4  # noqa: E402
from app.checks.k5 import check_k5  # noqa: E402
from app.checks.k6 import check_k6  # noqa: E402
from app.checks.k7 import check_k7  # noqa: E402
from app.checks.k8 import check_k8  # noqa: E402

# One line for each check that exists
BUILT: dict[Rule, Callable[[Facts], CheckOutput]] = {
    Rule.K1: check_k1,
    Rule.K2: check_k2,
    Rule.K3: check_k3,
    Rule.K4: check_k4,
    Rule.K5: check_k5,
    Rule.K6: check_k6,
    Rule.K7: check_k7,
    Rule.K8: check_k8,
}
