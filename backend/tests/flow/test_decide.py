"""Each decision: who may take it, when, and where the case and its graph end."""

import asyncio
from datetime import UTC, datetime
from functools import partial
from itertools import product
from typing import Any, NoReturn

import pytest
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlmodel import Session, text

from app.checks import BUILT
from app.core.config import settings
from app.decisions import approve as approving
from app.flow import graph as flow
from app.models import WorkCase
from app.statuses import Action, CaseStatus, Role, Rule
from tests.flow import test_approve as approval
from tests.flow.story import (
    REASON,
    Person,
    Readings,
    denials,
    payables,
    reading_of,
    recover,
    run_jobs,
    sql,
)
from tests.flow.test_approve import (
    VALE,
    approved_after_a_change,
    failed,
    for_review,
    passed_on,
    refused,
    stored_results,
    waiting,
    while_they_wait,
)
from tests.utils.erp import ErpServer, erp_database

# The same queue, files, contracts and people as the tests of an approval
libraries, clean = approval.libraries, approval.clean
ana, carla, readings = approval.ana, approval.carla, approval.readings

# Who may take which decision, and in which status. Every other cell is refused.
ACCEPTED: dict[Action, dict[Role, CaseStatus]] = {
    Action.approve: {Role.approver: CaseStatus.waiting_approval},
    Action.reject: {
        Role.reviewer: CaseStatus.waiting_review,
        Role.approver: CaseStatus.waiting_approval,
    },
    Action.send_back: {
        Role.reviewer: CaseStatus.waiting_review,
        Role.approver: CaseStatus.waiting_approval,
    },
    Action.pass_to_approver: {Role.reviewer: CaseStatus.waiting_review},
}
AFTER = {
    Action.approve: CaseStatus.approved,
    Action.reject: CaseStatus.rejected,
    Action.send_back: CaseStatus.sent_back,
    Action.pass_to_approver: CaseStatus.waiting_approval,
}
REFUSING = (Action.reject, Action.send_back)
# The pauses of a graph and its next steps
PAUSED: tuple[int, tuple[str, ...]] = (1, ("wait",))
ENDED: tuple[int, tuple[str, ...]] = (0, ())


def decisions() -> int:
    count: int = sql("SELECT count(*) FROM decision")[0][0]
    return count


def status_of(case_id: str) -> str:
    query = "SELECT status FROM work_case WHERE id = :id"
    found: str = sql(query, id=case_id)[0][0]
    return found


def refusal_of(action: Action, role: Role, status: CaseStatus) -> str | None:
    if role not in ACCEPTED[action]:
        return "not_allowed"
    return None if ACCEPTED[action][role] == status else "wrong_status"


def reset(case_id: str, status: CaseStatus) -> None:
    sql("DELETE FROM decision")
    sql("DELETE FROM denied_attempt")
    query = "UPDATE work_case SET status = :status WHERE id = :id"
    sql(query, status=status.value, id=case_id)


@pytest.mark.parametrize("status", list(CaseStatus))
@pytest.mark.usefixtures("erp")
def test_every_decision_of_every_role_in_every_status(
    status: CaseStatus,
    client: TestClient,
    readings: Readings,
    ana: Person,
    carla: Person,
) -> None:
    people = {
        Role.sender: ana,
        Role.reviewer: Person(client, Role.reviewer),
        Role.approver: carla,
        Role.administrator: Person(client, Role.administrator),
    }
    case_id = waiting(ana, readings, reading_of("inv-12"))
    reset(case_id, status)
    seen = carla.case(case_id)["seen_fingerprint"]

    for action, role in product(ACCEPTED, Role):
        reset(case_id, status)
        cell = (action, role, status)
        before = datetime.now(UTC)

        answer = people[role].approve(case_id, seen, action)

        rows = sql(
            "SELECT action, reason, person_id, seen_fingerprint, decided_at"
            " FROM decision"
        )
        if code := refusal_of(action, role, status):
            assert answer.status_code == 403, (cell, answer.text)
            assert answer.json()["code"] == code, cell
            assert rows == [], cell
            assert denials(case_id) == [code], cell
            assert status_of(case_id) == status, cell
        else:
            assert answer.status_code == 200, (cell, answer.text)
            assert answer.json()["status"] == AFTER[action], cell
            reason = None if action == Action.approve else REASON
            ((*kept, decided_at),) = rows
            assert kept == [action, reason, people[role].id, seen], cell
            assert before <= decided_at <= datetime.now(UTC), cell
            assert status_of(case_id) == AFTER[action], cell


@pytest.mark.usefixtures("erp")
def test_every_decision_but_an_approval_needs_a_reason(
    readings: Readings, ana: Person, carla: Person
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    seen = carla.case(case_id)["seen_fingerprint"]
    without: tuple[dict[str, str | None], ...] = (
        {},
        {"reason": None},
        {"reason": ""},
        {"reason": " \t\n"},
    )

    for action, reason in product((*REFUSING, Action.pass_to_approver), without):
        body = {"action": action, "seen_fingerprint": seen, **reason}
        answer = carla.decide(case_id, body)

        assert answer.status_code == 422, (action, reason, answer.text)
        assert answer.json()["detail"][0]["loc"] == ["body", "reason"]

    assert decisions() == 0
    assert denials(case_id) == []
    assert status_of(case_id) == CaseStatus.waiting_approval
    approved = carla.decide(case_id, {"action": "approve", "seen_fingerprint": seen})
    assert approved.status_code == 200, approved.text


@pytest.mark.parametrize(
    ("first", "second", "same_person"),
    [
        (Action.approve, Action.reject, False),
        (Action.send_back, Action.reject, False),
        (Action.approve, Action.approve, True),
        (Action.reject, Action.reject, True),
        (Action.send_back, Action.send_back, True),
    ],
)
@pytest.mark.usefixtures("erp")
def test_of_two_clicks_at_the_same_moment_one_decides(
    first: Action,
    second: Action,
    same_person: bool,
    client: TestClient,
    readings: Readings,
    ana: Person,
    carla: Person,
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    other = carla if same_person else Person(client, Role.approver, level=2)
    clicks = [(carla, first), (other, second)]
    seen = carla.case(case_id)["seen_fingerprint"]

    answers = while_they_wait(
        *(partial(person.approve, case_id, seen, action) for person, action in clicks)
    )

    assert sorted(answer.status_code for answer in answers) == [200, 403]
    ((person, action),) = [
        click
        for click, answer in zip(clicks, answers, strict=True)
        if answer.status_code == 200
    ]
    assert sql("SELECT action, person_id FROM decision") == [(action, person.id)]
    assert status_of(case_id) == AFTER[action]
    # A later click of the same decision
    assert refused(person.approve(case_id, seen, action)) == "wrong_status"
    assert denials(case_id) == ["wrong_status", "wrong_status"]
    assert decisions() == 1


def order_total(total: int) -> None:
    with erp_database() as database:
        database.execute("UPDATE erp.purchase_order SET total = %s", (total,))


@pytest.mark.parametrize("action", REFUSING)
@pytest.mark.usefixtures("erp")
def test_a_refusal_of_a_document_is_checked_again_on_the_data_of_now(
    action: Action,
    client: TestClient,
    readings: Readings,
    ana: Person,
    carla: Person,
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    seen = carla.case(case_id)["seen_fingerprint"]
    order_total(5000)

    assert refused(carla.approve(case_id, seen, action)) == "data_changed"

    case = carla.case(case_id)
    assert case["status"] == "waiting_review"
    assert failed(case) == {"K6": "total_above_tolerance"}

    bruno = Person(client, Role.reviewer)
    seen = bruno.case(case_id)["seen_fingerprint"]
    order_total(5900)

    assert refused(bruno.approve(case_id, seen, action)) == "data_changed"

    case = bruno.case(case_id)
    assert case["status"] == "waiting_approval"
    assert failed(case) == {}
    assert decisions() == 0
    assert denials(case_id) == ["data_changed", "data_changed"]


def test_with_the_erp_off_no_document_is_refused(
    erp: ErpServer, readings: Readings, ana: Person, carla: Person
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    seen = carla.case(case_id)["seen_fingerprint"]
    before = stored_results()
    erp.stop()

    for action in REFUSING:
        assert refused(carla.approve(case_id, seen, action)) == "erp_unavailable"

    assert status_of(case_id) == CaseStatus.waiting_approval
    assert stored_results() == before
    assert decisions() == 0
    assert denials(case_id) == ["erp_unavailable", "erp_unavailable"]


@pytest.mark.parametrize(
    ("role", "code"),
    [(Role.reviewer, "wrong_status"), (Role.administrator, "not_allowed")],
)
@pytest.mark.parametrize("action", REFUSING)
@pytest.mark.usefixtures("erp")
def test_a_role_lost_while_the_click_waits_refuses_it(
    action: Action,
    role: Role,
    code: str,
    readings: Readings,
    ana: Person,
    carla: Person,
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    change = 'UPDATE "user" SET role = :role, approval_level = NULL WHERE id = :id'

    answer = approved_after_a_change(carla, case_id, change, action, role=role.value)

    assert refused(answer) == code
    assert denials(case_id) == [code]
    assert decisions() == 0
    assert status_of(case_id) == CaseStatus.waiting_approval


@pytest.mark.parametrize("action", REFUSING)
@pytest.mark.usefixtures("erp")
def test_a_reviewer_refuses_a_case_that_the_flow_gave_up(
    action: Action, client: TestClient, readings: Readings, ana: Person
) -> None:
    case_id = readings.send(ana, reading_of("inv-12"))
    sql("UPDATE procrastinate_jobs SET attempts = 6")  # it came back too often
    run_jobs()
    bruno = Person(client, Role.reviewer)
    assert bruno.case(case_id)["status"] == "waiting_review"

    # No check ran when it was given up: they run now, and the reviewer looks again
    assert refused(bruno.approve(case_id, action=action)) == "data_changed"
    answer = bruno.approve(case_id, action=action)

    assert answer.status_code == 200, answer.text
    assert answer.json()["status"] == AFTER[action]


@pytest.mark.parametrize("action", REFUSING)
@pytest.mark.usefixtures("erp")
def test_a_reviewer_refuses_a_case_above_every_limit(
    action: Action, client: TestClient, readings: Readings, ana: Person
) -> None:
    case_id = readings.send(ana, reading_of("inv-12", total="50000.01"))
    run_jobs()
    bruno = Person(client, Role.reviewer)
    assert bruno.case(case_id)["allowed_actions"] == ["reject", "send_back"]

    answer = bruno.approve(case_id, action=action)

    assert answer.status_code == 200, answer.text
    assert answer.json()["status"] == AFTER[action]


@pytest.mark.parametrize("action", REFUSING)
@pytest.mark.usefixtures("erp")
def test_an_approver_refuses_what_they_could_not_approve(
    action: Action, readings: Readings, ana: Person, carla: Person
) -> None:
    reading = reading_of("inv-12")
    reading.fields = [field for field in reading.fields if field.name != "due_date"]
    nobody_can = passed_on(ana, readings, reading)
    assert refused(carla.approve(nobody_can)) == "not_allowed"
    assert carla.approve(nobody_can, action=action).status_code == 200

    above = passed_on(ana, readings, reading_of("inv-12", total="10000.01"))
    assert refused(carla.approve(above)) == "above_limit"
    assert carla.approve(above, action=action).status_code == 200


@pytest.mark.parametrize("action", REFUSING)
@pytest.mark.usefixtures("erp")
def test_an_approver_refuses_their_own_document(
    action: Action, readings: Readings, ana: Person
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    # Only a sender sends: this one became an approver afterwards
    change = 'UPDATE "user" SET role = :role, approval_level = 1 WHERE id = :id'
    sql(change, id=ana.id, role=Role.approver.value)
    assert refused(ana.approve(case_id)) == "own_document"

    answer = ana.approve(case_id, action=action)

    assert answer.status_code == 200, answer.text
    assert answer.json()["status"] == AFTER[action]


def graph_of(case_id: str) -> tuple[int, tuple[str, ...]]:
    """The pauses and the next steps of the graph, by its last checkpoint."""

    async def look() -> tuple[int, tuple[str, ...]]:
        config: RunnableConfig = {"configurable": {"thread_id": case_id}}
        async with AsyncPostgresSaver.from_conn_string(settings.LIBPQ_URL) as saver:
            snapshot = await flow.build(saver).aget_state(config)
        return len(snapshot.interrupts), snapshot.next

    return asyncio.run(asyncio.wait_for(look(), 60))


def jobs_of(case_id: str) -> list[str]:
    query = "SELECT status::text FROM procrastinate_jobs WHERE lock = :id ORDER BY id"
    return [status for (status,) in sql(query, id=case_id)]


@pytest.mark.parametrize(
    ("action", "job"),
    [
        (Action.reject, "queued"),
        (Action.send_back, "queued"),
        (Action.reject, "lost"),
        (Action.send_back, "lost"),
        (Action.reject, "failed"),
        (Action.send_back, "used-up"),
    ],
)
@pytest.mark.usefixtures("erp")
def test_the_graph_of_a_refused_document_ends(
    action: Action, job: str, readings: Readings, ana: Person, carla: Person
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    assert graph_of(case_id) == PAUSED
    assert carla.approve(case_id, action=action).status_code == 200
    if job == "lost":  # the server stopped before it queued the job
        sql("DELETE FROM procrastinate_jobs")
    elif job == "failed":
        sql("UPDATE procrastinate_jobs SET status = 'failed'")
    elif job == "used-up":
        sql("UPDATE procrastinate_jobs SET attempts = 6")
    if job in ("lost", "failed"):
        recover()
        assert jobs_of(case_id)[-1] == "todo"

    run_jobs()

    assert graph_of(case_id) == ENDED
    left = ["failed"] if job == "failed" else []
    assert jobs_of(case_id) == left
    recover()
    assert jobs_of(case_id) == left  # not queued again
    assert status_of(case_id) == AFTER[action]
    assert payables() == []


@pytest.mark.parametrize("job", ["queued", "lost", "failed"])
@pytest.mark.parametrize("action", REFUSING)
@pytest.mark.usefixtures("erp")
def test_a_case_refused_before_its_graph_paused_still_ends(
    action: Action,
    job: str,
    readings: Readings,
    ana: Person,
    carla: Person,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The check step is cut off after its commit: a person has the case already."""
    real = flow.check

    def cut_off(state: flow.State, *, retry_erp: bool = False) -> None:
        real(state, retry_erp=retry_erp)
        raise RuntimeError("cut off after its commit")

    monkeypatch.setattr(flow, "check", cut_off)
    case_id = readings.send(ana, reading_of("inv-12"))
    run_jobs()  # the job is to be tried again, in a moment
    monkeypatch.setattr(flow, "check", real)
    assert graph_of(case_id) == (0, ("check",))
    assert carla.approve(case_id, action=action).status_code == 200
    # The one to be tried again, and the one of the decision
    assert jobs_of(case_id) == ["todo", "todo"]
    left = ["failed"] if job == "failed" else []

    if job == "queued":  # one of the two finds the graph ended already
        sql("UPDATE procrastinate_jobs SET scheduled_at = NULL")  # not in 10 seconds
    else:
        if job == "failed":  # the first ran out of tries, the second was never queued
            sql(
                "DELETE FROM procrastinate_jobs WHERE id ="
                " (SELECT max(id) FROM procrastinate_jobs WHERE lock = :id)",
                id=case_id,
            )
            sql(
                "UPDATE procrastinate_jobs SET status = 'failed' WHERE lock = :id",
                id=case_id,
            )
        else:
            sql("DELETE FROM procrastinate_jobs")
        recover()
        assert jobs_of(case_id) == [*left, "todo"]
    run_jobs()

    assert graph_of(case_id) == ENDED
    assert jobs_of(case_id) == left  # no job failed on the ended graph
    recover()
    assert jobs_of(case_id) == left  # not queued again
    assert status_of(case_id) == AFTER[action]


def break_down(monkeypatch: pytest.MonkeyPatch, broken: str) -> None:
    """From now on a part of checking again always raises: "check", a check;
    "gather", the gathering of its data. The others run, in a decision, a query
    that the database refuses, which aborts the transaction it is in: "database"
    in the gathering; "comparison" in the comparison with what was seen;
    "not_run" in what stands for a check that raises; "storing" after the new
    results are written.
    """

    def raising(*_: object) -> NoReturn:
        raise RuntimeError("broken for good")

    def refused_query(session: Session, *_: object) -> NoReturn:
        session.connection().execute(text("SELECT 1 / 0"))
        raise AssertionError("the database refuses the query")

    async def refused_gathering(session: Session, _: WorkCase) -> NoReturn:
        refused_query(session)

    record = approving.record_checks

    def recorded_then_refused(session: Session, *results: Any) -> NoReturn:
        record(session, *results)
        session.flush()
        refused_query(session)

    if broken == "check":
        monkeypatch.setitem(BUILT, Rule.K3, raising)
    elif broken == "database":
        monkeypatch.setattr(approving, "gather", refused_gathering)
    elif broken == "comparison":
        monkeypatch.setattr(approving, "_same_as_seen", refused_query)
    elif broken == "not_run":
        monkeypatch.setitem(BUILT, Rule.K3, raising)
        monkeypatch.setattr(approving, "not_run", refused_query)
    elif broken == "storing":
        monkeypatch.setattr(approving, "record_checks", recorded_then_refused)
    else:
        monkeypatch.setattr(flow, "gather", raising)
        monkeypatch.setattr(approving, "gather", raising)


def watch_the_lock(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """Notes, each time a decision has checked again, with an error or without,
    whether its transaction still holds the lock of a decision.
    """
    real = approving._data_of_now
    held: list[bool] = []
    query = text(
        "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND objid = 1"
        " AND pid = pg_backend_pid() AND granted"
    )

    def then_look(session: Session, case: WorkCase, action: Action) -> Any:
        code = real(session, case, action)
        held.append(session.connection().execute(query).scalar_one() == 1)
        return code

    monkeypatch.setattr(approving, "_data_of_now", then_look)
    return held


@pytest.mark.parametrize("broken", ["check", "gather"])
@pytest.mark.parametrize("action", REFUSING)
@pytest.mark.usefixtures("erp")
def test_a_case_given_up_for_a_check_that_always_raises_is_refused(
    action: Action,
    broken: str,
    client: TestClient,
    readings: Readings,
    ana: Person,
    carla: Person,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    break_down(monkeypatch, broken)
    case_id = readings.send(ana, reading_of("inv-12"))
    for _ in range(6):  # the first run of its job and the five retries
        sql("UPDATE procrastinate_jobs SET scheduled_at = NULL")
        run_jobs()
    assert jobs_of(case_id) == ["failed"]
    bruno = Person(client, Role.reviewer)
    case = bruno.case(case_id)
    assert case["status"] == "waiting_review"
    assert case["allowed_actions"] == ["reject", "send_back"]
    seen = case["seen_fingerprint"]
    assert refused(carla.approve(case_id, seen)) == "wrong_status"

    if broken == "check":  # the other checks can run now: they are shown first
        assert refused(bruno.approve(case_id, seen, action)) == "data_changed"
        case = bruno.case(case_id)
        assert failed(case) == {"K3": "data_missing"}
        assert decisions() == 0
        seen = case["seen_fingerprint"]

    answer = bruno.approve(case_id, seen, action)

    assert answer.status_code == 200, answer.text
    assert answer.json()["status"] == AFTER[action]
    query = "SELECT action, reason, person_id, seen_fingerprint FROM decision"
    assert sql(query) == [(action, REASON, bruno.id, seen)]
    run_jobs()
    assert graph_of(case_id) == ENDED
    recover()
    assert jobs_of(case_id) == ["failed"]  # the old one, and no new one


@pytest.mark.parametrize("broken", ["check", "gather", "database"])
@pytest.mark.parametrize("action", REFUSING)
@pytest.mark.usefixtures("erp")
def test_what_cannot_be_checked_again_is_not_approved_but_can_be_refused(
    action: Action,
    broken: str,
    readings: Readings,
    ana: Person,
    carla: Person,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    before = stored_results()
    break_down(monkeypatch, broken)
    held = watch_the_lock(monkeypatch)

    assert refused(carla.approve(case_id)) == "not_allowed"

    assert denials(case_id) == ["not_allowed"]
    assert decisions() == 0
    assert status_of(case_id) == CaseStatus.waiting_approval
    assert stored_results() == before
    answer = carla.approve(case_id, action=action)
    assert answer.status_code == 200, answer.text
    assert answer.json()["status"] == AFTER[action]
    assert held == [True, True]


@pytest.mark.parametrize("action", REFUSING)
@pytest.mark.usefixtures("erp")
def test_a_change_that_can_still_be_seen_is_shown_before_a_refusal(
    action: Action,
    client: TestClient,
    readings: Readings,
    ana: Person,
    carla: Person,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    seen = carla.case(case_id)["seen_fingerprint"]
    break_down(monkeypatch, "check")  # K3; the others still run
    order_total(5000)

    assert refused(carla.approve(case_id, seen, action)) == "data_changed"

    case = carla.case(case_id)
    assert case["status"] == "waiting_review"
    # What cannot be run is not shown as the pass it was
    assert failed(case) == {"K3": "data_missing", "K6": "total_above_tolerance"}
    assert decisions() == 0
    bruno = Person(client, Role.reviewer)
    answer = bruno.approve(case_id, action=action)
    assert answer.status_code == 200, answer.text
    assert answer.json()["status"] == AFTER[action]


@pytest.mark.parametrize("same_person", [True, False])
@pytest.mark.usefixtures("erp")
def test_of_two_passes_at_the_same_moment_one_passes_the_case_on(
    same_person: bool, client: TestClient, readings: Readings, ana: Person
) -> None:
    case_id = for_review(ana, readings, reading_of("inv-01"))
    bruno = Person(client, Role.reviewer)
    other = bruno if same_person else Person(client, Role.reviewer)
    people = (bruno, other)
    seen = bruno.case(case_id)["seen_fingerprint"]
    action = Action.pass_to_approver

    answers = while_they_wait(
        *(partial(person.approve, case_id, seen, action) for person in people)
    )

    assert sorted(answer.status_code for answer in answers) == [200, 403]
    (winner,) = [
        person
        for person, answer in zip(people, answers, strict=True)
        if answer.status_code == 200
    ]
    # Sent again, as after a lost answer
    assert refused(winner.approve(case_id, seen, action)) == "wrong_status"
    assert denials(case_id) == ["wrong_status", "wrong_status"]
    assert sql("SELECT action, person_id FROM decision") == [(action, winner.id)]
    assert status_of(case_id) == CaseStatus.waiting_approval


@pytest.mark.usefixtures("erp")
def test_a_pass_on_from_an_old_page_saves_nothing(
    client: TestClient, readings: Readings, ana: Person
) -> None:
    case_id = for_review(ana, readings, reading_of("inv-01"))
    bruno = Person(client, Role.reviewer)
    seen = bruno.case(case_id)["seen_fingerprint"]
    sql("UPDATE extracted_field SET value = 'other' WHERE field = 'supplier_name'")
    before = stored_results()

    answer = bruno.approve(case_id, seen, Action.pass_to_approver)

    assert refused(answer) == "data_changed"
    assert denials(case_id) == ["data_changed"]
    assert decisions() == 0
    assert status_of(case_id) == CaseStatus.waiting_review
    assert stored_results() == before


@pytest.mark.usefixtures("erp")
def test_a_case_with_a_fail_is_passed_on_and_approved_once(
    client: TestClient, readings: Readings, ana: Person, carla: Person
) -> None:
    case_id = for_review(ana, readings, reading_of("inv-01"))
    bruno = Person(client, Role.reviewer)
    case = bruno.case(case_id)
    assert case["allowed_actions"] == ["reject", "send_back", "pass_to_approver"]
    seen = case["seen_fingerprint"]
    before = stored_results()

    answer = bruno.approve(case_id, seen, Action.pass_to_approver)

    assert answer.status_code == 200, answer.text
    assert answer.json()["status"] == "waiting_approval"
    run_jobs()  # the graph stays at its pause
    assert graph_of(case_id) == PAUSED
    recover()
    assert jobs_of(case_id) == []
    assert carla.case(case_id)["status"] == "waiting_approval"

    approved = carla.approve(case_id)

    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    run_jobs()
    assert carla.case(case_id)["status"] == "posted"
    assert refused(carla.approve(case_id)) == "wrong_status"
    run_jobs()
    # Due on a Thursday, so paid on that day
    assert payables() == [(f"{VALE}:812", "6195.00", "2026-12-17", "PO4471")]
    assert stored_results() == before  # passing on changes no result
    query = "SELECT action, reason, person_id FROM decision ORDER BY decided_at"
    assert sql(query) == [
        (Action.pass_to_approver, REASON, bruno.id),
        (Action.approve, None, carla.id),
    ]
    query = "SELECT seen_fingerprint FROM decision WHERE person_id = :id"
    assert sql(query, id=bruno.id) == [(seen,)]


@pytest.mark.parametrize("action", REFUSING)
@pytest.mark.usefixtures("erp")
def test_a_passed_on_case_that_is_then_refused_ends_its_graph(
    action: Action,
    client: TestClient,
    readings: Readings,
    ana: Person,
    carla: Person,
) -> None:
    case_id = for_review(ana, readings, reading_of("inv-01"))
    bruno = Person(client, Role.reviewer)
    passed = bruno.approve(case_id, action=Action.pass_to_approver)
    assert passed.status_code == 200, passed.text
    run_jobs()

    assert carla.approve(case_id, action=action).status_code == 200
    run_jobs()

    assert graph_of(case_id) == ENDED
    assert jobs_of(case_id) == []
    assert status_of(case_id) == AFTER[action]
    assert payables() == []


@pytest.mark.parametrize(
    ("total", "level", "not_passed", "not_approved"),
    [
        ("10000.00", 1, None, None),
        ("10000.01", 1, None, "above_limit"),
        ("50000.00", 2, None, None),
        ("50000.01", 2, "above_limit", None),
    ],
)
@pytest.mark.usefixtures("erp")
def test_the_limits_of_a_case_that_is_passed_on(
    total: str,
    level: int,
    not_passed: str | None,
    not_approved: str | None,
    client: TestClient,
    readings: Readings,
    ana: Person,
) -> None:
    case_id = for_review(ana, readings, reading_of("inv-12", total=total))
    bruno = Person(client, Role.reviewer)
    offered = bruno.case(case_id)["allowed_actions"]
    assert ("pass_to_approver" in offered) == (not_passed is None)

    passed = bruno.approve(case_id, action=Action.pass_to_approver)

    if not_passed:
        assert refused(passed) == not_passed
        assert denials(case_id) == [not_passed]
        assert decisions() == 0
        assert status_of(case_id) == CaseStatus.waiting_review
        return
    assert passed.status_code == 200, passed.text
    approved = Person(client, Role.approver, level=level).approve(case_id)
    if not_approved:
        assert refused(approved) == not_approved
        assert status_of(case_id) == CaseStatus.waiting_approval
    else:
        assert approved.status_code == 200, approved.text
        assert status_of(case_id) == CaseStatus.approved


@pytest.mark.usefixtures("erp")
def test_a_case_that_nobody_can_approve_is_not_passed_on(
    client: TestClient, readings: Readings, ana: Person
) -> None:
    reading = reading_of("inv-12")
    reading.fields = [field for field in reading.fields if field.name != "due_date"]
    case_id = for_review(ana, readings, reading)
    bruno = Person(client, Role.reviewer)
    assert bruno.case(case_id)["allowed_actions"] == ["reject", "send_back"]

    answer = bruno.approve(case_id, action=Action.pass_to_approver)

    assert refused(answer) == "not_allowed"
    assert denials(case_id) == ["not_allowed"]
    assert decisions() == 0
    assert status_of(case_id) == CaseStatus.waiting_review


@pytest.mark.usefixtures("erp")
def test_the_sender_does_not_approve_their_document_once_passed_on(
    client: TestClient, readings: Readings, ana: Person
) -> None:
    case_id = for_review(ana, readings, reading_of("inv-01"))
    bruno = Person(client, Role.reviewer)
    passed = bruno.approve(case_id, action=Action.pass_to_approver)
    assert passed.status_code == 200, passed.text
    # Only a sender sends: this one became an approver afterwards
    change = 'UPDATE "user" SET role = :role, approval_level = 1 WHERE id = :id'
    sql(change, id=ana.id, role=Role.approver.value)

    assert refused(ana.approve(case_id)) == "own_document"

    assert denials(case_id) == ["own_document"]
    assert decisions() == 1  # the pass
    assert status_of(case_id) == CaseStatus.waiting_approval
    assert payables() == []


@pytest.mark.parametrize("broken", ["check", "gather", "database"])
@pytest.mark.usefixtures("erp")
def test_what_cannot_be_checked_again_is_not_passed_on(
    broken: str,
    client: TestClient,
    readings: Readings,
    ana: Person,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case_id = for_review(ana, readings, reading_of("inv-01"))
    bruno = Person(client, Role.reviewer)
    before = stored_results()
    break_down(monkeypatch, broken)
    held = watch_the_lock(monkeypatch)

    answer = bruno.approve(case_id, action=Action.pass_to_approver)

    assert refused(answer) == "not_allowed"
    assert denials(case_id) == ["not_allowed"]
    assert decisions() == 0
    assert status_of(case_id) == CaseStatus.waiting_review
    assert stored_results() == before
    assert bruno.approve(case_id, action=Action.reject).status_code == 200
    assert held == [True, True]


# One decision of each kind that checks again differently
CHECKED_AGAIN = (Action.approve, Action.pass_to_approver, Action.reject)


def at_the_step_of(
    action: Action,
    client: TestClient,
    readings: Readings,
    ana: Person,
    carla: Person,
) -> tuple[str, Person, int]:
    """A case that waits for this decision, who takes it, and the total of the
    order that from now on gives the case another route.
    """
    if action == Action.approve:
        return waiting(ana, readings, reading_of("inv-12")), carla, 5000
    order_total(5000)
    case_id = for_review(ana, readings, reading_of("inv-12"))
    return case_id, Person(client, Role.reviewer), 5900


@pytest.mark.parametrize("broken", ["comparison", "not_run"])
@pytest.mark.parametrize("action", CHECKED_AGAIN)
@pytest.mark.usefixtures("erp")
def test_a_database_error_in_the_comparison_is_answered_and_recorded(
    action: Action,
    broken: str,
    client: TestClient,
    readings: Readings,
    ana: Person,
    carla: Person,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case_id, person, _ = at_the_step_of(action, client, readings, ana, carla)
    status = status_of(case_id)
    seen = person.case(case_id)["seen_fingerprint"]
    before = stored_results()
    break_down(monkeypatch, broken)
    held = watch_the_lock(monkeypatch)

    answer = person.approve(case_id, seen, action)

    assert held == [True]
    assert stored_results() == before
    if action == Action.reject:  # as when the data cannot be gathered
        assert answer.status_code == 200, answer.text
        assert status_of(case_id) == CaseStatus.rejected
        assert denials(case_id) == []
        assert decisions() == 1
    else:
        assert refused(answer) == "not_allowed"
        assert status_of(case_id) == status
        assert denials(case_id) == ["not_allowed"]
        assert decisions() == 0


@pytest.mark.parametrize("action", CHECKED_AGAIN)
@pytest.mark.usefixtures("erp")
def test_a_change_that_cannot_be_stored_lets_no_decision_pass(
    action: Action,
    client: TestClient,
    readings: Readings,
    ana: Person,
    carla: Person,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case_id, person, total = at_the_step_of(action, client, readings, ana, carla)
    status = status_of(case_id)
    seen = person.case(case_id)["seen_fingerprint"]
    before = stored_results()
    order_total(total)
    break_down(monkeypatch, "storing")
    held = watch_the_lock(monkeypatch)

    answer = person.approve(case_id, seen, action)

    assert refused(answer) == "data_changed"
    assert held == [True]
    assert denials(case_id) == ["data_changed"]
    assert decisions() == 0
    assert stored_results() == before
    assert status_of(case_id) == status
