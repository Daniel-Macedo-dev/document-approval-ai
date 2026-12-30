"""A reviewer confirms the proposed columns of a delivery sheet."""

import asyncio
import logging
import uuid
from collections.abc import Callable

from sqlmodel import Session, text

from app.decisions.approve import run_what_can
from app.decisions.rules import visible
from app.flow.facts import gather
from app.flow.layout import header_of, layouts
from app.flow.store import record_checks
from app.flow.view import case_view
from app.models import Document, SheetLayout, User, WorkCase
from app.schemas.cases import SheetColumnsUpdate
from app.schemas.errors import RefusalCode
from app.statuses import CaseStatus, DocumentType, Role

logger = logging.getLogger(__name__)


def _check_again(session: Session, case: WorkCase) -> None:
    """Saves the results of now, or nothing: the confirmed columns stay saved."""
    try:
        with session.begin_nested():
            facts = asyncio.run(gather(session, case))
            if facts.erp_answered:
                outputs, _ = run_what_can(session, facts)
                record_checks(session, case, facts, outputs)
    except Exception:
        logger.exception("Case %s: it cannot be checked with its columns", case.id)


def confirm(
    session: Session,
    signed_in: Callable[[], User],
    case_id: uuid.UUID,
    body: SheetColumnsUpdate,
) -> tuple[RefusalCode, str] | None:
    """Gives the code and reason of a refusal, which saves nothing. Else commits.

    `signed_in` reads who asks, or raises the 401 of a login that is not accepted.
    """
    # The lock of a decision: none may read the case while its checks run again
    session.connection().execute(text("SELECT pg_advisory_xact_lock(1)"))
    # The wait can be long: what was read of the account before it may be old
    session.expire_all()
    user = signed_in()
    if user.role != Role.reviewer:
        return RefusalCode.not_allowed, "Only a reviewer confirms the columns."
    case = session.get(WorkCase, case_id)
    document = session.get(Document, case.document_id) if case else None
    if not case or not document or not visible(user, document):
        return RefusalCode.not_found, "There is no such case."
    sheet = document.type == DocumentType.delivery_sheet
    if not sheet or case.status != CaseStatus.waiting_review:
        return (
            RefusalCode.wrong_status,
            "Only a delivery sheet that waits for review has columns to confirm.",
        )
    if case_view(session, case, user).seen_fingerprint != body.seen_fingerprint:
        return RefusalCode.data_changed, "The data changed. Look at the case again."
    supplier = case.supplier_cnpj
    if supplier is None:
        return (
            RefusalCode.not_allowed,
            "The supplier of this sheet is not known, so its columns cannot be"
            " confirmed. Send it back or reject it.",
        )
    header = header_of(document.fingerprint)
    if header is None or not header.header_fingerprint:
        return (
            RefusalCode.not_allowed,
            "The column titles of this sheet cannot be told apart from those of"
            " another layout, so its columns cannot be confirmed.",
        )
    if (supplier, header.header_fingerprint) in layouts(session, [supplier]):
        return (
            RefusalCode.wrong_status,
            "The columns of this layout are already confirmed.",
        )
    if body.columns != header.columns:  # also when there is no proposal
        return (
            RefusalCode.not_allowed,
            "Only the proposed columns can be confirmed. Other columns cannot be"
            " confirmed yet.",
        )
    session.add(
        SheetLayout(
            supplier_cnpj=supplier,
            header_fingerprint=header.header_fingerprint,
            columns=body.columns.model_dump(),
            confirmed_by=user.id,
        )
    )
    session.flush()  # before the savepoint, which must not take it back
    _check_again(session, case)
    session.commit()
    return None
