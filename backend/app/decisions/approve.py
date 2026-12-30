"""A decision on a case: recorded, or refused and recorded."""

import asyncio
import logging
import uuid
from collections.abc import Callable
from typing import Any

from sqlmodel import Session, select, text

from app.checks import BUILT, CheckOutput, Facts
from app.decisions.rules import TURNS_DOWN, hold_for_approval, refusal, visible
from app.decisions.terms import add_terms
from app.flow.facts import gather
from app.flow.store import not_run, record_checks
from app.flow.view import case_view
from app.models import CheckResult, Decision, DeniedAttempt, Document, User, WorkCase
from app.schemas.cases import DecisionCreate
from app.schemas.errors import RefusalCode
from app.statuses import CHECKS, Action, CaseStatus, Rule, change_status

logger = logging.getLogger(__name__)
# The status that each decision gives the case
DECIDED = {
    Action.approve: CaseStatus.approved,
    Action.reject: CaseStatus.rejected,
    Action.send_back: CaseStatus.sent_back,
    Action.pass_to_approver: CaseStatus.waiting_approval,
}


def _compared(result: str, findings: list[dict[str, Any]]) -> Any:
    return result, [(f["reason"], f["expected"], f["found"]) for f in findings]


def _same_as_seen(
    session: Session,
    case: WorkCase,
    outputs: dict[Rule, CheckOutput],
    broken: set[Rule],
) -> bool:
    stored = session.exec(
        select(CheckResult).where(CheckResult.run_id == case.current_run_id)
    ).all()
    seen = {row.rule: _compared(row.result, row.findings) for row in stored}
    now = {
        rule: _compared(o.result, [f.model_dump(mode="json") for f in o.findings])
        for rule, o in outputs.items()
    }
    for rule in broken:  # it cannot be compared; all that runs now is
        seen.pop(rule, None)
        now.pop(rule, None)
    return seen == now


def _run_what_can(
    session: Session, facts: Facts
) -> tuple[dict[Rule, CheckOutput], set[Rule]]:
    """The checks of now, and those that raise, which stand as not run."""
    outputs: dict[Rule, CheckOutput] = {}
    broken: set[Rule] = set()
    for rule in CHECKS[facts.type]:
        if rule not in BUILT:
            continue
        try:
            outputs[rule] = BUILT[rule](facts)
        except Exception:
            logger.exception("Case %s: %s cannot be run", facts.case_id, rule)
            outputs[rule] = not_run(session, facts.type)[rule]
            broken.add(rule)
    return outputs, broken


def _data_of_now(
    session: Session, case: WorkCase, action: Action
) -> RefusalCode | None:
    """Runs the checks again. A change is saved, and the person must look again.

    What cannot be run does not keep a person from turning the case down, but
    nothing is approved or passed on without it. A change that cannot be saved
    lets no decision pass.
    """
    without_it = None if action in TURNS_DOWN else RefusalCode.not_allowed
    # After an error of the database, a savepoint leaves the transaction usable,
    # with its lock, so that the decision or the refusal can still be written
    try:
        with session.begin_nested():
            facts = asyncio.run(gather(session, case))
            if not facts.erp_answered:
                return RefusalCode.erp_unavailable
            outputs, broken = _run_what_can(session, facts)
            same = _same_as_seen(session, case, outputs, broken)
    except Exception:
        logger.exception("Case %s: it cannot be checked again", case.id)
        return without_it
    # Equal results are not written again: that would route the case again, and
    # send back one that a reviewer passed on
    if same:
        return without_it if broken else None
    try:
        with session.begin_nested():
            record_checks(session, case, facts, outputs)
    except Exception:
        logger.exception("Case %s: its new results cannot be saved", case.id)
    return RefusalCode.data_changed


def decide(
    session: Session,
    signed_in: Callable[[], User],
    case_id: uuid.UUID,
    body: DecisionCreate,
) -> RefusalCode | None:
    """Gives the reason of a refusal. Commits the decision or the refusal.

    `signed_in` reads who asks, or raises the 401 of a login that is not accepted.
    """
    # One decision at a time, or two of them could each miss the other
    session.connection().execute(text("SELECT pg_advisory_xact_lock(1)"))
    # The wait can be long: what was read of the account before it may be old
    session.expire_all()
    user = signed_in()
    if body.action not in TURNS_DOWN:  # they accept nothing: no limit holds them
        hold_for_approval(session, user)
        user = signed_in()  # the 401, or the role and level that are now locked
    case = session.get(WorkCase, case_id)
    document = session.get(Document, case.document_id) if case else None
    if not case or not document or not visible(user, document):
        code: RefusalCode | None = RefusalCode.not_found
    else:
        # The rules come first: a number approved a moment ago also changes the
        # findings of K7, and the answer must say that it cannot be approved
        code = refusal(session, user, case, document, body.action)
        if code is None:
            if case_view(session, case, user).seen_fingerprint != body.seen_fingerprint:
                code = RefusalCode.data_changed
            else:
                code = _data_of_now(session, case, body.action)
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
        assert case and document
        session.add(
            Decision(
                case_id=case.id,
                action=body.action,
                reason=body.reason,
                person_id=user.id,
                seen_fingerprint=body.seen_fingerprint,
            )
        )
        change_status(session, case, DECIDED[body.action])
        if body.action == Action.approve:  # in the same transaction: once
            add_terms(session, case, document)
    session.commit()
    return code
