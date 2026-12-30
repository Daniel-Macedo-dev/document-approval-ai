"""`bash scripts/check.sh flow`: workers that are killed in the middle.

Not collected with the other tests: it needs the ERP container and takes minutes.
"""

import os
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core.config import settings
from app.statuses import DocumentType, Role
from tests.data import dataset
from tests.flow.story import (
    Person,
    a_pdf,
    denials,
    empty_cases,
    payables,
    recover,
    sql,
    store_contracts,
)
from tests.flow.test_setup import state
from tests.utils.erp import erp_database
from tests.utils.scratch import APPLICATION, application_url

BACKEND = Path(__file__).parents[2]
# A killed worker is noticed after 30 s, and the periodic job runs every 10 s
WAIT_SECONDS = 120


def wait_until(done: Callable[[], bool], what: str) -> None:
    deadline = time.monotonic() + WAIT_SECONDS
    while not done():
        assert time.monotonic() < deadline, f"still waiting for {what}"
        time.sleep(0.5)


class Workers:
    def __init__(self, marks: Path) -> None:
        self.marks = marks
        self.running: list[subprocess.Popen[bytes]] = []

    def start(self, **env: str) -> subprocess.Popen[bytes]:
        # The worker logs in as in Compose; the test's own statements as the owner
        url = application_url(str(settings.DATABASE_URL))
        worker = subprocess.Popen(
            [sys.executable, "-m", "tests.kill.worker"],
            cwd=BACKEND,
            env={**os.environ, "DATABASE_URL": url, "MARKS": str(self.marks), **env},
        )
        self.running.append(worker)
        return worker

    def reached(self, point: str) -> int:
        lines = self.marks.read_text().split() if self.marks.exists() else []
        return lines.count(point)

    def kill(self, worker: subprocess.Popen[bytes]) -> None:
        assert worker.poll() is None, "the worker ended by itself"
        worker.kill()  # SIGKILL
        assert worker.wait(timeout=10) == -9
        self.running.remove(worker)


@pytest.fixture(scope="module", autouse=True)
def erp_answers() -> None:
    def listening() -> bool:
        try:
            socket.create_connection(("erp", 8000), timeout=1).close()
        except OSError:
            return False
        return True

    wait_until(listening, "the ERP server")


@pytest.fixture
def workers(tmp_path: Path) -> Generator[Workers]:
    started = Workers(tmp_path / "marks")
    yield started
    for worker in started.running:
        worker.kill()
        worker.wait(timeout=10)
    empty_cases()
    with erp_database() as database:
        database.execute("TRUNCATE erp.payable")


@pytest.fixture
def ana(client: TestClient) -> Person:
    person = Person(client, Role.sender)
    store_contracts(person.id)
    return person


@pytest.fixture
def carla(client: TestClient) -> Person:
    return Person(client, Role.approver, level=1)


def status(case_id: str) -> str:
    query = "SELECT status FROM work_case WHERE id = :id"
    found: str = sql(query, id=case_id)[0][0]
    return found


def has_status(case_id: str, wanted: str) -> None:
    wait_until(lambda: status(case_id) == wanted, f"status {wanted}")


def sent(ana: Person) -> str:
    answer = ana.upload(a_pdf())
    assert answer.status_code == 201, answer.text
    case_id: str = answer.json()["case_id"]
    return case_id


def approve(carla: Person, case_id: str) -> None:
    answer = carla.approve(case_id)
    assert answer.status_code == 200, answer.text


def killed_at(
    point: str, workers: Workers, ana: Person, carla: Person, **env: str
) -> str:
    """Approves a case and kills the worker that posts it, at this point."""
    worker = workers.start(HOLD=point, **env)
    case_id = sent(ana)
    has_status(case_id, "waiting_approval")
    approve(carla, case_id)
    wait_until(lambda: workers.reached(point) == 1, point)
    logins = sql(
        "SELECT count(*) > 0 FROM pg_stat_activity"
        " WHERE datname = current_database() AND usename = :user",
        user=APPLICATION,
    )
    assert logins == [(True,)], "the worker is not logged in as the application"
    workers.kill(worker)
    assert status(case_id) == "posting"
    return case_id


def test_a_worker_killed_while_a_case_waits(
    workers: Workers, ana: Person, carla: Person
) -> None:
    worker = workers.start()
    case_id = sent(ana)
    has_status(case_id, "waiting_approval")
    workers.kill(worker)

    approve(carla, case_id)
    workers.start()

    has_status(case_id, "posted")
    assert len(payables()) == 1


def test_b_worker_killed_after_the_write(
    workers: Workers, ana: Person, carla: Person
) -> None:
    case_id = killed_at("written", workers, ana, carla)
    assert len(payables()) == 1

    workers.start()

    has_status(case_id, "posted")
    assert workers.reached("written") == 2  # the write was tried twice
    assert len(payables()) == 1


def test_c_control_without_the_unique_key_there_are_two(
    workers: Workers, ana: Person, carla: Person
) -> None:
    case_id = killed_at("written", workers, ana, carla, NO_KEY="1")

    workers.start(NO_KEY="1")

    has_status(case_id, "posted")
    assert len(payables()) == 2


def test_d_a_long_step_is_not_started_twice(workers: Workers, ana: Person) -> None:
    # Two workers: the idle one runs the periodic job while the other one reads
    for _ in range(2):
        workers.start(HOLD="read", HOLD_SECONDS="50")

    case_id = sent(ana)

    has_status(case_id, "waiting_approval")
    assert workers.reached("read") == 1

    def jobs() -> list[tuple[Any, ...]]:
        return sql(
            "SELECT status::text, attempts FROM procrastinate_jobs"
            " WHERE task_name = 'process_case'"
        )

    # The job ends a moment after the case has its route
    wait_until(lambda: all(job[0] != "doing" for job in jobs()), "the job to end")
    assert jobs() == [("succeeded", 1)]


def test_e_a_second_set_up_changes_nothing(
    workers: Workers, ana: Person, db: Session
) -> None:
    workers.start()
    case_id = sent(ana)
    has_status(case_id, "waiting_approval")

    def everything() -> list[Any]:
        rows = sql(
            "SELECT (SELECT count(*) FROM policy), (SELECT count(*) FROM policy_limit),"
            ' (SELECT count(*) FROM "user"), (SELECT count(*) FROM checkpoints)'
        )
        return [state(str(settings.DATABASE_URL)), rows, status(case_id)]

    db.commit()
    first = everything()

    command = ["bash", "scripts/prestart.sh"]
    subprocess.run(command, cwd=BACKEND, check=True, timeout=120)

    assert everything() == first


def test_f_a_second_approval_while_the_first_job_is_stalled(
    workers: Workers, client: TestClient, ana: Person, carla: Person
) -> None:
    case_id = killed_at("before_write", workers, ana, carla)
    assert payables() == []

    again = Person(client, Role.approver, level=2).approve(case_id)

    assert (again.status_code, again.json()["code"]) == (403, "wrong_status")
    assert denials(case_id) == ["wrong_status"]
    workers.start()
    has_status(case_id, "posted")
    assert len(payables()) == 1


def test_g_worker_killed_after_the_approval_of_a_contract(
    workers: Workers, ana: Person, carla: Person
) -> None:
    worker = workers.start(HOLD="post")
    answer = ana.upload(a_pdf(), DocumentType.contract)
    assert answer.status_code == 201, answer.text
    case_id: str = answer.json()["case_id"]
    has_status(case_id, "waiting_approval")
    approve(carla, case_id)
    wait_until(lambda: workers.reached("post") == 1, "post")
    workers.kill(worker)

    def prices() -> list[tuple[Any, ...]]:
        query = "SELECT item, max_price::text FROM contract_term WHERE case_id = :id"
        return sql(query, id=case_id)

    def jobs() -> list[tuple[Any, ...]]:
        query = "SELECT status::text FROM procrastinate_jobs WHERE lock = :id"
        return sql(query, id=case_id)

    assert prices() == [("P-204", "118.0000")]
    second = workers.start()

    # The job of the reading and the one of the approval, which was cut off
    done = [("succeeded",), ("succeeded",)]
    wait_until(lambda: jobs() == done, "the jobs to end")
    workers.kill(second)
    recover()
    assert jobs() == done  # not queued again
    assert workers.reached("post") == 2
    assert status(case_id) == "approved"
    assert prices() == [("P-204", "118.0000")]
    assert payables() == []


def test_h_worker_killed_between_the_reading_of_a_sheet_and_its_checks(
    workers: Workers, ana: Person
) -> None:
    worker = workers.start(HOLD="check")
    content = (dataset.DATA / "delivery_sheets/xlsx/ent-01.xlsx").read_bytes()
    answer = ana.upload(content, DocumentType.delivery_sheet)
    assert answer.status_code == 201, answer.text
    case_id: str = answer.json()["case_id"]
    wait_until(lambda: workers.reached("check") == 1, "check")
    workers.kill(worker)

    def stored() -> list[tuple[Any, ...]]:
        query = (
            "SELECT count(DISTINCT r.id), count(c.id) FROM run r"
            " LEFT JOIN check_result c ON c.run_id = r.id WHERE r.case_id = :id"
        )
        return sql(query, id=case_id)

    assert (status(case_id), stored()) == ("reading", [(1, 0)])
    run = "SELECT status FROM run WHERE case_id = :id"
    assert sql(run, id=case_id) == [("done",)]  # the reading is complete

    workers.start()

    has_status(case_id, "waiting_review")
    assert workers.reached("read") == 1
    assert stored() == [(1, 5)]
    # The checks found the supplier: the columns alone keep the case for review
    supplier = "SELECT supplier_cnpj FROM work_case WHERE id = :id"
    assert sql(supplier, id=case_id) == [("00000014000100",)]
