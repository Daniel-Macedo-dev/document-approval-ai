"""A case as the screen shows it."""

import asyncio
import hashlib
import json
import logging
import uuid

from sqlmodel import Session, col, select

from app.decisions.rules import allowed_actions, only_sent_by, visible
from app.flow import erp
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
    FailedCheck,
    FindingContract,
    Passage,
    Person,
)
from app.statuses import CaseStatus, Finding, Reason, Rule

logger = logging.getLogger(__name__)
# Not part of what was seen: they depend on the person or on the ERP answering
NOT_SEEN = {"seen_fingerprint", "allowed_actions", "supplier_name", "payable"}
# The sections of K7 that tell the status of the earlier case, and their plain ones
WITHOUT_STATUS = {"3.1": "2.1", "3.2": "2.2"}


def _checks(session: Session, run_id: uuid.UUID | None) -> list[CheckResult]:
    query = select(CheckResult).where(CheckResult.run_id == run_id)
    return list(session.exec(query.order_by(col(CheckResult.rule))))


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


def _hide_cases_of_others(session: Session, view: Case, user: User) -> None:
    """A sender learns that the number is taken, not by which case of another, and
    sees that case the same way whatever its status is.
    """
    for check in (c for c in view.checks if c.rule == Rule.K7):
        # Read before anything is hidden, which takes the case_id away
        same_file = {
            f.found.get("case_id")
            for f in check.findings
            if f.reason == Reason.same_file
        }
        for finding in list(check.findings):
            case_id = finding.found.get("case_id")
            if case_id is None:  # a payable
                continue
            earlier = session.get_one(WorkCase, uuid.UUID(str(case_id)))
            if visible(user, session.get_one(Document, earlier.document_id)):
                continue
            # K7 adds this one to the same file only if the case was not sent back
            if finding.reason == Reason.same_number and case_id in same_file:
                check.findings.remove(finding)
                continue
            finding.found = {"number": finding.found["number"]}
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


def case_view(session: Session, case: WorkCase, user: User) -> Case:
    """The case from the database alone, with the fingerprint of what it shows."""
    document = session.get_one(Document, case.document_id)
    sender = session.get_one(User, document.uploaded_by)
    reading = stored_reading(session, case, document)
    run = session.get(Run, case.current_run_id) if case.current_run_id else None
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
        checks=[
            CaseCheck(
                rule=row.rule,
                result=row.result,
                findings=[_finding(session, f) for f in row.findings],
            )
            for row in _checks(session, case.current_run_id)
        ],
        hidden_text=reading.hidden_text,
        explanation=None,
        run=CaseRun.model_validate(run, from_attributes=True) if run else None,
        payable=None,
        sheet_columns=None,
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


def case_row(
    case: WorkCase,
    document: Document,
    sender: User,
    checks: list[CheckResult],
    names: dict[str, str],
) -> CaseRow:
    reasons = dict.fromkeys(
        (row.rule, finding["reason"])
        for row in checks
        for finding in row.findings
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
