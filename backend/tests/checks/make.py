"""Small `Facts` for one rule at a time: the story of RULES.md, then changed."""

import uuid
from datetime import timedelta
from typing import Any

import pytest

from app.checks import (
    CheckOutput,
    ContractTerm,
    Facts,
    Order,
    OtherCase,
    Receipt,
    SupplierFacts,
)
from app.reading import Reading
from app.schemas.cases import ReadField
from app.statuses import CaseStatus, DocumentType, FieldState, Reason, RunStatus
from tests.checks.labelled import BUYER, LIMIT_VALUES, PASSAGES, START, passage_id

VALE = "00000014000100"
VALE_NAME = "Metalúrgica Fictícia do Vale Ltda."
OTHER = "22333444000100"  # another supplier
UNCLEAR = object()
MISSING = None
SUPPLIER = SupplierFacts(cnpj=VALE, name=VALE_NAME, active=True)
INACTIVE = SupplierFacts(cnpj=VALE, name=VALE_NAME, active=False)

# Amendment numbers that are read, with their value
READ_AMENDMENT_NUMBERS = [
    pytest.param("1", 1, id="smallest"),
    pytest.param("999999", 999999, id="largest"),
    pytest.param(" 1 ", 1, id="spaces"),
    pytest.param("001", 1, id="zeros"),
    pytest.param("  000999999  ", 999999, id="spaces and zeros"),
    pytest.param("0" * 5000 + "1", 1, id="thousands of zeros"),
]
# Not read, with what a looser reading would make of them
UNREAD_AMENDMENT_NUMBERS = [
    pytest.param("0", 0, id="zero"),
    pytest.param(" 000 ", 0, id="only zeros"),
    pytest.param("1000000", 1000000, id="too large"),
    pytest.param("9" * 5000, 1, id="thousands of digits"),
    pytest.param("", 0, id="empty"),
    pytest.param("   ", 0, id="only spaces"),
    pytest.param("\t1", 1, id="tab"),
    pytest.param("1\n", 1, id="newline"),
    pytest.param("\u00a01", 1, id="no-break space"),
    pytest.param("\u0661", 1, id="Arabic-Indic digit"),
    pytest.param("\uff11", 1, id="full-width digit"),
]

FIELDS = {
    "number": "000819",
    "supplier_name": VALE_NAME,
    "supplier_cnpj": VALE,
    "recipient_cnpj": BUYER,
    "order_number": "PO-4471",
    "total": "5900.00",
    "lines.1.item": "P-204",
    "lines.1.quantity": "50",
    "lines.1.unit_price": "118.00",
    "lines.1.line_total": "5900.00",
}


def field(name: str, value: object) -> ReadField:
    unclear = value is UNCLEAR
    return ReadField(
        name=name,
        value=None if unclear else str(value),
        original_text=None,
        state=FieldState.unclear if unclear else FieldState.found,
        page=1,
        boxes=None,
        cell=None,
    )


def reading_of(
    values: dict[str, object],
    status: RunStatus = RunStatus.done,
    pages: tuple[int, int] = (1, 1),
) -> Reading:
    """A reading with these fields only. `pages` is received and read."""
    return Reading(
        status=status,
        pages_received=pages[0],
        pages_read=pages[1],
        fields=[field(n, v) for n, v in values.items() if v is not MISSING],
        hidden_text=[],
        model="test",
        prompt_version="test",
        model_calls=[],
    )


def reading(
    changes: dict[str, object] | None = None, status: RunStatus = RunStatus.done
) -> Reading:
    """The story fields with the changes: MISSING takes a field away."""
    return reading_of({**FIELDS, **(changes or {})}, status)


def term(
    number: str = "CT-031",
    *,
    amendment: int = 0,
    item: str | None = "P-204",
    price: str | None = "118.00",
    start: str = "2026-01-01",
    end: str | None = "2026-12-31",
    days: int | None = 30,
    clause: str | None = "4.1",
    page: int | None = 2,
    supplier: str = VALE,
) -> ContractTerm:
    """A term of an approved contract, the one of the story by default."""
    return ContractTerm.model_validate(
        {
            "id": uuid.uuid4(),
            "case_id": uuid.uuid4(),
            "supplier_cnpj": supplier,
            "contract_number": number,
            "amendment_number": amendment,
            "item": item,
            "max_price": price,
            "valid_from": start,
            "valid_until": end,
            "payment_term_days": days,
            "clause": clause,
            "page": page,
        }
    )


def change(
    amendment: int,
    start: str,
    *,
    number: str = "CT-031",
    item: str | None = None,
    price: str | None = None,
    end: str | None = None,
    days: int | None = None,
) -> ContractTerm:
    """A term of an amendment, which states only what it changes."""
    return term(
        number,
        amendment=amendment,
        start=start,
        item=item,
        price=price,
        end=end,
        days=days,
        clause="1.1",
    )


def order(**changes: Any) -> Order:
    return Order.model_validate(
        {
            "number": "PO-4471",
            "supplier": VALE,
            "status": "open",
            "total": "5900.00",
            "lines": [{"item": "P-204", "quantity": "50", "unit_price": "118.00"}],
            **changes,
        }
    )


def receipt(quantity: str, item: str = "P-204") -> Receipt:
    return Receipt.model_validate({"item": item, "quantity": quantity})


def other(minutes: int = -60, **changes: Any) -> OtherCase:
    """A posted invoice of the story, received `minutes` from the current one."""
    return OtherCase.model_validate(
        {
            "id": uuid.uuid4(),
            "type": DocumentType.invoice,
            "status": CaseStatus.posted,
            "received_at": START + timedelta(minutes=minutes),
            "fingerprint": uuid.uuid4().hex,
            "supplier_cnpj": VALE,
            "number": "000700",
            "amendment_number": None,
            "order_numbers": ["PO-4471"],
            "total": "118.00",
            "lines": [{"item": "P-204", "quantity": "1"}],
            **changes,
        }
    )


def facts(
    changes: dict[str, object] | None = None,
    status: RunStatus = RunStatus.done,
    **parts: Any,
) -> Facts:
    values: dict[str, Any] = {
        "case_id": uuid.UUID(int=2**100),
        "type": DocumentType.invoice,
        "received_at": START,
        "fingerprint": "f" * 64,
        "buyer_cnpj": BUYER,
        "reading": reading(changes, status),
        "columns_confirmed": True,
        "erp_answered": True,
        "supplier": SUPPLIER,
        "order": order(),
        "receipts": [receipt("50")],
        "payables": [],
        "other_cases": [],
        "contract_terms": [],
        "limits": LIMIT_VALUES,
        "passages": PASSAGES,
    }
    return Facts.model_validate({**values, **parts})


def no_erp(changes: dict[str, object] | None = None, **parts: Any) -> Facts:
    """What is gathered when the ERP server does not answer."""
    nothing: dict[str, Any] = {
        "erp_answered": False,
        "supplier": None,
        "order": None,
        "receipts": [],
        "payables": [],
    }
    return facts(changes, **{**nothing, **parts})


def reasons(output: CheckOutput) -> list[Reason | None]:
    return [finding.reason for finding in output.findings]


def sections(output: CheckOutput) -> list[tuple[str, str]]:
    known = {passage_id(*key): key for key in PASSAGES}
    return [known[finding.passage_id] for finding in output.findings]
