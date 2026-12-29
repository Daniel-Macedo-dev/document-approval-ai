"""The approval: recorded, or refused and recorded."""

import asyncio
import uuid
from collections.abc import Callable
from typing import Any

from sqlmodel import Session, select, text

from app.checks import CheckOutput
from app.decisions.rules import refusal, visible
from app.flow.facts import gather
from app.flow.store import record_checks, run_checks
from app.flow.view import case_view
from app.models import CheckResult, Decision, DeniedAttempt, Document, User, WorkCase
from app.schemas.cases import DecisionCreate
from app.schemas.errors import RefusalCode
from app.statuses import CaseStatus, Rule, change_status


def _compared(result: str, findings: list[dict[str, Any]]) -> Any:
    return result, [(f["reason"], f["expected"], f["found"]) for f in findings]


def _same_as_seen(
    session: Session, case: WorkCase, outputs: dict[Rule, CheckOutput]
) -> bool:
    stored = session.exec(
        select(CheckResult).where(CheckResult.run_id == case.current_run_id)
    )
    seen = {row.rule: _compared(row.result, row.findings) for row in stored}
    return seen == {
        rule: _compared(o.result, [f.model_dump(mode="json") for f in o.findings])
        for rule, o in outputs.items()
    }


def _data_of_now(session: Session, case: WorkCase) -> RefusalCode | None:
    """Runs the checks again. A change is saved, and the person must look again."""
    facts = asyncio.run(gather(session, case))
    if not facts.erp_answered:
        return RefusalCode.erp_unavailable
    outputs = run_checks(facts)
    # Equal results are not written again: that would route the case again, and
    # send back one that a reviewer passed on
    if _same_as_seen(session, case, outputs):
        return None
    record_checks(session, case, facts, outputs)
    return RefusalCode.data_changed


def approve(
    session: Session,
    signed_in: Callable[[], User],
    case_id: uuid.UUID,
    body: DecisionCreate,
) -> RefusalCode | None:
    """Gives the reason of a refusal. Commits the decision or the refusal.

    `signed_in` reads who asks, or raises the 401 of a login that is not accepted.
    """
    # One decision at a time, or two approvals could each miss the other
    session.connection().execute(text("SELECT pg_advisory_xact_lock(1)"))
    # The wait can be long: what was read of the account before it may be old
    session.expire_all()
    user = signed_in()
    case = session.get(WorkCase, case_id)
    document = session.get(Document, case.document_id) if case else None
    if not case or not document or not visible(user, document):
        code: RefusalCode | None = RefusalCode.not_found
    else:
        # The rules come first: a number approved a moment ago also changes the
        # findings of K7, and the answer must say that it cannot be approved
        code = refusal(session, user, case, document)
        if code is None:
            if case_view(session, case, user).seen_fingerprint != body.seen_fingerprint:
                code = RefusalCode.data_changed
            else:
                code = _data_of_now(session, case)
    if code:
        session.add(
            DeniedAttempt(
                person_id=user.id,
                action=body.action,
                case_id=case.id if case else None,
                reason=code,
            )
        )
    else:
        assert case
        session.add(
            Decision(
                case_id=case.id,
                action=body.action,
                reason=body.reason,
                person_id=user.id,
                seen_fingerprint=body.seen_fingerprint,
            )
        )
        change_status(session, case, CaseStatus.approved)
    session.commit()
    return code
