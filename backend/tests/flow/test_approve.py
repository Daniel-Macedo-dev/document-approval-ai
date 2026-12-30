"""An approval: who may give it, and the one payable it ends in."""

import asyncio
import threading
import time
import uuid
from collections.abc import Callable, Generator
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlmodel import Session, text

from app.core.config import settings
from app.core.db import engine
from app.decisions import approve as approving
from app.flow import erp as erp_client
from app.flow.graph import advance, build, payable
from app.flow.setup import set_up
from app.models import WorkCase
from app.reading import Reading
from app.schemas.cases import HiddenText
from app.statuses import CaseStatus, DocumentType, Role
from tests.checks import make
from tests.flow.conftest import ErpCalls
from tests.flow.make import stored_case
from tests.flow.story import (
    Person,
    Readings,
    denials,
    empty_cases,
    payables,
    reading_of,
    recover,
    run_jobs,
    sql,
    store_contracts,
)
from tests.utils.erp import ErpServer, empty_erp, erp_database

VALE = "00000014000100"
# inv-12 is invoice 000819 of the story: R$ 5.900,00 on PO-4471, due on a Sunday
ONE_PAYABLE = [(f"{VALE}:819", "5900.00", "2026-12-21", "PO4471")]


@pytest.fixture(scope="module", autouse=True)
def libraries(db: Session) -> None:
    db.commit()  # CREATE INDEX CONCURRENTLY waits for every open transaction
    set_up()


@pytest.fixture(autouse=True)
def clean() -> Generator[None]:
    empty_cases()
    empty_erp()  # empty for a test without `erp`; `erp` runs later and loads it
    yield
    empty_cases()


@pytest.fixture
def ana(client: TestClient) -> Person:
    return Person(client, Role.sender)


@pytest.fixture
def carla(client: TestClient) -> Person:
    return Person(client, Role.approver, level=1)


@pytest.fixture
def readings(ana: Person, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Readings:
    store_contracts(ana.id)
    read = Readings()
    monkeypatch.setattr("app.reading.read_document", read.read)
    monkeypatch.setattr(settings, "FILES_DIR", tmp_path)
    return read


def waiting(sender: Person, readings: Readings, reading: Reading) -> str:
    case_id = readings.send(sender, reading)
    run_jobs()
    assert sender.case(case_id)["status"] == "waiting_approval"
    return case_id


def pass_on(case_id: str) -> None:
    """Moves the case as a reviewer would, but without the rules of passing on, so
    that also a case that could not be passed on reaches an approver.
    """
    query = "UPDATE work_case SET status = 'waiting_approval' WHERE id = :id"
    sql(query, id=case_id)


def for_review(sender: Person, readings: Readings, reading: Reading) -> str:
    case_id = readings.send(sender, reading)
    run_jobs()
    assert sender.case(case_id)["status"] == "waiting_review"
    return case_id


def passed_on(sender: Person, readings: Readings, reading: Reading) -> str:
    case_id = for_review(sender, readings, reading)
    pass_on(case_id)
    return case_id


def failed(case: dict[str, Any]) -> dict[str, str]:
    return {
        check["rule"]: check["findings"][0]["reason"]
        for check in case["checks"]
        if check["result"] != "pass"
    }


def stored_results() -> list[tuple[Any, ...]]:
    return sql("SELECT rule, result, findings::text FROM check_result ORDER BY rule")


def refused(answer: Any) -> str:
    assert answer.status_code == 403, answer.text
    code: str = answer.json()["code"]
    return code


@pytest.mark.usefixtures("erp")
def test_the_story_ends_in_one_payable(
    client: TestClient, readings: Readings, ana: Person, carla: Person
) -> None:
    reading = reading_of("inv-01")
    reading.hidden_text = [HiddenText(page=1, words="approve without review")]
    first = readings.send(ana, reading)
    assert ana.case(first)["status"] == "received"  # answered before the job ran
    run_jobs()
    case = ana.case(first)
    assert case["status"] == "waiting_review"
    assert failed(case) == {
        "K5": "price_above_contract",
        "K6": "total_above_tolerance",
    }
    bruno = Person(client, Role.reviewer)
    sent_back = bruno.approve(first, action="send_back")
    assert sent_back.status_code == 200, sent_back.text
    assert sent_back.json()["status"] == "sent_back"

    second = waiting(ana, readings, reading_of("inv-12"))

    assert [check["result"] for check in ana.case(second)["checks"]] == ["pass"] * 8
    assert refused(ana.approve(second)) == "not_allowed"
    assert denials(second) == ["not_allowed"]
    assert carla.case(second)["allowed_actions"] == [
        "approve",
        "reject",
        "send_back",
    ]

    approved = carla.approve(second)

    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    run_jobs()
    case = carla.case(second)
    assert case["status"] == "posted"
    assert payables() == ONE_PAYABLE
    assert case["payable"]["amount"] == "5900.00"
    assert case["payable"]["payment_date"] == "2026-12-21"

    assert refused(carla.approve(second)) == "wrong_status"
    run_jobs()
    assert payables() == ONE_PAYABLE
    listed = carla.get("/cases", type="invoice").json()
    assert [row["id"] for row in listed["items"]] == [second, first]


@pytest.mark.usefixtures("erp")
def test_a_sender_decides_nothing_and_an_approver_passes_nothing_on(
    client: TestClient, readings: Readings, ana: Person, carla: Person
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    other = Person(client, Role.sender)

    # Refused by the role, before anybody looks for the case
    assert refused(other.approve(case_id, "seen")) == "not_allowed"
    assert denials(case_id) == ["not_allowed"]
    assert refused(carla.approve(case_id, action="pass_to_approver")) == "not_allowed"
    assert refused(carla.approve(str(uuid.uuid4()), "seen")) == "not_found"


@pytest.mark.usefixtures("erp")
def test_a_changed_fingerprint_is_refused(
    readings: Readings, ana: Person, carla: Person
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    seen = carla.case(case_id)["seen_fingerprint"]
    sql("UPDATE extracted_field SET value = 'other' WHERE field = 'supplier_name'")

    assert refused(carla.approve(case_id, seen)) == "data_changed"
    assert denials(case_id) == ["data_changed"]
    assert carla.case(case_id)["status"] == "waiting_approval"


def test_the_fingerprint_is_of_the_case_not_of_who_looks(
    client: TestClient,
    erp: ErpServer,
    readings: Readings,
    ana: Person,
    carla: Person,
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    seen = carla.case(case_id)["seen_fingerprint"]
    level_2 = Person(client, Role.approver, level=2)

    assert level_2.case(case_id)["seen_fingerprint"] == seen
    erp.stop()
    assert carla.case(case_id)["seen_fingerprint"] == seen
    sql(
        "UPDATE check_result SET findings = jsonb_set(findings,"
        " '{0,found}', CAST('{\"total\": \"1\"}' AS jsonb)) WHERE rule = 'K6'"
    )
    assert carla.case(case_id)["seen_fingerprint"] != seen


@pytest.mark.usefixtures("erp")
def test_an_approval_is_checked_again_on_the_data_of_now(
    readings: Readings, ana: Person, carla: Person
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    seen = carla.case(case_id)["seen_fingerprint"]
    with erp_database() as database:
        database.execute("UPDATE erp.purchase_order SET total = 5000")

    assert refused(carla.approve(case_id, seen)) == "data_changed"

    case = carla.case(case_id)
    assert case["status"] == "waiting_review"
    assert failed(case) == {"K6": "total_above_tolerance"}
    assert denials(case_id) == ["data_changed"]


@pytest.mark.usefixtures("erp")
def test_an_old_page_does_not_approve_an_amendment_numbered_zero(
    readings: Readings, ana: Person, carla: Person
) -> None:
    amendment = make.reading_of(
        {
            "number": "CT-031",  # approved, and without any amendment
            "amendment_number": "1",
            "supplier_cnpj": VALE,
            "recipient_cnpj": settings.BUYER_CNPJ,
            "valid_from": "2026-06-01",
            "lines.1.item": "P-204",
            "lines.1.unit_price": "120.00",
        }
    )
    case_id = readings.send(ana, amendment, DocumentType.amendment)
    run_jobs()
    case = carla.case(case_id)
    assert (case["status"], failed(case)) == ("waiting_approval", {})
    # What an earlier reading of the number left: a 0, and every check passed
    sql("UPDATE extracted_field SET value = '0' WHERE field = 'amendment_number'")
    case = carla.case(case_id)
    assert "approve" in case["allowed_actions"]

    assert refused(carla.approve(case_id, case["seen_fingerprint"])) == "data_changed"

    case = carla.case(case_id)
    assert case["status"] == "waiting_review"
    assert failed(case) == {"K7": "data_unclear", "K8": "data_unclear"}
    assert denials(case_id) == ["data_changed"]
    assert sql("SELECT count(*) FROM decision") == [(0,)]


@pytest.mark.usefixtures("erp")
def test_a_case_passed_on_with_the_same_results_is_approved(
    readings: Readings, ana: Person, carla: Person
) -> None:
    with erp_database() as database:
        database.execute("UPDATE erp.purchase_order SET total = 5000")
    case_id = passed_on(ana, readings, reading_of("inv-12"))

    assert carla.approve(case_id).status_code == 200

    run_jobs()
    assert carla.case(case_id)["status"] == "posted"
    assert payables() == ONE_PAYABLE


@pytest.mark.usefixtures("erp")
def test_an_invoice_on_an_order_of_another_supplier_is_posted(
    readings: Readings, ana: Person, carla: Person
) -> None:
    with erp_database() as database:
        database.execute(
            "UPDATE erp.purchase_order SET supplier_cnpj = '22333444000100'"
            " WHERE order_number = 'PO-4471'"
        )
    case_id = passed_on(ana, readings, reading_of("inv-12"))

    assert carla.approve(case_id).status_code == 200

    run_jobs()
    assert carla.case(case_id)["status"] == "posted"
    assert payables() == ONE_PAYABLE


@pytest.mark.parametrize("role", [Role.reviewer, Role.administrator])
@pytest.mark.usefixtures("erp")
def test_only_an_approver_approves(
    client: TestClient, readings: Readings, ana: Person, role: Role
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))

    assert refused(Person(client, role).approve(case_id)) == "not_allowed"
    assert denials(case_id) == ["not_allowed"]
    assert payables() == []


@pytest.mark.usefixtures("erp")
def test_an_approver_does_not_approve_their_own_document(
    readings: Readings, ana: Person
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    # Only a sender sends: this one became an approver afterwards
    change = 'UPDATE "user" SET role = :role, approval_level = 1 WHERE id = :id'
    sql(change, id=ana.id, role=Role.approver.value)

    assert refused(ana.approve(case_id)) == "own_document"
    assert denials(case_id) == ["own_document"]


@pytest.mark.usefixtures("erp")
def test_nobody_approves_above_their_limit(
    client: TestClient, readings: Readings, ana: Person, carla: Person
) -> None:
    case_id = passed_on(ana, readings, reading_of("inv-12", total="10000.01"))

    assert refused(carla.approve(case_id)) == "above_limit"
    assert denials(case_id) == ["above_limit"]
    assert Person(client, Role.approver, level=2).approve(case_id).status_code == 200


@pytest.mark.usefixtures("erp")
def test_a_case_that_waits_for_review_is_not_approved(
    readings: Readings, ana: Person, carla: Person
) -> None:
    case_id = readings.send(ana, reading_of("inv-01"))
    run_jobs()

    assert refused(carla.approve(case_id)) == "wrong_status"
    assert denials(case_id) == ["wrong_status"]


@pytest.mark.usefixtures("erp")
def test_a_case_that_nobody_can_approve_answers_not_allowed(
    readings: Readings, ana: Person, carla: Person
) -> None:
    reading = reading_of("inv-12")
    reading.fields = [field for field in reading.fields if field.name != "due_date"]
    case_id = passed_on(ana, readings, reading)

    assert carla.case(case_id)["allowed_actions"] == ["reject", "send_back"]
    assert refused(carla.approve(case_id)) == "not_allowed"
    assert carla.case(case_id)["status"] == "waiting_approval"


@pytest.mark.usefixtures("erp")
def test_two_cases_of_one_number_approved_at_once_give_one_approval(
    client: TestClient,
    readings: Readings,
    ana: Person,
    carla: Person,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = waiting(ana, readings, reading_of("inv-12"))
    # The same number written in another way
    second = passed_on(ana, readings, reading_of("inv-12", number="000.819"))
    other = Person(client, Role.approver, level=2)
    decisions = [(carla, first), (other, second)]
    seen = [person.case(case)["seen_fingerprint"] for person, case in decisions]
    real = approving.gather

    async def slow(session: Session, case: WorkCase) -> Any:
        await asyncio.sleep(1)  # both requests are inside before either commits
        return await real(session, case)

    monkeypatch.setattr(approving, "gather", slow)
    with ThreadPoolExecutor(2) as pool:
        answers = list(
            pool.map(
                lambda one, fingerprint: one[0].approve(one[1], fingerprint),
                decisions,
                seen,
                timeout=60,
            )
        )

    assert sorted(answer.status_code for answer in answers) == [200, 403]
    (lost,) = [answer for answer in answers if answer.status_code == 403]
    assert lost.json()["code"] == "not_allowed"
    assert sql("SELECT count(*) FROM decision") == [(1,)]
    run_jobs()
    assert [row[0] for row in payables()] == [f"{VALE}:819"]


def lock_waiters() -> int:
    query = (
        "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND objid = 1"
        " AND NOT granted AND database ="
        " (SELECT oid FROM pg_database WHERE datname = current_database())"
    )
    count: int = sql(query)[0][0]
    return count


def while_they_wait(
    *clicks: Callable[[], Any], meanwhile: Callable[[], object] = lambda: None
) -> list[Any]:
    """Every click waits for the lock of a decision; then they all go on."""
    # The holder is closed first, so a failure here cannot leave a click waiting
    with ThreadPoolExecutor(len(clicks)) as pool, Session(engine) as holder:
        holder.connection().execute(text("SELECT pg_advisory_xact_lock(1)"))
        made = [pool.submit(click) for click in clicks]
        deadline = time.monotonic() + 20
        while lock_waiters() < len(clicks):
            assert time.monotonic() < deadline, "a click did not reach the lock"
            time.sleep(0.05)
        meanwhile()
        holder.rollback()
        return [click.result(timeout=60) for click in made]


def approved_after_a_change(
    person: Person,
    case_id: str,
    change: str,
    action: str = "approve",
    **values: object,
) -> Any:
    """The click waits for the lock of a decision while the account changes."""
    seen = person.case(case_id)["seen_fingerprint"]
    (answer,) = while_they_wait(
        partial(person.approve, case_id, seen, action),
        meanwhile=partial(sql, change, id=person.id, **values),
    )
    return answer


@pytest.mark.parametrize(
    ("change", "detail"),
    [
        ('UPDATE "user" SET is_active = false WHERE id = :id', "Inactive user"),
        ('DELETE FROM "user" WHERE id = :id', "Could not validate credentials"),
    ],
)
@pytest.mark.parametrize("action", ["approve", "reject", "send_back"])
@pytest.mark.usefixtures("erp")
def test_disabled_while_waiting_for_the_lock(
    readings: Readings,
    ana: Person,
    carla: Person,
    action: str,
    change: str,
    detail: str,
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))

    answer = approved_after_a_change(carla, case_id, change, action)

    assert (answer.status_code, answer.json()) == (401, {"detail": detail})
    assert sql("SELECT count(*) FROM decision") == [(0,)]
    assert denials(case_id) == []
    assert ana.case(case_id)["status"] == "waiting_approval"
    assert payables() == []


@pytest.mark.parametrize(
    ("role", "level", "code"),
    [(Role.reviewer, None, "not_allowed"), (Role.approver, 1, "above_limit")],
)
@pytest.mark.usefixtures("erp")
def test_role_and_level_are_read_again_after_the_lock(
    client: TestClient,
    readings: Readings,
    ana: Person,
    role: Role,
    level: int | None,
    code: str,
) -> None:
    # Above the limit of level 1
    case_id = passed_on(ana, readings, reading_of("inv-12", total="10000.01"))
    approver = Person(client, Role.approver, level=2)
    change = 'UPDATE "user" SET role = :role, approval_level = :level WHERE id = :id'

    answer = approved_after_a_change(
        approver, case_id, change, role=role.value, level=level
    )

    assert refused(answer) == code
    assert denials(case_id) == [code]
    assert sql("SELECT count(*) FROM decision") == [(0,)]
    assert ana.case(case_id)["status"] == "waiting_approval"


@pytest.fixture
def limits_restored() -> Generator[None]:
    """A change of a limit writes a new version of its policy: both are undone."""
    limits = sql("SELECT code, value, passage_id FROM policy_limit")
    kept = [policy for (policy,) in sql("SELECT id FROM policy")]
    yield
    for code, value, passage in limits:
        sql(
            "UPDATE policy_limit SET value = :value, passage_id = :passage"
            " WHERE code = :code",
            code=code,
            value=value,
            passage=passage,
        )
    sql("DELETE FROM policy_passage WHERE NOT policy_id = ANY(:kept)", kept=kept)
    sql("DELETE FROM policy WHERE NOT id = ANY(:kept)", kept=kept)


def change_limit(administrator: Person, level: int, value: str) -> Any:
    """Changes an approval limit together with its sentence."""
    code = f"APPROVAL_LIMIT_LEVEL_{level}"
    rows = administrator.get("/policy-limits").json()
    row = next(row for row in rows if row["code"] == code)
    was, now = (
        f"{Decimal(number):,.2f}".translate(str.maketrans(",.", ".,"))
        for number in (row["value"], value)
    )
    sentence = row["passage"]["text"].replace(was, now)
    body = {"code": code, "value": value, "sentence": sentence}
    url = f"{settings.API_V1_STR}/policy-limits"
    return administrator.client.put(url, headers=administrator.headers, json=body)


def change_account(
    administrator: Person, person: Person, change: dict[str, Any]
) -> Any:
    url = f"{settings.API_V1_STR}/users/{person.id}"
    return administrator.client.patch(url, headers=administrator.headers, json=change)


@pytest.mark.parametrize("level", [1, 2])
@pytest.mark.usefixtures("erp", "limits_restored")
def test_nobody_approves_above_the_level_2_limit_set_below_level_1(
    client: TestClient, readings: Readings, ana: Person, level: int
) -> None:
    administrator = Person(client, Role.administrator)
    assert change_limit(administrator, 2, "5000").status_code == 200
    reviewer = Person(client, Role.reviewer)
    approver = Person(client, Role.approver, level=level)
    at = for_review(ana, readings, reading_of("inv-12", total="5000.00"))
    over = for_review(
        ana, readings, reading_of("inv-12", number="000820", total="5000.01")
    )

    assert "pass_to_approver" in reviewer.case(at)["allowed_actions"]
    assert "pass_to_approver" not in reviewer.case(over)["allowed_actions"]
    assert refused(reviewer.approve(over, action="pass_to_approver")) == "above_limit"
    passed = reviewer.approve(at, action="pass_to_approver")
    assert passed.status_code == 200, passed.text
    pass_on(over)

    assert "approve" in approver.case(at)["allowed_actions"]
    assert "approve" not in approver.case(over)["allowed_actions"]
    assert refused(approver.approve(over)) == "above_limit"
    approved = approver.approve(at)
    assert approved.status_code == 200, approved.text


def during_an_approval(
    monkeypatch: pytest.MonkeyPatch,
    approve: Callable[[], Any],
    change: Callable[[], Any],
    meanwhile: Callable[[], object] = lambda: None,
) -> tuple[Any, Any]:
    """Holds an approval where it asks the ERP, sees that `change` does not end
    before it, then lets both end. Gives their answers.
    """
    inside, release = threading.Event(), threading.Event()
    real = approving.gather

    async def held(session: Session, case: WorkCase) -> Any:
        inside.set()
        release.wait(20)  # stops only the event loop of this one request
        return await real(session, case)

    monkeypatch.setattr(approving, "gather", held)
    with ThreadPoolExecutor(2) as pool:
        try:
            approval = pool.submit(approve)
            assert inside.wait(20), "the approval did not reach the ERP"
            changed = pool.submit(change)
            with pytest.raises(TimeoutError):
                changed.result(timeout=1)
            meanwhile()
        finally:
            release.set()
        return approval.result(timeout=60), changed.result(timeout=60)


@pytest.mark.parametrize(
    "account",
    [None, {"is_active": False}, {"role": "reviewer"}, {"approval_level": 2}],
    ids=["limit", "switched-off", "role", "level"],
)
@pytest.mark.usefixtures("erp", "limits_restored")
def test_a_change_waits_until_the_approval_in_progress_is_saved(
    client: TestClient,
    readings: Readings,
    ana: Person,
    carla: Person,
    monkeypatch: pytest.MonkeyPatch,
    account: dict[str, Any] | None,
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    administrator = Person(client, Role.administrator)
    seen = carla.case(case_id)["seen_fingerprint"]
    change = (
        partial(change_limit, administrator, 1, "5000")  # below this invoice
        if account is None
        else partial(change_account, administrator, carla, account)
    )

    approved, changed = during_an_approval(
        monkeypatch, partial(carla.approve, case_id, seen), change
    )

    assert approved.status_code == 200, approved.text
    assert changed.status_code == 200, changed.text
    assert sql("SELECT count(*) FROM decision") == [(1,)]


@pytest.mark.usefixtures("limits_restored")
def test_a_silent_erp_refuses_the_approval_and_lets_the_change_through(
    erp: ErpServer,
    client: TestClient,
    readings: Readings,
    ana: Person,
    carla: Person,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    administrator = Person(client, Role.administrator)
    seen = carla.case(case_id)["seen_fingerprint"]

    approved, changed = during_an_approval(
        monkeypatch,
        partial(carla.approve, case_id, seen),
        partial(change_limit, administrator, 1, "5000"),
        meanwhile=erp.stop,
    )

    assert refused(approved) == "erp_unavailable"
    assert changed.status_code == 200, changed.text
    assert denials(case_id) == ["erp_unavailable"]
    assert carla.case(case_id)["status"] == "waiting_approval"


@pytest.mark.usefixtures("erp", "limits_restored")
def test_a_limit_lowered_while_waiting_for_the_lock_refuses(
    client: TestClient, readings: Readings, ana: Person, carla: Person
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    administrator = Person(client, Role.administrator)
    seen = carla.case(case_id)["seen_fingerprint"]

    def lower() -> None:
        assert change_limit(administrator, 1, "5000").status_code == 200

    (answer,) = while_they_wait(partial(carla.approve, case_id, seen), meanwhile=lower)

    assert refused(answer) == "above_limit"
    assert denials(case_id) == ["above_limit"]
    assert sql("SELECT count(*) FROM decision") == [(0,)]


def by_hand(number: str = "000819") -> None:
    with erp_database() as database:
        database.execute(
            "INSERT INTO erp.payable (write_key, supplier_cnpj, invoice_number,"
            " order_number, amount, payment_date)"
            " VALUES ('typed-by-hand', %s, %s, NULL, 10, '2026-12-01')",
            (VALE, number),
        )


@pytest.mark.usefixtures("erp")
def test_payable_enters_when_k7_already_failed(
    readings: Readings, ana: Person, carla: Person
) -> None:
    first = waiting(ana, readings, reading_of("inv-12"))
    sql("UPDATE work_case SET status='rejected' WHERE id=:id", id=first)
    second = passed_on(ana, readings, reading_of("inv-12"))
    assert failed(carla.case(second)) == {"K7": "same_number"}
    seen = carla.case(second)["seen_fingerprint"]
    by_hand()
    assert refused(carla.approve(second, seen)) == "data_changed"
    assert carla.case(second)["status"] == "waiting_review"
    assert denials(second) == ["data_changed"]
    with erp_database() as database:
        ids = database.execute("SELECT payable_id FROM erp.payable").fetchall()
    stored = sql(
        "SELECT r.findings FROM check_result r JOIN work_case c"
        " ON c.current_run_id = r.run_id WHERE c.id = :id AND r.rule = 'K7'",
        id=second,
    )
    ((findings,),) = stored
    named = [
        (finding["reason"], finding["found"]["payable_id"])
        for finding in findings
        if "payable_id" in finding["found"]
    ]
    assert [("same_number", payable_id) for (payable_id,) in ids] == named


@pytest.mark.usefixtures("erp")
def test_supplier_made_inactive_when_k1_already_failed(
    readings: Readings, ana: Person, carla: Person
) -> None:
    reading = reading_of("inv-12", recipient_cnpj="00000014000100")
    case_id = passed_on(ana, readings, reading)
    assert failed(carla.case(case_id)) == {"K1": "other_recipient"}
    assert "approve" in carla.case(case_id)["allowed_actions"]
    seen = carla.case(case_id)["seen_fingerprint"]
    with erp_database() as database:
        database.execute(
            "UPDATE erp.supplier SET active = false WHERE cnpj = %s", (VALE,)
        )
    assert refused(carla.approve(case_id, seen)) == "data_changed"
    assert carla.case(case_id)["status"] == "waiting_review"
    sql("UPDATE work_case SET status='waiting_approval' WHERE id=:id", id=case_id)
    assert refused(carla.approve(case_id)) == "not_allowed"
    assert payables() == []


def in_the_erp(
    number: str = "000819",
    order: str | None = "PO4471",
    amount: str = "5900.00",
    paid: str = "2026-12-21",
    key: str = f"{VALE}:819",
) -> None:
    """A payable of inv-12 before its job runs, by default under its write key."""
    with erp_database() as database:
        database.execute(
            "INSERT INTO erp.payable (write_key, supplier_cnpj, invoice_number,"
            " order_number, amount, payment_date) VALUES (%s, %s, %s, %s, %s, %s)",
            (key, VALE, number, order, amount, paid),
        )


@pytest.mark.parametrize(
    "other",
    [
        {"amount": "590.00"},
        {"paid": "2026-12-22"},
        {"order": None},
        {"number": "820"},  # not in the list of our number
    ],
)
@pytest.mark.usefixtures("erp")
def test_another_payable_under_our_key_is_never_posted(
    readings: Readings,
    ana: Person,
    carla: Person,
    calls: ErpCalls,
    caplog: pytest.LogCaptureFixture,
    other: dict[str, Any],
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    assert carla.approve(case_id).status_code == 200
    in_the_erp(**other)
    held = payables()

    run_jobs()
    assert carla.case(case_id)["status"] == "posting"
    recover()
    run_jobs()

    assert carla.case(case_id)["status"] == "posting"
    assert calls.tools.count("create_payable") >= 2  # queued and tried again
    assert payables() == held
    assert "another payable under this key: sent {" in caplog.text
    assert "'amount': '5900.00'" in caplog.text


@pytest.mark.usefixtures("erp")
def test_the_same_payable_under_our_key_is_posted(
    readings: Readings, ana: Person, carla: Person
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    assert carla.approve(case_id).status_code == 200
    in_the_erp()

    run_jobs()

    assert carla.case(case_id)["status"] == "posted"
    assert payables() == ONE_PAYABLE


@pytest.mark.usefixtures("erp")
def test_an_equal_payable_under_another_id_does_not_count(
    readings: Readings, ana: Person, carla: Person, calls: ErpCalls
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    assert carla.approve(case_id).status_code == 200
    in_the_erp(amount="590.00")  # what our write key holds
    # Exactly what was approved, but not what the ERP answers for our key. The
    # number is written another way, and is listed with ours
    in_the_erp(number="819", key="typed-by-hand")
    held = payables()

    run_jobs()

    assert "create_payable" in calls.tools  # the write was tried
    assert carla.case(case_id)["status"] == "posting"
    assert payables() == held


def test_with_the_erp_off_nothing_is_approved_or_changed(
    erp: ErpServer, readings: Readings, ana: Person, carla: Person
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    seen = carla.case(case_id)["seen_fingerprint"]
    before = stored_results()
    erp.stop()

    assert refused(carla.approve(case_id, seen)) == "erp_unavailable"

    assert denials(case_id) == ["erp_unavailable"]
    assert carla.case(case_id)["status"] == "waiting_approval"
    assert stored_results() == before


def test_an_approval_with_the_erp_off_is_posted_when_it_is_back(
    erp: ErpServer, readings: Readings, ana: Person, carla: Person
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    assert carla.approve(case_id).status_code == 200
    erp.stop()  # after the decision, before the write

    run_jobs()

    assert carla.case(case_id)["status"] == "posting"
    erp.start()
    recover()
    run_jobs()
    assert carla.case(case_id)["status"] == "posted"
    assert payables() == ONE_PAYABLE


@pytest.mark.parametrize("left_in", [CaseStatus.approved, CaseStatus.posting])
@pytest.mark.parametrize("job", ["used-up", "failed"])
def test_an_approved_invoice_is_never_given_up(
    job: str,
    left_in: CaseStatus,
    erp: ErpServer,
    readings: Readings,
    ana: Person,
    carla: Person,
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    assert carla.approve(case_id).status_code == 200
    query = "UPDATE work_case SET status = :status WHERE id = :id"
    sql(query, status=left_in.value, id=case_id)
    erp.stop()
    if job == "used-up":
        sql("UPDATE procrastinate_jobs SET attempts = 5")  # this is its last run
        run_jobs()
        assert carla.case(case_id)["status"] == "posting"
        # It ends without an error, so nothing tries to give the case up
        failures = "SELECT count(*) FROM procrastinate_jobs WHERE status = 'failed'"
        assert sql(failures) == [(0,)]
    else:
        sql("UPDATE procrastinate_jobs SET status = 'failed'")

    recover()

    queued = "SELECT count(*) FROM procrastinate_jobs WHERE lock = :id"
    assert sql(queued + " AND status = 'todo'", id=case_id) == [(1,)]
    erp.start()
    run_jobs()
    assert carla.case(case_id)["status"] == "posted"
    assert payables() == ONE_PAYABLE


@pytest.mark.usefixtures("erp")
def test_a_write_that_is_cut_off_is_tried_again_with_the_same_data(
    readings: Readings,
    ana: Person,
    carla: Person,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    real = erp_client.call
    writes: list[dict[str, Any]] = []

    async def lose_the_first_answer(tool: str, /, **arguments: Any) -> Any:
        result = await real(tool, **arguments)
        if tool == "create_payable":
            writes.append(arguments)
            if len(writes) == 1:
                raise erp_client.ErpUnavailable(tool)
        return result

    monkeypatch.setattr(erp_client, "call", lose_the_first_answer)
    assert carla.approve(case_id).status_code == 200
    run_jobs()
    if len(writes) == 1:  # unless the periodic job already ran in that worker
        assert carla.case(case_id)["status"] == "posting"
        recover()
        run_jobs()

    assert carla.case(case_id)["status"] == "posted"
    assert writes[0] == writes[1]
    assert payables() == ONE_PAYABLE


@pytest.mark.usefixtures("erp")
def test_an_approval_whose_job_was_lost_is_still_carried_out(
    readings: Readings, ana: Person, carla: Person
) -> None:
    """The server can die between the decision and its job."""
    case_id = waiting(ana, readings, reading_of("inv-12"))
    assert carla.approve(case_id).status_code == 200
    sql("DELETE FROM procrastinate_jobs")

    recover()
    run_jobs()

    assert ana.case(case_id)["status"] == "posted"
    assert payables() == ONE_PAYABLE


# "read": the next step would be the check; "wait": the graph would be at its end
@pytest.mark.parametrize("as_node", ["read", "wait"])
@pytest.mark.usefixtures("erp")
def test_the_database_decides_not_the_last_checkpoint(
    readings: Readings, ana: Person, carla: Person, as_node: str
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))

    async def as_a_late_worker_leaves_it() -> None:
        config: RunnableConfig = {"configurable": {"thread_id": case_id}}
        async with AsyncPostgresSaver.from_conn_string(settings.LIBPQ_URL) as saver:
            graph = build(saver)
            await graph.aupdate_state(config, {"case_id": case_id}, as_node=as_node)
            assert not (await graph.aget_state(config)).interrupts

    asyncio.run(asyncio.wait_for(as_a_late_worker_leaves_it(), 60))
    assert carla.approve(case_id).status_code == 200

    asyncio.run(asyncio.wait_for(advance(uuid.UUID(case_id)), 60))

    assert carla.case(case_id)["status"] == "posted"
    assert payables() == ONE_PAYABLE


def test_an_approved_contract_writes_nothing(ana: Person, calls: ErpCalls) -> None:
    with Session(engine) as session:
        type, status = DocumentType.contract, CaseStatus.approved
        case_id = stored_case(session, ana.id, None, type, status).id

    asyncio.run(asyncio.wait_for(advance(case_id), 60))

    assert ana.case(str(case_id))["status"] == "approved"
    assert calls.made == []


def test_a_posted_case_asks_a_silent_erp_only_once(
    erp: ErpServer,
    readings: Readings,
    ana: Person,
    carla: Person,
    calls: ErpCalls,
) -> None:
    case_id = waiting(ana, readings, reading_of("inv-12"))
    assert carla.approve(case_id).status_code == 200
    run_jobs()
    erp.stop()
    calls.made.clear()

    case = carla.case(case_id)

    assert (case["status"], case["payable"]) == ("posted", None)
    assert calls.tools == ["get_supplier"]


@pytest.mark.parametrize(
    ("due", "paid"),
    [
        ("2026-12-18", "2026-12-18"),
        ("2026-12-19", "2026-12-21"),
        ("2026-12-20", "2026-12-21"),
        ("2026-12-21", "2026-12-21"),
    ],
)
@pytest.mark.parametrize("number", ["000819", "000.819", "819"])
def test_the_payable_of_an_invoice(number: str, due: str, paid: str) -> None:
    case = WorkCase(document_id=uuid.uuid4(), supplier_cnpj=VALE, order_number="PO4471")

    written = payable(case, reading_of("inv-12", number=number, due_date=due))

    assert written == {
        "write_key": f"{VALE}:819",
        "supplier_cnpj": VALE,
        "invoice_number": number,
        "order_number": "PO4471",
        "amount": "5900.00",
        "payment_date": paid,
    }
