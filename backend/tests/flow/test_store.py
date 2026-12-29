"""What is stored of a reading and of its checks."""

import uuid
from decimal import Decimal

import pytest
from sqlmodel import Session, select

from app.checks import CheckOutput
from app.core.db import engine
from app.flow.store import record_checks, run_checks, save_checks, stored_reading
from app.models import CheckResult, Document, ModelCall, Run, WorkCase
from app.reading import ReadingCall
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

    assert set(outputs) == {Rule.K1, Rule.K2, Rule.K4, Rule.K7}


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
