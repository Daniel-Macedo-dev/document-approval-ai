"""Who sees a case and who may decide it (RULES.md, Part 2, "Decision").

Only stored results and the database: nothing here asks the ERP.
"""

import uuid
from decimal import Decimal

from sqlmodel import Session, col, select

from app.checks.common import (
    CENT,
    as_amendment_number,
    as_date,
    as_decimal,
    as_number,
    read,
)
from app.flow.store import stored_reading
from app.models import CheckResult, Document, PolicyLimit, User, WorkCase
from app.reading import Reading
from app.schemas.errors import RefusalCode
from app.statuses import (
    DECIDES,
    Action,
    CaseStatus,
    CheckOutcome,
    DocumentType,
    Reason,
    Role,
    Rule,
)

PAID = (CaseStatus.approved, CaseStatus.posting, CaseStatus.posted)
# The decisions that accept nothing, so that no rule of an approval limits them
TURNS_DOWN = (Action.reject, Action.send_back)


def only_sent_by(user: User) -> uuid.UUID | None:
    """The sender whose documents are all that this person sees; None: all are."""
    return user.id if user.role == Role.sender else None


def visible(user: User, document: Document) -> bool:
    return only_sent_by(user) in (None, document.uploaded_by)


def total_as_read(reading: Reading) -> Decimal | None:
    """The total as read, when it is money: the case holds a rounded copy."""
    total = read(reading, "total", as_decimal)[0]
    return total if total is None or total == total.quantize(CENT) else None


def _above(session: Session, total: Decimal | None, level: int | None) -> bool:
    """Above the limit of this level, or above that of level 2, the ceiling for
    everyone (POL-08 2.3). Without either limit, everything is.
    """
    own = session.get(PolicyLimit, f"APPROVAL_LIMIT_LEVEL_{level}")
    ceiling = session.get(PolicyLimit, "APPROVAL_LIMIT_LEVEL_2")
    if own is None or ceiling is None:
        return True
    return total is not None and total > min(own.value, ceiling.value)


def hold_for_approval(session: Session, user: User) -> None:
    """Keeps the account and the approval limits as they are until the commit.

    A change of either waits at most as long as the ERP takes to answer: each call
    has its own timeout (app/flow/erp.py). Approvals already take turns on advisory
    lock 1, so these shared locks make no cycle.
    """
    session.get(User, user.id, with_for_update={"read": True}, populate_existing=True)
    session.exec(
        select(PolicyLimit)
        .where(col(PolicyLimit.code).in_([f"APPROVAL_LIMIT_LEVEL_{n}" for n in (1, 2)]))
        .order_by(col(PolicyLimit.code))  # the order of a change of a limit
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    ).all()


def _safe_payable(
    session: Session,
    case: WorkCase,
    reading: Reading,
    findings: dict[Rule, CheckResult],
) -> bool:
    """RULES.md, "An invoice that cannot be approved", but for the supplier."""
    number = read(reading, "number", as_number)[0]
    total = total_as_read(reading)
    due = read(reading, "due_date", as_date)[0]
    second, no_second = read(reading, "due_date.2", as_date)
    if not number or total is None or total <= 0 or not due:
        return False
    if second or no_second == Reason.data_unclear:  # as K8: even an equal one
        return False
    k7 = findings.get(Rule.K7)
    if k7 and any("payable_id" in finding["found"] for finding in k7.findings):
        return False
    paid = session.exec(
        select(Document.number)
        .join(WorkCase, col(WorkCase.document_id) == col(Document.id))
        .where(
            WorkCase.id != case.id,
            WorkCase.supplier_cnpj == case.supplier_cnpj,
            col(WorkCase.status).in_(PAID),
            Document.type == DocumentType.invoice,
        )
    )
    return number not in {as_number(other or "") for other in paid}


def _only_contract(
    session: Session, case: WorkCase, document: Document, reading: Reading
) -> bool:
    """No approved case of this type has the same numbers for this supplier."""
    approved = session.exec(
        select(WorkCase, Document)
        .join(Document, col(Document.id) == col(WorkCase.document_id))
        .where(
            WorkCase.id != case.id,
            WorkCase.supplier_cnpj == case.supplier_cnpj,
            WorkCase.status == CaseStatus.approved,
            Document.type == document.type,
        )
    )
    number = as_number(document.number or "")
    amendment = read(reading, "amendment_number", as_amendment_number)[0]
    for other, its_document in approved:
        if as_number(its_document.number or "") != number:
            continue
        if document.type == DocumentType.contract:
            return False
        theirs = stored_reading(session, other, its_document)
        if read(theirs, "amendment_number", as_amendment_number)[0] == amendment:
            return False
    return True


def _approvable(session: Session, case: WorkCase, document: Document) -> bool:
    """Whether anybody could approve the case, whatever their limit."""
    if document.type == DocumentType.delivery_sheet:
        return True
    if not case.supplier_cnpj:
        return False
    query = select(CheckResult).where(CheckResult.run_id == case.current_run_id)
    checks = {row.rule: row for row in session.exec(query)}
    k1 = checks.get(Rule.K1)
    if k1 and any(f["reason"] == Reason.inactive_supplier for f in k1.findings):
        return False
    reading = stored_reading(session, case, document)
    if document.type == DocumentType.invoice:
        return _safe_payable(session, case, reading, checks)
    k8 = checks.get(Rule.K8)
    if not k8 or k8.result != CheckOutcome.pass_:
        return False
    return _only_contract(session, case, document, reading)


def refusal(
    session: Session, user: User, case: WorkCase, document: Document, action: Action
) -> RefusalCode | None:
    """Why this person may not take this decision on this case now, or None."""
    status, actions = DECIDES.get(user.role, (None, frozenset[Action]()))
    if action not in actions:
        return RefusalCode.not_allowed
    if case.status != status:
        return RefusalCode.wrong_status
    if action in TURNS_DOWN:
        return None  # what follows limits only what may be accepted
    if action == Action.approve and document.uploaded_by == user.id:
        return RefusalCode.own_document
    if document.type == DocumentType.invoice:
        total = total_as_read(stored_reading(session, case, document))
        # A case is passed on for an approver of any level: the highest, 2, counts
        level = user.approval_level if action == Action.approve else 2
        if _above(session, total, level):
            return RefusalCode.above_limit
    if not _approvable(session, case, document):
        return RefusalCode.not_allowed
    return None


def allowed_actions(
    session: Session, user: User, case: WorkCase, document: Document
) -> list[Action]:
    """What the server would accept from this person now."""
    return [a for a in Action if not refusal(session, user, case, document, a)]
