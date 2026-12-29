"""Small `Facts` for one rule at a time: the story of RULES.md, then changed."""

import uuid
from datetime import timedelta
from typing import Any

from app.checks import (
    CheckOutput,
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
UNCLEAR = object()
MISSING = None
SUPPLIER = SupplierFacts(cnpj=VALE, name=VALE_NAME, active=True)
INACTIVE = SupplierFacts(cnpj=VALE, name=VALE_NAME, active=False)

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


def reading(
    changes: dict[str, object] | None = None, status: RunStatus = RunStatus.done
) -> Reading:
    """The story fields with the changes: MISSING takes a field away."""
    values: dict[str, object] = {**FIELDS, **(changes or {})}
    return Reading(
        status=status,
        pages_received=1,
        pages_read=1,
        fields=[field(n, v) for n, v in values.items() if v is not MISSING],
        hidden_text=[],
        model="test",
        prompt_version="test",
        model_calls=[],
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
