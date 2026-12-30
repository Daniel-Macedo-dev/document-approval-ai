"""No quantity of a delivery sheet counts before its columns are confirmed."""

import asyncio
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, col, select

from app.checks import Facts
from app.checks.common import line_numbers
from app.flow import graph
from app.flow.store import record_checks, run_checks
from app.models import CheckResult, ExtractedField, Run, WorkCase
from app.reading.sheet import read_header, read_sheet
from app.statuses import (
    CHECKS,
    CaseStatus,
    CheckOutcome,
    DocumentType,
    Role,
    Rule,
    RunStatus,
)
from tests.checks.labelled import BUYER
from tests.checks.make import VALE, VALE_NAME, reading_of
from tests.data import dataset
from tests.flow import test_approve as approval
from tests.flow.make import (
    WAIT_SECONDS,
    add_layout,
    gathered,
    sheet_file,
    stored_case,
    workbook,
)
from tests.flow.story import Person, run_jobs, sql
from tests.reading import conftest as reader
from tests.reading.conftest import FakeModel

# The same queue, database and people as the tests of an approval
libraries, clean = approval.libraries, approval.clean
ana, carla = approval.ana, approval.carla
# Used by every test here: the name of a sheet is asked of a fake, so that no result
# comes from a recording that is missing
model = reader.model

SHEET = DocumentType.delivery_sheet
ENT_01 = dataset.DATA / "delivery_sheets/xlsx/ent-01.xlsx"
# A line of the story, as a stored reading holds it
LINE: dict[str, object] = {
    "supplier_cnpj": VALE,
    "recipient_cnpj": BUYER,
    "number": "ENT-1",
    "order_number": "PO-4471",
    "lines.1.item": "P-204",
    "lines.1.quantity": "50",
}


def uploaded(sender: Person, model: FakeModel) -> str:
    """ent-01, sent and read by a real worker; the model names its supplier."""
    model.reply = {"supplier_name": VALE_NAME}
    answer = sender.upload(ENT_01.read_bytes(), SHEET)
    assert answer.status_code == 201, answer.text
    case_id: str = answer.json()["case_id"]
    run_jobs()
    return case_id


@pytest.mark.usefixtures("erp", "files")
def test_an_uploaded_sheet_is_read_and_waits_for_its_columns_to_be_confirmed(
    session: Session, ana: Person, model: FakeModel
) -> None:
    case_id = uploaded(ana, model)

    case = ana.case(case_id)
    read = asyncio.run(read_sheet(ENT_01.read_bytes()))
    fields = {field["name"]: field for field in case["fields"]}
    assert fields == {f.name: f.model_dump(mode="json") for f in read.fields}
    assert fields["supplier_name"]["value"] == VALE_NAME
    assert fields["lines.1.quantity"]["value"] == "50"
    assert case["status"] == "waiting_review"
    assert {c["rule"]: c["result"] for c in case["checks"]}["K4"] == "cannot_check"
    assert case["sheet_columns"] == {
        "item": "A",
        "description": "B",
        "quantity": "C",
        "header_rows": [10],
        "confirmed": False,
    }
    facts = gathered(session, session.get_one(WorkCase, uuid.UUID(case_id)))
    assert (facts.columns_confirmed, line_numbers(facts.reading)) == (False, [])


@pytest.mark.usefixtures("erp", "files")
def test_a_sheet_that_only_its_columns_hold_never_counts_once_approved(
    session: Session,
    sender: uuid.UUID,
    client: TestClient,
    ana: Person,
    carla: Person,
    model: FakeModel,
) -> None:
    case_id = uploaded(ana, model)

    case = ana.case(case_id)
    # Read in full and of a supplier that is found: all but the quantities pass
    assert (case["run"]["status"], case["supplier_cnpj"]) == ("done", VALE)
    assert {c["rule"]: c["result"] for c in case["checks"]} == {
        "K1": "pass",
        "K2": "pass",
        "K4": "cannot_check",
        "K7": "pass",
        "K8": "pass",
    }
    assert case["status"] == "waiting_review"

    reviewer = Person(client, Role.reviewer)
    answer = reviewer.approve(case_id, action="pass_to_approver")
    assert answer.status_code == 200, answer.text
    answer = carla.approve(case_id)
    assert answer.status_code == 200, answer.text

    later = stored_case(session, sender, reading_of(LINE))
    facts = gathered(session, later)

    others = [(other.status, other.lines) for other in facts.other_cases]
    assert others == [(CaseStatus.approved, [])]
    k4 = run_checks(facts)[Rule.K4]
    assert k4.result == CheckOutcome.cannot_check
    assert [finding.found["missing"] for finding in k4.findings] == ["counted cases"]


@pytest.mark.usefixtures("erp", "files")
def test_the_confirmed_column_is_the_one_checked_stored_and_shown(
    session: Session, sender: uuid.UUID, client: TestClient
) -> None:
    content = workbook(
        ["Código", "Descrição", "Qtde entregue", "Caixas"],
        ["P-204", "Flange usinada", 50, 20],
    )
    proposed = read_header(content).columns
    assert proposed and proposed.quantity == "C"
    add_layout(session, sender, VALE, content, quantity="D")
    # Stored with the proposed column, as the reader gives it
    read = reading_of(LINE)
    read.fields = [f for f in read.fields if not f.name.startswith("lines.")]
    read.fields += asyncio.run(read_sheet(content, proposed)).fields
    case = stored_case(
        session, sender, read, SHEET, CaseStatus.checking, content=content
    )

    facts = gathered(session, case)
    record_checks(session, case, facts, run_checks(facts))
    session.commit()

    stored = select(ExtractedField.value, ExtractedField.cell).where(
        ExtractedField.run_id == case.current_run_id,
        ExtractedField.field == "lines.1.quantity",
    )
    assert session.exec(stored).all() == [("20", "D2")]
    assert case.status == CaseStatus.waiting_approval
    view = Person(client, Role.reviewer).case(str(case.id))
    assert view["sheet_columns"]["quantity"] == "D"
    assert view["sheet_columns"]["confirmed"] is True
    (k4,) = [check for check in view["checks"] if check["rule"] == "K4"]
    assert k4["findings"][0]["found"]["quantity"] == "20"


@pytest.mark.parametrize("later", [DocumentType.invoice, SHEET])
@pytest.mark.usefixtures("erp", "files")
def test_an_approved_sheet_with_unconfirmed_columns_adds_no_quantity(
    session: Session, sender: uuid.UUID, later: DocumentType
) -> None:
    confirmed = sheet_file()
    add_layout(session, sender, VALE, confirmed)
    other_titles = sheet_file(titles=["Código", "Descrição", "Quantidade entregue"])
    stored_case(
        session,
        sender,
        reading_of(LINE),
        SHEET,
        CaseStatus.approved,
        VALE,
        other_titles,
    )
    read = reading_of(LINE | {"number": "ENT-2"})
    case = stored_case(session, sender, read, later, content=confirmed)

    facts = gathered(session, case)

    assert [other.lines for other in facts.other_cases] == [[]]
    k4 = run_checks(facts)[Rule.K4]
    assert k4.result == CheckOutcome.cannot_check
    assert [finding.found["missing"] for finding in k4.findings] == ["counted cases"]


@pytest.mark.usefixtures("erp", "files")
def test_two_workers_on_one_sheet_leave_one_run_and_one_result(
    session: Session,
    sender: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
    model: FakeModel,
) -> None:
    # Code finds the other fields of this file, so the name is all that is asked
    model.reply = {"supplier_name": None}
    content = ENT_01.read_bytes()
    case = stored_case(
        session, sender, None, SHEET, CaseStatus.reading, content=content
    )
    state: graph.State = {"case_id": str(case.id)}
    both = threading.Barrier(2, timeout=WAIT_SECONDS)
    real_now, real_gather = graph.get_datetime_utc, graph.gather

    def now() -> datetime:
        both.wait()  # each saw a case with no run
        return real_now()

    async def gather(session: Session, case: WorkCase) -> Facts:
        facts = await real_gather(session, case)
        both.wait()  # each has its facts, and none has routed the case
        return facts

    def twice(step: Callable[[graph.State], None]) -> None:
        with ThreadPoolExecutor(2) as pool:
            for done in [pool.submit(step, state) for _ in range(2)]:
                done.result(WAIT_SECONDS)

    monkeypatch.setattr(graph, "get_datetime_utc", now)
    monkeypatch.setattr(graph, "gather", gather)

    twice(graph.read_step)
    # The move to checking is a race of its own, which one of the two would lose
    sql("UPDATE work_case SET status = 'checking' WHERE id = :id", id=case.id)
    twice(graph.check)

    of_case = Run.case_id == case.id
    assert session.exec(select(Run.status).where(of_case)).all() == [RunStatus.done]
    runs = session.exec(select(Run.id).where(of_case)).all()
    assert len(runs) == 1
    rules = select(CheckResult.rule).where(col(CheckResult.run_id).in_(runs))
    assert sorted(session.exec(rules)) == sorted(CHECKS[SHEET])
    session.refresh(case)
    assert case.status == CaseStatus.waiting_review
