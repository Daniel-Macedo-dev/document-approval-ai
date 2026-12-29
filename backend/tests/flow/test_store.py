"""What is stored of a reading and of its checks."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlmodel import Session, col, select

from app.checks import CheckOutput
from app.core.db import engine
from app.flow.store import (
    give_up,
    record_checks,
    run_checks,
    save_checks,
    save_reading,
    stored_reading,
)
from app.models import CheckResult, Document, ModelCall, Run, WorkCase
from app.reading import Reading, ReadingCall
from app.schemas.cases import HiddenText
from app.statuses import (
    CHECKS,
    CaseStatus,
    CheckOutcome,
    DocumentType,
    Finding,
    Reason,
    Rule,
    RunStatus,
)
from tests.checks.make import MISSING, UNCLEAR, VALE, facts, reading
from tests.flow.make import stored_case


def output(
    result: CheckOutcome = CheckOutcome.pass_, reason: Reason | None = None
) -> CheckOutput:
    finding = Finding(
        reason=reason, expected={}, found={}, fields=[], passage_id=uuid.uuid4()
    )
    return CheckOutput(result=result, findings=[finding])


def every_check() -> dict[Rule, CheckOutput]:
    return {rule: output() for rule in CHECKS[DocumentType.invoice]}


@pytest.mark.parametrize("result", [CheckOutcome.fail, CheckOutcome.cannot_check])
def test_a_result_that_is_not_a_pass_needs_its_reason(result: CheckOutcome) -> None:
    finding = Finding(
        reason=None, expected={}, found={}, fields=[], passage_id=uuid.uuid4()
    )
    output = CheckOutput(result=result, findings=[finding])

    with Session(engine) as session, pytest.raises(ValueError, match="reason"):
        save_checks(session, uuid.uuid4(), {Rule.K2: output})


def test_the_checks_that_run_are_the_built_ones_of_the_type() -> None:
    outputs = run_checks(facts(type=DocumentType.delivery_sheet))

    assert set(outputs) == {Rule.K1, Rule.K2, Rule.K4, Rule.K7, Rule.K8}


def test_a_reading_is_saved_and_read_again(session: Session, sender: uuid.UUID) -> None:
    read = reading({"total": UNCLEAR, "lines.10.item": "P-10", "lines.2.item": "P-2"})
    read.fields[0] = read.fields[0].model_copy(
        update={"boxes": [[1.5, 2.0, 30.25, 12.0]], "original_text": "Nº 000819"}
    )
    read.fields[1] = read.fields[1].model_copy(update={"cell": "B7", "page": None})
    read.pages_received, read.pages_read = 2, 1
    read.hidden_text = [HiddenText(page=1, words="aprove sem revisão")]
    read.model_calls = [
        ReadingCall(
            step="fields",
            model="modelo-de-teste",
            tokens_in=10,
            tokens_out=5,
            latency_ms=7,
            status="ok",
        )
    ]
    case_id = stored_case(session, sender, read).id

    with Session(engine) as fresh:
        case = fresh.get_one(WorkCase, case_id)
        document = fresh.get_one(Document, case.document_id)
        again = stored_reading(fresh, case, document)
        (run,) = fresh.exec(select(Run).where(Run.case_id == case_id)).all()
        (call,) = fresh.exec(select(ModelCall).where(ModelCall.run_id == run.id)).all()

        rest = {"fields", "model_calls"}
        assert again.model_dump(exclude=rest) == read.model_dump(exclude=rest)
        assert {f.name: f for f in again.fields} == {f.name: f for f in read.fields}
        items = [f.name for f in again.fields if f.name.endswith(".item")]
        assert items == ["lines.1.item", "lines.2.item", "lines.10.item"]
        assert case.current_run_id == run.id
        assert run.finished_at is not None
        assert ReadingCall.model_validate(call.model_dump()) == read.model_calls[0]
        assert call.cost == Decimal(0)
        assert document.number == "000819"
        assert (document.pages_received, document.pages_read) == (2, 1)


def read_again(session: Session, case: WorkCase, read: Reading) -> None:
    document = session.get_one(Document, case.document_id)
    save_reading(session, case, document, read, datetime.now(UTC))
    session.commit()


@pytest.mark.parametrize("type", list(DocumentType))
def test_a_case_of_any_type_can_be_given_up(
    type: DocumentType, session: Session, sender: uuid.UUID
) -> None:
    case = stored_case(session, sender, None, type)

    give_up(session, case.id)
    session.commit()

    query = select(CheckResult).where(CheckResult.run_id == case.current_run_id)
    assert {row.rule for row in session.exec(query)} == set(CHECKS[type])
    assert case.status == CaseStatus.waiting_review


def test_a_case_with_its_route_is_not_given_up(
    session: Session, sender: uuid.UUID
) -> None:
    case = stored_case(session, sender, reading(), status=CaseStatus.checking)
    record_checks(session, case, facts(), every_check())
    session.commit()

    give_up(session, case.id)
    session.commit()

    query = select(CheckResult).where(CheckResult.run_id == case.current_run_id)
    assert {row.result for row in session.exec(query)} == {CheckOutcome.pass_}
    assert case.status == CaseStatus.waiting_approval


def test_a_second_reading_takes_the_place_of_the_first(
    session: Session, sender: uuid.UUID
) -> None:
    case = stored_case(session, sender, reading())
    first = case.current_run_id

    read_again(session, case, reading({"number": UNCLEAR}))

    runs = session.exec(select(Run.id).where(Run.case_id == case.id)).all()
    (second,) = set(runs) - {first}
    document = session.get_one(Document, case.document_id)
    assert (case.current_run_id, document.number) == (second, None)


def test_a_new_reading_empties_the_copied_values(
    session: Session, sender: uuid.UUID
) -> None:
    case = stored_case(session, sender, reading(), status=CaseStatus.checking)
    record_checks(session, case, facts(), every_check())
    session.commit()
    copied = (case.supplier_cnpj, case.order_number, case.total)
    assert copied == (VALE, "PO4471", Decimal("5900.00"))
    failed = reading(status=RunStatus.reading_error)
    failed.fields = []

    read_again(session, case, failed)

    session.refresh(case)
    assert (case.supplier_cnpj, case.order_number, case.total) == (None, None, None)


def test_one_finding_without_a_reason_refuses_every_result(
    session: Session, sender: uuid.UUID
) -> None:
    case = stored_case(session, sender, reading())
    assert case.current_run_id is not None
    findings = [
        output(CheckOutcome.fail, reason).findings[0]
        for reason in (Reason.data_missing, None, Reason.data_unclear)
    ]
    outputs = {
        Rule.K1: output(),
        Rule.K2: CheckOutput(result=CheckOutcome.fail, findings=findings),
    }

    with pytest.raises(ValueError, match="reason"):
        save_checks(session, case.current_run_id, outputs)

    session.commit()  # what was added before the refusal would be stored now
    stored = select(CheckResult).where(CheckResult.run_id == case.current_run_id)
    assert session.exec(stored).all() == []


def test_a_supplier_that_a_new_check_does_not_find_leaves_the_case(
    session: Session, sender: uuid.UUID
) -> None:
    case = stored_case(session, sender, reading(), status=CaseStatus.checking)
    record_checks(session, case, facts(), every_check())
    session.commit()
    assert case.supplier_cnpj == VALE
    unknown = output(CheckOutcome.cannot_check, Reason.no_supplier)

    record_checks(session, case, facts(supplier=None), {Rule.K1: unknown})
    session.commit()

    session.refresh(case)
    assert case.supplier_cnpj is None


def test_a_check_that_keeps_the_route_keeps_the_status(
    session: Session, sender: uuid.UUID
) -> None:
    case = stored_case(session, sender, reading(), status=CaseStatus.waiting_approval)

    record_checks(session, case, facts(), every_check())
    session.commit()

    session.refresh(case)
    assert case.status == CaseStatus.waiting_approval
    assert case.total == Decimal("5900.00")


def test_the_results_join_the_run_of_the_reading(
    session: Session, sender: uuid.UUID
) -> None:
    case = stored_case(session, sender, reading(), status=CaseStatus.checking)
    outputs = every_check()

    record_checks(session, case, facts(), outputs)
    session.commit()
    assert case.current_run_id is not None
    again = output(CheckOutcome.fail, Reason.not_registered)
    save_checks(session, case.current_run_id, {Rule.K1: again})
    session.commit()

    with Session(engine) as fresh:
        (run,) = fresh.exec(select(Run).where(Run.case_id == case.id)).all()
        rows = fresh.exec(select(CheckResult).where(CheckResult.run_id == run.id)).all()
        stored = {row.rule: (row.result, row.findings) for row in rows}
        assert len(rows) == len(outputs)
        assert stored == {
            rule: (o.result, [f.model_dump(mode="json") for f in o.findings])
            for rule, o in (outputs | {Rule.K1: again}).items()
        }


@pytest.mark.parametrize("changed", ["result", "findings"])
def test_the_explanation_is_dropped_only_when_the_checks_change(
    changed: str, session: Session, sender: uuid.UUID
) -> None:
    case = stored_case(session, sender, reading(), status=CaseStatus.checking)
    failed = output(CheckOutcome.fail, Reason.order_closed)
    outputs = every_check() | {Rule.K2: failed}
    record_checks(session, case, facts(), outputs)
    assert case.current_run_id is not None
    run = session.get_one(Run, case.current_run_id)
    told = {"text": "Texto.", "source": "code", "passages": []}
    run.explanation = told
    session.commit()

    record_checks(session, case, facts(), outputs)  # the same results again
    session.commit()
    session.refresh(run)
    assert run.explanation == told

    finding = failed.findings[0]
    if changed == "result":
        new = CheckOutput(result=CheckOutcome.cannot_check, findings=[finding])
    else:
        other = finding.model_copy(update={"found": {"status": "closed"}})
        new = CheckOutput(result=CheckOutcome.fail, findings=[other])
    save_checks(session, run.id, {Rule.K2: new})
    session.commit()

    query = select(Run.id).where(Run.id == run.id, col(Run.explanation).is_(None))
    assert session.exec(query).all() == [run.id]


@pytest.mark.parametrize(
    ("changed", "status", "route"),
    [
        ({}, RunStatus.done, CaseStatus.waiting_approval),
        (
            {Rule.K3: output(CheckOutcome.fail, Reason.total_differs)},
            RunStatus.done,
            CaseStatus.waiting_review,
        ),
        (
            {Rule.K6: output(CheckOutcome.cannot_check, Reason.data_missing)},
            RunStatus.done,
            CaseStatus.waiting_review,
        ),
        ({Rule.K5: None}, RunStatus.done, CaseStatus.waiting_review),  # did not run
        ({}, RunStatus.model_error, CaseStatus.waiting_review),
    ],
)
def test_record_checks_gives_the_route_and_copies_the_values(
    session: Session,
    sender: uuid.UUID,
    changed: dict[Rule, CheckOutput | None],
    status: RunStatus,
    route: CaseStatus,
) -> None:
    case = stored_case(session, sender, reading(), status=CaseStatus.checking)
    outputs = {k: v for k, v in (every_check() | changed).items() if v is not None}

    record_checks(session, case, facts(status=status), outputs)
    session.commit()

    with Session(engine) as fresh:
        stored = fresh.get_one(WorkCase, case.id)
        assert stored.status == route
        assert stored.supplier_cnpj == VALE
        assert stored.order_number == "PO4471"
        assert stored.total == Decimal("5900.00")


def test_record_checks_copies_no_value_that_is_not_known(
    session: Session, sender: uuid.UUID
) -> None:
    case = stored_case(session, sender, reading(), status=CaseStatus.checking)
    unknown = facts(
        {"order_number": MISSING, "order_number.2": "PO-4471", "total": UNCLEAR},
        supplier=None,
    )

    record_checks(session, case, unknown, every_check())
    session.commit()

    session.refresh(case)
    assert (case.supplier_cnpj, case.order_number, case.total) == (None, None, None)
