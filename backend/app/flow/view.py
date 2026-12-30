"""A case as the screen shows it."""

import asyncio
import hashlib
import json
import logging
import uuid
from collections.abc import Mapping
from typing import Any

from sqlmodel import Session, col, select

from app.decisions.rules import allowed_actions, only_sent_by, visible
from app.flow import erp
from app.flow.layout import shown_columns
from app.flow.store import stored_reading
from app.models import (
    CheckResult,
    ContractTerm,
    Document,
    Policy,
    PolicyPassage,
    Run,
    User,
    WorkCase,
)
from app.schemas.cases import (
    Case,
    CaseCheck,
    CaseDocument,
    CaseFinding,
    CasePayable,
    CaseRow,
    CaseRun,
    Explanation,
    FailedCheck,
    FindingContract,
    Passage,
    Person,
)
from app.statuses import CaseStatus, DocumentType, Finding, Reason, Rule

logger = logging.getLogger(__name__)
# Not part of what was seen: they depend on the person or on the ERP answering
NOT_SEEN = {
    "seen_fingerprint",
    "allowed_actions",
    "supplier_name",
    "payable",
    "explanation",  # it may be stored after the page was opened
}
# The sections of K7 that tell the status of the earlier case, and their plain ones
WITHOUT_STATUS = {"3.1": "2.1", "3.2": "2.2"}


def _finding(session: Session, stored: dict[str, object]) -> CaseFinding:
    finding = Finding.model_validate(stored)
    passage = session.get_one(PolicyPassage, finding.passage_id)
    policy = session.get_one(Policy, passage.policy_id)
    contract = None
    if finding.contract_term_id:
        term = session.get_one(ContractTerm, finding.contract_term_id)
        contract = FindingContract(
            case_id=term.case_id,
            number=term.contract_number,
            amendment_number=term.amendment_number,
            clause=term.clause,
            page=term.page,
        )
    return CaseFinding(
        **finding.model_dump(exclude={"passage_id", "contract_term_id"}),
        passage=Passage(
            id=passage.id,
            policy_code=policy.code,
            section=passage.section,
            text=passage.text,
        ),
        contract=contract,
    )


def _checks_and_text(
    session: Session, run_id: uuid.UUID | None
) -> tuple[list[CaseCheck], dict[str, Any] | None]:
    """The checks of a run and its stored text, read in one statement: with two, a
    re-check between them would pair the new findings with the old text.
    """
    query = (
        select(CheckResult, col(Run.explanation))
        .join(Run, col(Run.id) == col(CheckResult.run_id))
        .where(CheckResult.run_id == run_id)
        .order_by(col(CheckResult.rule))
    )
    rows = session.exec(query).all()
    checks = [
        CaseCheck(
            rule=row.rule,
            result=row.result,
            findings=[_finding(session, f) for f in row.findings],
        )
        for row, _ in rows
    ]
    return checks, rows[0][1] if rows else None


def case_checks(session: Session, run_id: uuid.UUID | None) -> list[CaseCheck]:
    """The checks of a run as the screen shows them, K1 to K8."""
    return _checks_and_text(session, run_id)[0]


def _by_number(reason: str | None, found: Mapping[str, object]) -> bool:
    """A K7 finding that names a case by its number; a payable has no case_id."""
    return reason == Reason.same_number and "case_id" in found


def _without_status(session: Session, finding: CaseFinding) -> None:
    """Cites the plain section in place of one that tells the earlier case's status."""
    if section := WITHOUT_STATUS.get(finding.passage.section):
        told = session.get_one(PolicyPassage, finding.passage.id)
        query = select(PolicyPassage).where(
            PolicyPassage.policy_id == told.policy_id,
            PolicyPassage.section == section,
        )
        plain = session.exec(query).one()
        finding.passage = finding.passage.model_copy(
            update={"id": plain.id, "section": section, "text": plain.text}
        )


def for_every_reader(session: Session, checks: list[CaseCheck]) -> list[CaseCheck]:
    """Changes K7 to what someone who may not see the earlier case is shown, for a
    text that is the same for everybody.
    """
    for check in (c for c in checks if c.rule == Rule.K7):
        if any(f.reason == Reason.same_file for f in check.findings):
            check.findings = [
                f for f in check.findings if not _by_number(f.reason, f.found)
            ]
        for finding in check.findings:
            if "case_id" in finding.found:
                _without_status(session, finding)
    return checks


def _hide_cases_of_others(session: Session, view: Case, user: User) -> None:
    """A sender learns that the number is taken, not by which case of another, and
    sees that case the same way whatever its status is.
    """
    for check in (c for c in view.checks if c.rule == Rule.K7):
        hidden = []
        for finding in check.findings:
            if case_id := finding.found.get("case_id"):  # a payable has none
                earlier = session.get_one(WorkCase, uuid.UUID(str(case_id)))
                if not visible(user, session.get_one(Document, earlier.document_id)):
                    hidden.append(finding)
        # Which case K7 names by number depends on whether the one of the same file
        # was sent back, so beside a hidden one no case is listed by its number
        if any(f.reason == Reason.same_file for f in hidden):
            check.findings = [
                f for f in check.findings if not _by_number(f.reason, f.found)
            ]
            hidden = [f for f in hidden if f.reason == Reason.same_file]
        for finding in hidden:
            finding.found = {"number": finding.found["number"]}
            _without_status(session, finding)


def case_view(session: Session, case: WorkCase, user: User) -> Case:
    """The case from the database and, for a delivery sheet, its stored file, with
    the fingerprint of what it shows. The ERP is not asked.
    """
    document = session.get_one(Document, case.document_id)
    sender = session.get_one(User, document.uploaded_by)
    reading = stored_reading(session, case, document)
    run = session.get(Run, case.current_run_id) if case.current_run_id else None
    checks, told = _checks_and_text(session, case.current_run_id)
    sheet_columns = None
    if document.type == DocumentType.delivery_sheet:
        supplier = case.supplier_cnpj or ""
        sheet_columns = shown_columns(session, document.fingerprint, supplier)
    view = Case(
        id=case.id,
        status=case.status,
        sender=Person(id=sender.id, name=sender.full_name),
        received_at=document.received_at,
        supplier_cnpj=case.supplier_cnpj,
        supplier_name=None,
        order_number=case.order_number,
        total=case.total,
        document=CaseDocument.model_validate(document, from_attributes=True),
        fields=reading.fields,
        checks=checks,
        hidden_text=reading.hidden_text,
        explanation=Explanation.model_validate(told) if told else None,
        run=CaseRun.model_validate(run, from_attributes=True) if run else None,
        payable=None,
        sheet_columns=sheet_columns,
        seen_fingerprint="",
        allowed_actions=[],
    )
    seen = view.model_dump(mode="json", exclude=NOT_SEEN)
    text = json.dumps(seen, sort_keys=True)
    view.seen_fingerprint = hashlib.sha256(text.encode()).hexdigest()
    view.allowed_actions = allowed_actions(session, user, case, document)
    # After the fingerprint, which is the same for everybody who looks
    if only_sent_by(user):
        _hide_cases_of_others(session, view, user)
    return view


def checks_of(
    session: Session, cases: list[WorkCase]
) -> dict[uuid.UUID | None, list[CheckResult]]:
    """The check results of the current runs of these cases, in one query."""
    runs = [case.current_run_id for case in cases if case.current_run_id]
    query = select(CheckResult).where(col(CheckResult.run_id).in_(runs))
    found: dict[uuid.UUID | None, list[CheckResult]] = {}
    for row in session.exec(query.order_by(col(CheckResult.rule))):
        found.setdefault(row.run_id, []).append(row)
    return found


def _in_the_row(check: CheckResult, user: User) -> list[dict[str, Any]]:
    """The findings whose reasons the row of this person lists."""
    findings = check.findings
    if only_sent_by(user) and any(f["reason"] == Reason.same_file for f in findings):
        # Or the reasons would tell the status of a case of another. An own case
        # goes too: telling them apart would take a query for each row
        return [f for f in findings if not _by_number(f["reason"], f["found"])]
    return findings


def case_row(
    case: WorkCase,
    document: Document,
    sender: User,
    checks: list[CheckResult],
    names: dict[str, str],
    user: User,
) -> CaseRow:
    reasons = dict.fromkeys(
        (row.rule, finding["reason"])
        for row in checks
        for finding in _in_the_row(row, user)
        if finding["reason"]
    )
    return CaseRow(
        id=case.id,
        status=case.status,
        type=document.type,
        number=document.number,
        supplier_name=names.get(case.supplier_cnpj or ""),
        total=case.total,
        sender=Person(id=sender.id, name=sender.full_name),
        received_at=document.received_at,
        reasons=[FailedCheck(rule=rule, reason=reason) for rule, reason in reasons],
    )


def supplier_names(cnpjs: set[str]) -> dict[str, str]:
    """From the ERP, as they are now. Empty when it does not answer."""

    async def ask() -> dict[str, str]:
        names = {}
        for number in cnpjs:
            if found := await erp.call("get_supplier", cnpj=number):
                names[number] = found["name"]
        return names

    try:
        return asyncio.run(ask())
    except erp.ErpUnavailable:
        logger.warning("No supplier names: the ERP did not answer", exc_info=True)
        return {}


def with_erp(view: Case) -> Case:
    """Adds the supplier's name and the payable, which only the ERP has."""
    number = view.supplier_cnpj
    if not number:
        return view
    view.supplier_name = supplier_names({number}).get(number)
    # Without a name the ERP is not answering: do not wait for it a second time
    if view.status == CaseStatus.posted and view.supplier_name and view.document.number:
        try:
            payables = asyncio.run(
                erp.call(
                    "list_payables",
                    supplier_cnpj=number,
                    invoice_number=view.document.number,
                )
            )
        except erp.ErpUnavailable:
            logger.warning("No payable: the ERP did not answer", exc_info=True)
        else:
            if payables:
                view.payable = CasePayable.model_validate(payables[0])
    return view
