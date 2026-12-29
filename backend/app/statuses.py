"""The shared vocabulary: the codes of the glossary and who may do what."""

import uuid
from enum import StrEnum, auto
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, StrictInt
from sqlmodel import Session, col, update

if TYPE_CHECKING:
    from app.models import WorkCase


class CaseStatus(StrEnum):
    received = "received"
    reading = "reading"
    checking = "checking"
    waiting_review = "waiting_review"
    waiting_approval = "waiting_approval"
    approved = "approved"
    rejected = "rejected"
    sent_back = "sent_back"
    posting = "posting"
    posted = "posted"


class Role(StrEnum):
    sender = "sender"
    reviewer = "reviewer"
    approver = "approver"
    administrator = "administrator"


class DocumentType(StrEnum):
    invoice = "invoice"
    contract = "contract"
    amendment = "amendment"
    delivery_sheet = "delivery_sheet"


class CheckOutcome(StrEnum):
    pass_ = "pass"
    fail = "fail"
    cannot_check = "cannot_check"


class FieldState(StrEnum):
    found = "found"
    missing = "missing"
    unclear = "unclear"


class Action(StrEnum):
    approve = "approve"
    reject = "reject"
    send_back = "send_back"
    pass_to_approver = "pass_to_approver"


class Rule(StrEnum):
    K1 = "K1"
    K2 = "K2"
    K3 = "K3"
    K4 = "K4"
    K5 = "K5"
    K6 = "K6"
    K7 = "K7"
    K8 = "K8"


class RunStatus(StrEnum):
    running = auto()
    done = auto()
    model_error = auto()
    reading_error = auto()


class Reason(StrEnum):
    """Why a check is not a pass. The screen translates each code."""

    # K1
    not_registered = auto()
    inactive_supplier = auto()
    buyers_own_cnpj = auto()
    other_recipient = auto()
    # K2
    order_not_found = auto()
    order_closed = auto()
    order_cancelled = auto()
    other_supplier = auto()
    more_than_one_order = auto()
    # K3
    line_total_differs = auto()
    total_differs = auto()
    negative_value = auto()
    total_not_above_zero = auto()
    # K4
    quantity_above_allowed = auto()
    item_not_on_order = auto()
    quantity_not_above_zero = auto()
    # K5
    price_above_contract = auto()
    contract_not_valid_on_date = auto()
    # K6
    total_above_tolerance = auto()
    # K7
    same_file = auto()
    same_number = auto()
    # K8
    due_too_early = auto()
    end_before_start = auto()
    price_not_above_zero = auto()
    negative_term = auto()
    # cannot_check
    data_missing = auto()
    data_unclear = auto()
    erp_unavailable = auto()
    model_error = auto()
    order_not_valid = auto()  # K2 is not pass
    no_supplier = auto()
    no_delivery_record = auto()
    no_contract_price = auto()
    contracts_disagree = auto()
    more_than_one_due_date = auto()
    pages_not_read = auto()
    too_many_items = auto()
    no_approved_contract = auto()


class Finding(BaseModel):
    """One entry of a check result: what was compared, and where to look.

    Money and quantities are text with a point.
    """

    model_config = ConfigDict(extra="forbid")

    reason: Reason | None  # None on pass
    expected: dict[str, str | StrictInt]
    found: dict[str, str | StrictInt]
    difference: dict[str, str | StrictInt] = {}
    fields: list[str]  # names of extracted fields, marked on the page
    passage_id: uuid.UUID  # the policy passage of the rule
    contract_term_id: uuid.UUID | None = None  # the contract price used


CHECKS: dict[DocumentType, tuple[Rule, ...]] = {
    DocumentType.invoice: tuple(Rule),
    DocumentType.contract: (Rule.K1, Rule.K7, Rule.K8),
    DocumentType.amendment: (Rule.K1, Rule.K7, Rule.K8),
    DocumentType.delivery_sheet: (Rule.K1, Rule.K2, Rule.K4, Rule.K7, Rule.K8),
}

# Who acts where. No other role decides.
DECIDES: dict[Role, tuple[CaseStatus, frozenset[Action]]] = {
    Role.reviewer: (
        CaseStatus.waiting_review,
        frozenset({Action.reject, Action.send_back, Action.pass_to_approver}),
    ),
    Role.approver: (
        CaseStatus.waiting_approval,
        frozenset({Action.approve, Action.reject, Action.send_back}),
    ),
}

# Every move not listed here is refused. approved -> posting is for invoices only.
ALLOWED_MOVES: dict[CaseStatus, frozenset[CaseStatus]] = {
    CaseStatus.received: frozenset({CaseStatus.reading}),
    CaseStatus.reading: frozenset({CaseStatus.checking, CaseStatus.waiting_review}),
    CaseStatus.checking: frozenset(
        {CaseStatus.waiting_approval, CaseStatus.waiting_review}
    ),
    CaseStatus.waiting_review: frozenset(
        {CaseStatus.waiting_approval, CaseStatus.rejected, CaseStatus.sent_back}
    ),
    CaseStatus.waiting_approval: frozenset(
        {
            CaseStatus.approved,
            CaseStatus.rejected,
            CaseStatus.sent_back,
            CaseStatus.waiting_review,
        }
    ),
    CaseStatus.approved: frozenset({CaseStatus.posting}),
    CaseStatus.rejected: frozenset(),
    CaseStatus.sent_back: frozenset(),
    CaseStatus.posting: frozenset({CaseStatus.posted}),
    CaseStatus.posted: frozenset(),
}


class StatusChangeRefused(Exception):
    """The move is not allowed, or another session changed the case first."""


def change_status(session: Session, case: WorkCase, new: CaseStatus) -> None:
    """Writes the new status of a case. The caller commits."""
    from app.models import Document, WorkCase  # app.models imports this module

    seen = case.status
    refused = StatusChangeRefused(f"case {case.id}: {seen} -> {new}")
    if new not in ALLOWED_MOVES[seen]:
        raise refused
    if new == CaseStatus.posting:
        document = session.get_one(Document, case.document_id)
        if document.type != DocumentType.invoice:
            raise refused

    # Conditional on the status seen, so of two sessions only one wins
    result = session.exec(
        update(WorkCase)
        .where(col(WorkCase.id) == case.id, col(WorkCase.status) == seen)
        .values(status=new)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise refused
    session.refresh(case, ["status"])
