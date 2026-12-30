"""What is stored of a reading and of its checks. The caller commits."""

import uuid
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from sqlmodel import Session, col, select, update

from app.checks import BUILT, CheckOutput, Facts
from app.checks.common import as_decimal, as_number, read
from app.models import (
    CheckResult,
    Document,
    ExtractedField,
    ModelCall,
    PolicyPassage,
    Run,
    WorkCase,
    get_datetime_utc,
)
from app.policies import _in_force
from app.reading import Reading
from app.schemas.cases import ReadField
from app.statuses import (
    CHECKS,
    CaseStatus,
    CheckOutcome,
    DocumentType,
    Finding,
    Reason,
    Rule,
    RunStatus,
    change_status,
)

# What a check that was not run says is missing
NOT_RUN: dict[str, str | int] = {"missing": "check"}
# The passage that a check cites when it is given up without being run
GIVEN_UP: dict[Rule, tuple[str, str]] = {
    Rule.K1: ("POL-01", "2.1"),
    Rule.K2: ("POL-02", "2.2"),
    Rule.K3: ("POL-07", "2.2"),
    Rule.K4: ("POL-04", "2.1"),
    Rule.K5: ("POL-03", "2.1"),
    Rule.K6: ("POL-07", "3.2"),
    Rule.K7: ("POL-06", "2.2"),
    Rule.K8: ("POL-05", "3.1"),
}


def _add_fields(session: Session, run_id: uuid.UUID, fields: list[ReadField]) -> None:
    for field in fields:
        rest = field.model_dump(exclude={"name"})
        session.add(ExtractedField(run_id=run_id, field=field.name, **rest))


def save_reading(
    session: Session,
    case: WorkCase,
    document: Document,
    reading: Reading,
    started_at: datetime,
) -> None:
    """A new run of the case, which becomes its current one."""
    run = Run(
        case_id=case.id,
        model=reading.model,
        prompt_version=reading.prompt_version,
        started_at=started_at,
        finished_at=get_datetime_utc(),
        status=reading.status,
        hidden_text=[hidden.model_dump() for hidden in reading.hidden_text],
    )
    session.add(run)
    session.flush()
    _add_fields(session, run.id, reading.fields)
    for made in reading.model_calls:
        session.add(ModelCall(run_id=run.id, cost=Decimal(0), **made.model_dump()))
    case.current_run_id = run.id
    # Copied from the run that was current: they are written when checks end
    case.supplier_cnpj, case.order_number, case.total = None, None, None
    document.number = read(reading, "number", str)[0]
    document.pages_received = reading.pages_received
    document.pages_read = reading.pages_read
    session.add_all([case, document])


def _as_on_the_page(field: ReadField) -> list[tuple[int, str]]:
    """The order of the fields, with line 2 before line 10."""
    return [(int(p), "") if p.isdigit() else (0, p) for p in field.name.split(".")]


def as_reading(
    document: Document, run: Run | None, rows: Sequence[ExtractedField]
) -> Reading:
    """The stored rows as a reading again, without its model calls."""
    fields = [
        ReadField.model_validate(r.model_dump() | {"name": r.field}) for r in rows
    ]
    return Reading.model_validate(
        {
            "status": run.status if run else RunStatus.reading_error,
            "pages_received": document.pages_received,
            "pages_read": document.pages_read or 0,
            "fields": sorted(fields, key=_as_on_the_page),
            "hidden_text": run.hidden_text if run else [],
            "model": run.model if run else "",
            "prompt_version": run.prompt_version if run else "",
            "model_calls": [],
        }
    )


def stored_reading(session: Session, case: WorkCase, document: Document) -> Reading:
    """The reading of the current run of a case, without its model calls."""
    run = session.get(Run, case.current_run_id) if case.current_run_id else None
    rows = session.exec(
        select(ExtractedField).where(ExtractedField.run_id == case.current_run_id)
    ).all()
    return as_reading(document, run, rows)


def run_checks(facts: Facts) -> dict[Rule, CheckOutput]:
    return {rule: BUILT[rule](facts) for rule in CHECKS[facts.type] if rule in BUILT}


def save_checks(
    session: Session, run_id: uuid.UUID, outputs: dict[Rule, CheckOutput]
) -> None:
    """The only writer of check results. A change drops the run's explanation."""
    for rule, output in outputs.items():
        if output.result != CheckOutcome.pass_:
            if any(finding.reason is None for finding in output.findings):
                raise ValueError(f"{rule}: a {output.result} needs its reason")
    # The step that explains takes this lock to store its text, and then reads the
    # results again: it cannot store a text of the results that are replaced here
    owner = select(Run.case_id).where(Run.id == run_id)
    lock = select(WorkCase.id).where(col(WorkCase.id).in_(owner)).with_for_update()
    session.exec(lock).all()
    stored = session.exec(select(CheckResult).where(CheckResult.run_id == run_id))
    rows = {row.rule: row for row in stored}
    changed = False
    for rule, output in outputs.items():
        row = rows.get(rule) or CheckResult(
            run_id=run_id, rule=rule, result=output.result, findings=[]
        )
        findings = [f.model_dump(mode="json") for f in output.findings]
        changed |= (row.result, row.findings) != (output.result, findings)
        row.result = output.result
        row.findings = findings
        session.add(row)
    if changed:  # not through a loaded run, which may be older than the lock
        session.exec(update(Run).where(col(Run.id) == run_id).values(explanation=None))


def _store_checked_lines(
    session: Session, case: WorkCase, run_id: uuid.UUID, reading: Reading
) -> None:
    """Puts the lines that were checked in place of those read with other columns,
    so that the screen shows what was checked.
    """
    document = session.get_one(Document, case.document_id)
    run = session.get_one(Run, run_id)
    run.status, document.pages_read = reading.status, reading.pages_read
    session.add_all([run, document])
    query = select(ExtractedField).where(
        ExtractedField.run_id == run_id,
        col(ExtractedField.field).startswith("lines."),
    )
    rows = session.exec(query).all()
    checked = [f for f in reading.fields if f.name.startswith("lines.")]
    stored = as_reading(document, run, rows).fields
    if {f.name: f for f in stored} == {f.name: f for f in checked}:
        return
    for row in rows:
        session.delete(row)
    session.flush()
    _add_fields(session, run_id, checked)


def record_checks(
    session: Session,
    case: WorkCase,
    facts: Facts,
    outputs: dict[Rule, CheckOutput],
) -> None:
    """Saves the results, copies the values to the case and gives it its route."""
    assert case.current_run_id
    save_checks(session, case.current_run_id, outputs)
    # After save_checks, which locks the case
    if facts.type == DocumentType.delivery_sheet and facts.columns_confirmed:
        _store_checked_lines(session, case, case.current_run_id, facts.reading)
    case.supplier_cnpj = facts.supplier.cnpj if facts.supplier else None
    case.order_number = read(facts.reading, "order_number", as_number)[0]
    case.total = read(facts.reading, "total", as_decimal)[0]
    session.add(case)
    # Silence is not a pass: a check of the type that did not run is not one
    consistent = facts.reading.status == RunStatus.done and all(
        rule in outputs and outputs[rule].result == CheckOutcome.pass_
        for rule in CHECKS[facts.type]
    )
    route = CaseStatus.waiting_approval if consistent else CaseStatus.waiting_review
    if case.status != route:
        change_status(session, case, route)


def not_run(session: Session, type: DocumentType) -> dict[Rule, CheckOutput]:
    """What stands for the checks of a type when they are not run."""
    codes = {policy.id: policy.code for policy in _in_force(session)}
    query = select(PolicyPassage).where(col(PolicyPassage.policy_id).in_(codes))
    passages = {(codes[p.policy_id], p.section): p.id for p in session.exec(query)}
    cited = dict(GIVEN_UP)
    if type == DocumentType.delivery_sheet:
        cited[Rule.K4] = ("POL-04", "3.2")
    outputs = {}
    for rule in CHECKS[type]:
        finding = Finding(
            reason=Reason.data_missing,
            expected={},
            found=NOT_RUN,
            fields=[],
            passage_id=passages[cited[rule]],
        )
        outputs[rule] = CheckOutput(
            result=CheckOutcome.cannot_check, findings=[finding]
        )
    return outputs


def give_up(session: Session, case_id: uuid.UUID) -> None:
    """Hands to a person a case that the flow could not take to its route.

    Nothing is gathered and no check is run, as that may be what fails. A case
    that already waits is only left with no text, so that it is not tried for ever.
    """
    case = session.get_one(WorkCase, case_id, with_for_update=True)
    waiting = (CaseStatus.waiting_review, CaseStatus.waiting_approval)
    if case.status in waiting and case.current_run_id:
        run = session.get_one(Run, case.current_run_id)
        if run.explanation is None:
            run.explanation = {}
            session.add(run)
    unrouted = (CaseStatus.received, CaseStatus.reading, CaseStatus.checking)
    if case.status not in unrouted:
        return
    if case.status == CaseStatus.received:
        change_status(session, case, CaseStatus.reading)
    document = session.get_one(Document, case.document_id)
    if not case.current_run_id:
        nothing_read = as_reading(document, None, [])
        save_reading(session, case, document, nothing_read, get_datetime_utc())
    assert case.current_run_id
    save_checks(session, case.current_run_id, not_run(session, document.type))
    change_status(session, case, CaseStatus.waiting_review)
