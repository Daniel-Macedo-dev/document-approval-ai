"""No quantity of a delivery sheet counts before its columns are confirmed."""

import asyncio
import io
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from functools import partial
from typing import Any

import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, col, select

from app.checks import Facts
from app.checks.common import line_numbers
from app.core.config import settings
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
from tests.utils.erp import ErpServer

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


@pytest.fixture
def bruno(client: TestClient) -> Person:
    return Person(client, Role.reviewer)


def uploaded(
    sender: Person,
    model: FakeModel,
    content: bytes | None = None,
    name: str | None = VALE_NAME,
) -> str:
    """ent-01, or `content`, sent and read by a real worker; the model names its
    supplier.
    """
    model.reply = {"supplier_name": name}
    answer = sender.upload(content or ENT_01.read_bytes(), SHEET)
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


# What a reviewer sends where the answer does not depend on the columns
ANY_COLUMNS: dict[str, Any] = {
    "columns": {"item": "A", "description": "B", "quantity": "C", "header_rows": [1]},
    "seen_fingerprint": "seen",
}


def ent_01_again(quantity: int) -> bytes:
    """ent-01 as another delivery: the same column titles, another number."""
    book = openpyxl.load_workbook(ENT_01)
    book.worksheets[0]["B5"] = "ENT-0458"
    book.worksheets[0]["C11"] = quantity
    content = io.BytesIO()
    book.save(content)
    return content.getvalue()


def proposal(person: Person, case_id: str) -> dict[str, Any]:
    """The request that confirms the columns that the page of the case shows."""
    case = person.case(case_id)
    columns = dict(case["sheet_columns"])
    del columns["confirmed"]
    return {"columns": columns, "seen_fingerprint": case["seen_fingerprint"]}


def put_columns(person: Person, case_id: str, body: dict[str, Any]) -> Any:
    url = f"{settings.API_V1_STR}/cases/{case_id}/sheet-columns"
    return person.client.put(url, headers=person.headers, json=body)


def saved_matches() -> list[tuple[Any, ...]]:
    return sql(
        "SELECT supplier_cnpj, confirmed_by, columns ->> 'quantity' FROM sheet_layout"
    )


def k4_of(case: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    (k4,) = [check for check in case["checks"] if check["rule"] == "K4"]
    return k4["result"], k4["findings"][0]["found"]


@pytest.mark.usefixtures("erp", "files")
def test_confirmed_columns_are_checked_and_not_asked_for_again(
    ana: Person, bruno: Person, model: FakeModel
) -> None:
    case_id = uploaded(ana, model)

    answer = put_columns(bruno, case_id, proposal(bruno, case_id))

    assert answer.status_code == 200, answer.text
    case = answer.json()
    assert case["status"] == "waiting_approval"
    assert case["sheet_columns"]["confirmed"] is True
    assert k4_of(case) == ("pass", {"item": "P-204", "quantity": "50", "sum": "50"})
    assert saved_matches() == [(VALE, bruno.id, "C")]
    queued = "SELECT count(*) FROM procrastinate_jobs WHERE lock = :id"
    assert sql(queued, id=case_id) == [(1,)]  # to say again why it waits

    following = bruno.case(uploaded(ana, model, ent_01_again(10)))

    assert following["sheet_columns"]["confirmed"] is True
    # Both sheets count: 50 of the first and 10 of this one, of 50 ordered
    found = {"item": "P-204", "quantity": "10", "sum": "60"}
    assert k4_of(following) == ("fail", found)


@pytest.mark.usefixtures("erp", "files")
def test_a_sheet_that_another_check_holds_stays_in_review_for_that_reason(
    ana: Person, bruno: Person, model: FakeModel
) -> None:
    case_id = uploaded(ana, model, ent_01_again(500))

    answer = put_columns(bruno, case_id, proposal(bruno, case_id))

    assert answer.status_code == 200, answer.text
    case = answer.json()
    assert case["status"] == "waiting_review"
    assert approval.failed(case) == {"K4": "quantity_above_allowed"}


@pytest.mark.usefixtures("files")
def test_with_the_erp_off_the_match_is_saved_and_the_case_stays_as_it_was(
    erp: ErpServer, ana: Person, bruno: Person, model: FakeModel
) -> None:
    case_id = uploaded(ana, model)
    body = proposal(bruno, case_id)
    before = approval.stored_results()
    erp.stop()

    answer = put_columns(bruno, case_id, body)

    assert answer.status_code == 200, answer.text
    case = answer.json()
    assert case["status"] == "waiting_review"
    assert case["sheet_columns"]["confirmed"] is True
    assert approval.stored_results() == before
    assert saved_matches() == [(VALE, bruno.id, "C")]
    # The page that was open showed columns that were not confirmed
    assert approval.refused(put_columns(bruno, case_id, body)) == "data_changed"
    again = put_columns(bruno, case_id, proposal(bruno, case_id))
    assert again.status_code == 403, again.text
    assert again.json() == {
        "code": "wrong_status",
        "detail": "The columns of this layout are already confirmed.",
    }
    assert len(saved_matches()) == 1


@pytest.mark.parametrize("failing", ["gather", "record_checks"])
@pytest.mark.usefixtures("erp", "files")
def test_results_that_cannot_be_made_or_saved_leave_the_match_alone(
    ana: Person,
    bruno: Person,
    model: FakeModel,
    monkeypatch: pytest.MonkeyPatch,
    failing: str,
) -> None:
    case_id = uploaded(ana, model)
    body = proposal(bruno, case_id)
    before = approval.stored_results()

    async def no_facts(*_: object) -> Facts:
        raise RuntimeError("it cannot be gathered")

    def half_saved(*arguments: Any) -> None:
        record_checks(*arguments)  # written, and then the step fails
        raise RuntimeError("it cannot be saved")

    broken: dict[str, Callable[..., Any]] = {
        "gather": no_facts,
        "record_checks": half_saved,
    }
    monkeypatch.setattr(f"app.flow.confirm.{failing}", broken[failing])

    answer = put_columns(bruno, case_id, body)

    assert answer.status_code == 200, answer.text
    assert answer.json()["status"] == "waiting_review"
    assert approval.stored_results() == before
    assert saved_matches() == [(VALE, bruno.id, "C")]


@pytest.mark.usefixtures("erp", "files")
def test_a_sender_confirms_no_columns(
    ana: Person, bruno: Person, model: FakeModel
) -> None:
    case_id = uploaded(ana, model)
    body = proposal(bruno, case_id)

    assert approval.refused(put_columns(ana, case_id, body)) == "not_allowed"

    assert saved_matches() == []
    # The same request is good from a reviewer: only the role refused it
    assert put_columns(bruno, case_id, body).status_code == 200


@pytest.mark.usefixtures("erp", "files")
def test_the_same_request_again_is_refused_and_leaves_one_match(
    ana: Person, bruno: Person, model: FakeModel
) -> None:
    case_id = uploaded(ana, model)
    body = proposal(bruno, case_id)
    assert put_columns(bruno, case_id, body).status_code == 200

    # The case went on, so it no longer waits for review
    assert approval.refused(put_columns(bruno, case_id, body)) == "wrong_status"

    assert len(saved_matches()) == 1


@pytest.mark.usefixtures("erp", "files")
def test_two_reviewers_at_the_same_moment_save_one_match(
    client: TestClient, ana: Person, bruno: Person, model: FakeModel
) -> None:
    case_id = uploaded(ana, model)
    other = Person(client, Role.reviewer)
    body = proposal(bruno, case_id)

    answers = approval.while_they_wait(
        partial(put_columns, bruno, case_id, body),
        partial(put_columns, other, case_id, body),
    )

    assert sorted(answer.status_code for answer in answers) == [200, 403]
    (lost,) = [answer for answer in answers if answer.status_code == 403]
    assert lost.json()["code"] == "wrong_status"
    assert len(saved_matches()) == 1


@pytest.mark.usefixtures("erp", "files")
def test_a_reviewer_who_is_none_after_the_wait_is_refused(
    ana: Person, bruno: Person, model: FakeModel
) -> None:
    case_id = uploaded(ana, model)
    body = proposal(bruno, case_id)
    change = 'UPDATE "user" SET role = :role WHERE id = :id'

    (answer,) = approval.while_they_wait(
        partial(put_columns, bruno, case_id, body),
        meanwhile=partial(sql, change, id=bruno.id, role=Role.sender.value),
    )

    assert approval.refused(answer) == "not_allowed"
    assert saved_matches() == []


@pytest.mark.parametrize(
    ("columns", "other", "code"),
    [
        ({"quantity": "D"}, {}, "not_allowed"),
        ({"quantity": None}, {}, "not_allowed"),
        ({"item": "B", "description": "A"}, {}, "not_allowed"),
        ({"header_rows": [9, 10]}, {}, "not_allowed"),
        ({}, {"seen_fingerprint": "an old page"}, "data_changed"),
    ],
)
@pytest.mark.usefixtures("erp", "files")
def test_a_request_for_other_columns_or_from_an_old_page_saves_nothing(
    ana: Person,
    bruno: Person,
    model: FakeModel,
    columns: dict[str, Any],
    other: dict[str, str],
    code: str,
) -> None:
    case_id = uploaded(ana, model)
    good = proposal(bruno, case_id)
    before = bruno.case(case_id), approval.stored_results()
    body = good | {"columns": good["columns"] | columns} | other

    assert approval.refused(put_columns(bruno, case_id, body)) == code

    assert saved_matches() == []
    assert (bruno.case(case_id), approval.stored_results()) == before


@pytest.mark.usefixtures("erp", "files")
def test_a_sheet_of_an_unknown_supplier_has_no_columns_to_confirm(
    ana: Person, bruno: Person, model: FakeModel
) -> None:
    case_id = uploaded(ana, model, name=None)

    answer = put_columns(bruno, case_id, proposal(bruno, case_id))

    assert answer.status_code == 403, answer.text
    assert answer.json() == {
        "code": "not_allowed",
        "detail": "The supplier of this sheet is not known, so its columns cannot be"
        " confirmed. Send it back or reject it.",
    }
    assert saved_matches() == []


@pytest.mark.usefixtures("erp", "files")
def test_a_header_with_no_fingerprint_has_no_columns_to_confirm(
    session: Session, sender: uuid.UUID, bruno: Person
) -> None:
    # A second row of titles that code does not read
    content = workbook(
        ["Código", "Descrição", "Quantidade"],
        [None, None, "Pedida", "2026"],
        ["P-204", "Flange usinada", 100, 60],
        merged=["A1:A2", "B1:B2", "C1:D1"],
    )
    assert read_header(content).header_fingerprint == ""
    case = stored_case(
        session,
        sender,
        reading_of(LINE),
        SHEET,
        CaseStatus.waiting_review,
        VALE,
        content,
    )
    case_id = str(case.id)
    seen = bruno.case(case_id)["seen_fingerprint"]

    answer = put_columns(bruno, case_id, ANY_COLUMNS | {"seen_fingerprint": seen})

    assert answer.status_code == 403, answer.text
    assert answer.json()["code"] == "not_allowed"
    assert "column titles" in answer.json()["detail"]
    assert saved_matches() == []


@pytest.mark.parametrize(
    ("type", "status"),
    [
        (DocumentType.invoice, CaseStatus.waiting_review),
        (SHEET, CaseStatus.waiting_approval),
    ],
)
def test_only_a_delivery_sheet_that_waits_for_review_has_columns_to_confirm(
    session: Session,
    sender: uuid.UUID,
    bruno: Person,
    type: DocumentType,
    status: CaseStatus,
) -> None:
    case_id = str(stored_case(session, sender, None, type, status).id)

    answer = put_columns(bruno, case_id, ANY_COLUMNS)

    assert approval.refused(answer) == "wrong_status"
    unknown = put_columns(bruno, str(uuid.uuid4()), ANY_COLUMNS)
    assert approval.refused(unknown) == "not_found"
    assert saved_matches() == []
