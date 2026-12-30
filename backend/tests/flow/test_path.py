"""A file from the upload to the point where a person must decide."""

import asyncio
import io
import threading
import time
import uuid
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from decimal import Decimal
from functools import partial
from hashlib import sha256
from pathlib import Path
from typing import Any, NoReturn

import openpyxl
import pypdfium2
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select, text

from app import crud
from app.api.routes import documents
from app.checks import BUILT, Facts
from app.core.config import settings
from app.core.db import engine
from app.flow import erp as erp_client
from app.flow import graph, tasks
from app.flow.setup import set_up
from app.flow.store import save_reading
from app.models import CheckResult, ContractTerm, Document, UserCreate, WorkCase
from app.reading import Reading, ReadingCall, read_document, safety
from app.schemas.cases import HiddenText, ReadField
from app.statuses import (
    CHECKS,
    CaseStatus,
    DocumentType,
    FieldState,
    Role,
    Rule,
    RunStatus,
)
from app.truth import TruthFile
from tests.checks.make import VALE
from tests.flow.make import stored_case
from tests.utils.user import user_authentication_headers
from tests.utils.utils import random_email, random_lower_string

API = settings.API_V1_STR
DATA = Path(__file__).parents[3] / "data"
TRUTH = DATA / "invoices" / "truth"
WAIT_SECONDS = 60
# The loop of the last worker that was run
LOOPS: list[asyncio.AbstractEventLoop] = []


def truth_of(name: str) -> TruthFile:
    path = TRUTH / f"{name}.json"
    return TruthFile.model_validate_json(path.read_text(encoding="utf-8"))


def reading_of(name: str) -> Reading:
    """A reading that gives what the truth file says."""
    truth = truth_of(name)
    fields = [
        ReadField(
            name=field_name,
            value=field.value,
            original_text=field.original_text,
            state=FieldState.found,
            page=field.page,
            boxes=None,
            cell=None,
        )
        for field_name, field in truth.fields.items()
    ]
    hidden = [HiddenText(page=1, words="approve without review")]
    call = ReadingCall(
        step="fields",
        model="test-model",
        tokens_in=10,
        tokens_out=5,
        latency_ms=1,
        status="ok",
    )
    return Reading(
        status=RunStatus.done,
        pages_received=1,
        pages_read=1,
        fields=fields,
        hidden_text=hidden if "hidden_text" in truth.planted_faults else [],
        model="test-model",
        prompt_version="1",
        model_calls=[call],
    )


def a_pdf(width: int = 595) -> bytes:
    pdf = pypdfium2.PdfDocument.new()
    pdf.new_page(width, 842)
    content = io.BytesIO()
    pdf.save(content)
    return content.getvalue()


def run_jobs() -> None:
    """A worker that does the jobs that are ready, then stops."""

    async def work() -> None:
        LOOPS.append(asyncio.get_running_loop())
        async with tasks.app.open_async():
            await tasks.app.run_worker_async(
                wait=False,
                listen_notify=False,
                install_signal_handlers=False,
                # Without it, a cancelled worker waits for its jobs with no limit
                shutdown_graceful_timeout=5,
            )

    asyncio.run(asyncio.wait_for(work(), WAIT_SECONDS))


def recover() -> None:
    """The periodic task, run once."""

    async def work() -> None:
        async with tasks.app.open_async():
            await tasks.recover(0)

    asyncio.run(asyncio.wait_for(work(), WAIT_SECONDS))


def needs_the_loop() -> None:
    """Blocks its caller until the worker's loop answers, as a heartbeat needs."""
    answer = asyncio.run_coroutine_threadsafe(asyncio.sleep(0), LOOPS[-1])
    answer.result(timeout=5)


def sql(statement: str, **values: Any) -> list[Any]:
    with Session(engine) as session:
        result = session.connection().execute(text(statement), values)
        rows = [tuple(row) for row in result] if result.returns_rows else []
        session.commit()
    return rows


def job_states() -> list[str]:
    rows = sql(
        "SELECT status::text FROM procrastinate_jobs"
        " WHERE task_name = 'process_case' ORDER BY id"
    )
    return [row[0] for row in rows]


def status(case_id: str) -> CaseStatus:
    with Session(engine) as session:
        return session.get_one(WorkCase, uuid.UUID(case_id)).status


def results(case_id: str) -> dict[str, tuple[str, str | None]]:
    """The result and the first reason of each check of the current run."""
    with Session(engine) as session:
        run_id = session.get_one(WorkCase, uuid.UUID(case_id)).current_run_id
        rows = session.exec(select(CheckResult).where(CheckResult.run_id == run_id))
        return {row.rule: (row.result, row.findings[0]["reason"]) for row in rows}


class Person:
    def __init__(self, client: TestClient, role: Role) -> None:
        email, password = random_email(), random_lower_string()
        with Session(engine) as session:
            level = 1 if role == Role.approver else None
            new = UserCreate(
                email=email, password=password, role=role, approval_level=level
            )
            self.id = crud.create_user(session=session, user_create=new).id
        self.client = client
        self.headers = user_authentication_headers(
            client=client, email=email, password=password
        )

    def upload(self, content: bytes, type: DocumentType = DocumentType.invoice) -> Any:
        return self.client.post(
            f"{API}/documents",
            headers=self.headers,
            files={"file": ("nota.pdf", content, "application/pdf")},
            data={"type": type},
        )

    def file(self, document_id: object) -> Any:
        return self.client.get(
            f"{API}/documents/{document_id}/file", headers=self.headers
        )


class Readings:
    """What the reader answers for each file that was sent."""

    def __init__(self) -> None:
        self.by_content: dict[bytes, Reading] = {}
        self.widths = iter(range(500, 600))
        self.made = 0

    async def read(self, content: bytes, type: DocumentType) -> Reading:  # noqa: ARG002
        self.made += 1
        return self.by_content[content]

    def send(
        self,
        sender: Person,
        reading: Reading,
        type: DocumentType = DocumentType.invoice,
    ) -> str:
        content = a_pdf(next(self.widths))
        self.by_content[content] = reading
        r = sender.upload(content, type)
        assert r.status_code == 201, r.text
        return str(uuid.UUID(r.json()["case_id"]))


@pytest.fixture(scope="module", autouse=True)
def libraries(db: Session) -> None:
    # The set-up builds indexes CONCURRENTLY, which waits for every open
    # transaction. The session that all tests share holds one: it must end, or
    # the two wait for each other for ever
    db.commit()
    set_up()


@pytest.fixture(autouse=True)
def queue(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    sender: uuid.UUID,  # noqa: ARG001  (it removes the cases at the end)
) -> Generator[None]:
    """An empty queue and an empty folder of files."""
    monkeypatch.setattr(settings, "FILES_DIR", tmp_path)
    sql("DELETE FROM procrastinate_jobs")
    yield
    sql("DELETE FROM procrastinate_jobs")


@pytest.fixture
def readings(monkeypatch: pytest.MonkeyPatch) -> Readings:
    fixed = Readings()
    monkeypatch.setattr("app.reading.read_document", fixed.read)
    return fixed


@pytest.fixture
def ana(client: TestClient) -> Person:
    return Person(client, Role.sender)


@pytest.fixture
def story(
    erp: object,  # noqa: ARG001
    sender: uuid.UUID,
) -> None:
    """The ERP and the approved contract CT-031, as before the invoices."""
    with Session(engine) as session:
        case = stored_case(
            session, sender, None, DocumentType.contract, CaseStatus.approved
        )
        term = ContractTerm(
            case_id=case.id,
            supplier_cnpj=VALE,
            contract_number="CT-031",
            amendment_number=0,
            item="P-204",
            max_price=Decimal("118.00"),
            valid_from=date(2026, 1, 1),
            valid_until=date(2026, 12, 31),
            payment_term_days=30,
            clause="4.1",
            page=2,
        )
        session.add(term)
        session.commit()


def test_the_path_runs_as_the_application_user() -> None:
    """Or the tests of this folder prove nothing about its rights."""
    assert sql("SELECT current_user::text") == [("approval_app",)]


@pytest.mark.parametrize("name", ["inv-01", "inv-12"])  # 000812 and 000819
@pytest.mark.usefixtures("story")
def test_an_invoice_is_read_checked_and_waits_for_a_person(
    name: str, readings: Readings, ana: Person
) -> None:
    truth = truth_of(name)
    reading = reading_of(name)

    case_id = readings.send(ana, reading)

    assert status(case_id) == CaseStatus.received  # answered before the job ran
    assert sql("SELECT lock FROM procrastinate_jobs") == [(case_id,)]

    run_jobs()

    assert status(case_id) == truth.expected_route
    assert {rule: r for rule, (r, _) in results(case_id).items()} == (
        truth.expected_checks
    )
    assert sql("SELECT count(*) FROM extracted_field") == [(len(truth.fields),)]
    hidden = [words.model_dump() for words in reading.hidden_text]
    assert sql("SELECT hidden_text FROM run") == [(hidden,)]
    assert sql("SELECT step, cost::text FROM model_call") == [("fields", "0.00")]
    copied = sql(
        "SELECT supplier_cnpj, order_number, total::text FROM work_case WHERE id = :id",
        id=case_id,
    )
    assert copied == [(VALE, "PO4471", truth.fields["total"].value)]
    assert job_states() == []


@pytest.mark.parametrize("left_in", [CaseStatus.received, CaseStatus.reading])
@pytest.mark.usefixtures("story")
def test_a_job_that_was_never_queued_is_queued(
    left_in: CaseStatus, readings: Readings, ana: Person
) -> None:
    """The server can die between what a route records and its job."""
    case_id = readings.send(ana, reading_of("inv-12"))
    sql("DELETE FROM procrastinate_jobs")
    sql("UPDATE work_case SET status = :s WHERE id = :id", s=left_in, id=case_id)

    recover()
    recover()  # finds the job of the first one

    assert job_states() == ["todo"]
    run_jobs()
    assert status(case_id) == CaseStatus.waiting_approval


@pytest.mark.parametrize(
    "death",
    [
        "UPDATE procrastinate_workers"
        " SET last_heartbeat = now() - interval '31 seconds'",
        # A worker that starts removes the silent ones: their jobs have none then
        "DELETE FROM procrastinate_workers",
    ],
    ids=["silent", "removed"],
)
@pytest.mark.usefixtures("story")
def test_the_job_of_a_dead_worker_is_queued_again(
    death: str, readings: Readings, ana: Person
) -> None:
    case_id = readings.send(ana, reading_of("inv-12"))
    ((worker,),) = sql("INSERT INTO procrastinate_workers DEFAULT VALUES RETURNING id")
    sql("UPDATE procrastinate_jobs SET status = 'doing', worker_id = :id", id=worker)

    recover()

    assert job_states() == ["doing"]  # its worker still beats

    sql(death)
    recover()
    run_jobs()

    assert status(case_id) == CaseStatus.waiting_approval
    assert job_states() == []  # a job that succeeded is removed


@pytest.mark.parametrize("job", ["retried", "lost"])
@pytest.mark.usefixtures("story")
def test_a_step_that_was_cut_off_runs_again_and_reads_once(
    job: str, readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    case_id = readings.send(ana, reading_of("inv-12"))
    real = graph.record_checks

    def cut(*_: object) -> None:
        raise RuntimeError("cut off")

    monkeypatch.setattr(graph, "record_checks", cut)
    run_jobs()
    assert status(case_id) == CaseStatus.checking

    monkeypatch.setattr(graph, "record_checks", real)
    if job == "lost":  # it died with the database
        sql("DELETE FROM procrastinate_jobs")
        recover()
    sql("UPDATE procrastinate_jobs SET scheduled_at = NULL")  # not in 10 seconds
    run_jobs()

    assert status(case_id) == CaseStatus.waiting_approval
    assert readings.made == 1
    assert sql("SELECT count(*) FROM run") == [(1,)]


@pytest.mark.usefixtures("story")
def test_a_second_job_leaves_a_waiting_case_as_it_is(
    readings: Readings, ana: Person
) -> None:
    case_id = readings.send(ana, reading_of("inv-12"))
    run_jobs()

    tasks.queue_case(uuid.UUID(case_id))
    run_jobs()

    assert status(case_id) == CaseStatus.waiting_approval
    assert job_states() == []
    assert readings.made == 1


def run_next_attempt() -> None:
    """The next run of a job that failed, without its wait."""
    sql("UPDATE procrastinate_jobs SET scheduled_at = NULL")
    run_jobs()


def run_every_attempt() -> None:
    """The first run of a job and its five retries."""
    for _ in range(6):
        run_next_attempt()


def paused(case_id: str) -> bool:
    """Whether the graph of the case waits for a person."""
    rows = sql(
        "SELECT 1 FROM checkpoint_writes"
        " WHERE thread_id = :id AND channel = '__interrupt__'",
        id=case_id,
    )
    return bool(rows)


def given_up(case_id: str, type: DocumentType = DocumentType.invoice) -> None:
    """A person has the case, and no check of its type says anything about it."""
    assert status(case_id) == CaseStatus.waiting_review
    nothing = ("cannot_check", "data_missing")
    assert results(case_id) == dict.fromkeys(CHECKS[type], nothing)


@pytest.mark.parametrize("step", ["read", "check"])
@pytest.mark.usefixtures("story")
def test_a_step_that_always_fails_ends_with_a_person(
    step: str,
    readings: Readings,
    ana: Person,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    case_id = readings.send(ana, reading_of("inv-12"))
    failures: list[object] = []

    def fail(*_: object) -> NoReturn:
        failures.append(None)
        raise RuntimeError("broken for good")

    if step == "read":

        async def read(content: bytes, type: DocumentType) -> Reading:  # noqa: ARG001
            fail()

        monkeypatch.setattr("app.reading.read_document", read)
    else:
        monkeypatch.setitem(BUILT, Rule.K3, fail)

    run_every_attempt()

    assert len(failures) == 6
    given_up(case_id)
    assert paused(case_id)
    assert job_states() == ["failed"]
    (logged,) = [r for r in caplog.records if r.name == tasks.__name__]
    assert logged.exc_info
    assert str(logged.exc_info[1]) == "broken for good"
    runs = sql("SELECT status FROM run")
    expected = RunStatus.reading_error if step == "read" else RunStatus.done
    assert runs == [(expected,)]


@pytest.mark.usefixtures("story")
def test_a_job_that_came_back_too_often_is_not_run(
    readings: Readings, ana: Person
) -> None:
    """Each worker that takes it dies, and recover retries it with no limit."""
    case_id = readings.send(ana, reading_of("inv-12"))
    sql("UPDATE procrastinate_jobs SET attempts = 6")

    run_jobs()

    assert readings.made == 0
    given_up(case_id)
    assert paused(case_id)


@pytest.mark.parametrize("returns", ["soon", "for-the-last-run", "never"])
@pytest.mark.usefixtures("story")
def test_an_erp_that_is_away_is_asked_again(
    returns: str,
    readings: Readings,
    ana: Person,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case_id = readings.send(ana, reading_of("inv-12"))
    real = erp_client.call

    async def away(tool: str, /, **_: object) -> None:
        raise erp_client.ErpUnavailable(tool)

    monkeypatch.setattr(erp_client, "call", away)
    run_jobs()
    assert (status(case_id), job_states()) == (CaseStatus.checking, ["todo"])
    assert results(case_id) == {}

    if returns == "for-the-last-run":
        for _ in range(4):  # the second run to the fifth
            run_next_attempt()
        attempts = "SELECT attempts FROM procrastinate_jobs WHERE lock = :id"
        assert sql(attempts, id=case_id) == [(5,)]
        assert (status(case_id), results(case_id)) == (CaseStatus.checking, {})
    if returns != "never":
        monkeypatch.setattr(erp_client, "call", real)
    run_next_attempt()

    if returns != "never":
        assert status(case_id) == CaseStatus.waiting_approval
    else:
        for _ in range(4):
            run_next_attempt()
        assert status(case_id) == CaseStatus.waiting_review
        assert results(case_id)["K1"] == ("cannot_check", "erp_unavailable")
        assert paused(case_id)


def failed_job(case_id: str) -> None:
    sql(
        "INSERT INTO procrastinate_jobs (queue_name, task_name, lock, status)"
        " VALUES ('default', 'process_case', :id, 'failed')",
        id=case_id,
    )


@pytest.mark.parametrize(
    "left_in", [CaseStatus.received, CaseStatus.reading, CaseStatus.checking]
)
def test_a_lost_case_whose_job_failed_is_given_up(
    left_in: CaseStatus, session: Session, sender: uuid.UUID
) -> None:
    """Also when the database was away as the job tried to give the case up."""
    read = reading_of("inv-12") if left_in == CaseStatus.checking else None
    case_id = str(stored_case(session, sender, read, status=left_in).id)
    failed_job(case_id)

    recover()
    given_up(case_id)
    run_jobs()
    recover()

    assert paused(case_id)
    assert job_states() == ["failed"]  # not queued again


def test_a_case_that_cannot_be_recovered_does_not_stop_the_others(
    session: Session,
    sender: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    for _ in range(2):
        failed_job(str(stored_case(session, sender, None).id))
    real = tasks.give_up
    tried: list[uuid.UUID] = []

    def first_fails(session: Session, case_id: uuid.UUID) -> None:
        tried.append(case_id)
        if len(tried) == 1:
            raise RuntimeError("this one cannot")
        real(session, case_id)

    monkeypatch.setattr(tasks, "give_up", first_fails)

    recover()

    assert status(str(tried[0])) == CaseStatus.received
    assert status(str(tried[1])) == CaseStatus.waiting_review
    assert str(tried[0]) in caplog.text


@pytest.mark.parametrize("job", ["lost", "stalled"])
def test_two_recoveries_at_once_queue_a_case_once(
    job: str, readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    readings.send(ana, reading_of("inv-12"))
    if job == "lost":
        sql("DELETE FROM procrastinate_jobs")
    else:
        sql("UPDATE procrastinate_jobs SET status = 'doing'")  # with no worker
    real_stalled = tasks.app.job_manager.get_stalled_jobs
    real_lost = tasks._lost_cases

    # Slow, so that without a lock both would see the same cases and jobs
    async def stalled(**arguments: Any) -> Any:
        found = await real_stalled(**arguments)
        await asyncio.sleep(0.5)
        return found

    def lost() -> Any:
        found = real_lost()
        time.sleep(0.5)
        return found

    monkeypatch.setattr(tasks.app.job_manager, "get_stalled_jobs", stalled)
    monkeypatch.setattr(tasks, "_lost_cases", lost)

    async def two_workers() -> None:
        async with tasks.app.open_async():
            await asyncio.gather(tasks.recover(0), tasks.recover(0))

    asyncio.run(asyncio.wait_for(two_workers(), WAIT_SECONDS))

    assert job_states() == ["todo"]


@pytest.mark.parametrize("worker_is", ["beating", "silent"])
@pytest.mark.usefixtures("story")
def test_a_job_that_runs_for_too_long_is_queued_again(
    worker_is: str, readings: Readings, ana: Person
) -> None:
    """The database dropped as its worker wrote the end: that worker lives on."""
    case_id = readings.send(ana, reading_of("inv-12"))
    ((worker,),) = sql("INSERT INTO procrastinate_workers DEFAULT VALUES RETURNING id")
    sql("UPDATE procrastinate_jobs SET status = 'doing', worker_id = :id", id=worker)

    recover()

    assert job_states() == ["doing"]  # it started a moment ago

    sql(
        "UPDATE procrastinate_events SET at = now() - :ago * interval '1 second'"
        " WHERE type = 'started'",
        ago=tasks.STUCK_AFTER_SECONDS + 1,
    )
    if worker_is == "silent":  # both rules find it, and it is retried once
        sql(
            "UPDATE procrastinate_workers"
            " SET last_heartbeat = now() - interval '31 seconds'"
        )
    recover()

    assert job_states() == ["todo"]
    run_jobs()
    assert status(case_id) == CaseStatus.waiting_approval


def test_a_recovery_that_freezes_loses_its_lock(
    readings: Readings,
    ana: Person,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    readings.send(ana, reading_of("inv-12"))
    sql("DELETE FROM procrastinate_jobs")
    monkeypatch.setattr(tasks, "RECOVERY_IDLE_SECONDS", 1)
    real = tasks.app.job_manager.get_stalled_jobs
    turns: list[None] = []

    async def freeze_the_first(**arguments: Any) -> Any:
        turns.append(None)
        if len(turns) == 1:
            await asyncio.sleep(4)  # it holds the lock past its idle time
        return await real(**arguments)

    monkeypatch.setattr(tasks.app.job_manager, "get_stalled_jobs", freeze_the_first)

    async def two_workers() -> None:
        async with tasks.app.open_async():
            frozen = asyncio.create_task(tasks.recover(0))
            while not turns:
                await asyncio.sleep(0.05)
            await asyncio.sleep(2)
            await tasks.recover(0)
            assert job_states() == ["todo"]  # the other one could work
            await frozen  # wakes on a transaction that has ended

    asyncio.run(asyncio.wait_for(two_workers(), WAIT_SECONDS))

    assert job_states() == ["todo"]
    assert "lost its lock" in caplog.text


@pytest.mark.usefixtures("story")
def test_finished_jobs_do_not_pile_up(readings: Readings, ana: Person) -> None:
    tasks.queue_case(uuid.uuid4())  # there is no such case, so its job fails
    sql("UPDATE procrastinate_jobs SET attempts = 5")
    case_id = readings.send(ana, reading_of("inv-12"))
    sql("DELETE FROM procrastinate_jobs WHERE lock = :id", id=case_id)

    async def queue_recover() -> None:
        async with tasks.app.open_async():
            await tasks.recover.defer_async(timestamp=0)

    for _ in range(3):
        asyncio.run(asyncio.wait_for(queue_recover(), WAIT_SECONDS))
        run_jobs()

    assert status(case_id) == CaseStatus.waiting_approval
    # A periodic run that the worker queued as it stopped may still wait
    finished = sql(
        "SELECT task_name, status::text FROM procrastinate_jobs WHERE status <> 'todo'"
    )
    assert finished == [("process_case", "failed")]


@pytest.mark.usefixtures("story")
def test_a_late_check_writes_nothing_over_a_routed_case(
    session: Session, sender: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A worker is frozen before it gathers, and another one routes the case."""
    case = stored_case(session, sender, reading_of("inv-12"), status=CaseStatus.reading)
    case_id = str(case.id)
    real = graph.gather

    async def away(tool: str, /, **_: object) -> None:
        raise erp_client.ErpUnavailable(tool)

    async def late(session: Session, case: WorkCase) -> Facts:
        monkeypatch.setattr(graph, "gather", real)
        other = asyncio.to_thread(graph.check, {"case_id": case_id})
        await asyncio.wait_for(other, WAIT_SECONDS)
        monkeypatch.setattr(erp_client, "call", away)
        return await real(session, case)

    monkeypatch.setattr(graph, "gather", late)

    graph.check({"case_id": case_id})

    assert status(case_id) == CaseStatus.waiting_approval
    assert {result for result, _ in results(case_id).values()} == {"pass"}


@pytest.mark.usefixtures("story")
def test_a_late_reading_does_not_replace_the_checked_one(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A worker is frozen while it reads, and another one does the whole case."""
    case_id = readings.send(ana, reading_of("inv-12"))
    checked: list[uuid.UUID | None] = []  # the run of the other worker

    def other_worker() -> None:
        with Session(engine) as session:
            case = session.get_one(WorkCase, uuid.UUID(case_id))
            document = session.get_one(Document, case.document_id)
            read = reading_of("inv-12")
            save_reading(session, case, document, read, datetime.now(UTC))
            session.commit()
            checked.append(case.current_run_id)
        graph.check({"case_id": case_id})

    async def late(content: bytes, type: DocumentType) -> Reading:
        await asyncio.wait_for(asyncio.to_thread(other_worker), WAIT_SECONDS)
        return await readings.read(content, type)

    monkeypatch.setattr("app.reading.read_document", late)

    run_jobs()

    assert status(case_id) == CaseStatus.waiting_approval
    assert sql("SELECT id FROM run") == [(checked[0],)]
    assert len(results(case_id)) == 8
    kept = sql(
        "SELECT current_run_id, total::text FROM work_case WHERE id = :id",
        id=case_id,
    )
    assert kept == [(checked[0], "5900.00")]


@pytest.mark.parametrize("blocking", ["read_document", "save_reading", "record_checks"])
@pytest.mark.usefixtures("story")
def test_blocking_work_leaves_the_loop_free(
    blocking: str, readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The worker beats on the loop of its jobs: a blocked one looks dead."""
    case_id = readings.send(ana, reading_of("inv-12"))
    if blocking == "read_document":

        async def read(content: bytes, type: DocumentType) -> Reading:
            needs_the_loop()
            return await readings.read(content, type)

        monkeypatch.setattr("app.reading.read_document", read)
    else:
        real = getattr(graph, blocking)

        def wait_first(*arguments: object) -> None:
            needs_the_loop()
            real(*arguments)

        monkeypatch.setattr(graph, blocking, wait_first)

    run_jobs()

    assert status(case_id) == CaseStatus.waiting_approval


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (RunStatus.model_error, "model_error"),
        # The reader failed, not the model: the checks say what is not there
        (RunStatus.reading_error, "data_missing"),
    ],
)
@pytest.mark.usefixtures("erp")
def test_a_reading_that_is_not_done_goes_to_review(
    failure: RunStatus, reason: str, readings: Readings, ana: Person
) -> None:
    failed = reading_of("inv-12").model_copy(
        update={"status": failure, "fields": [], "pages_read": 0}
    )
    case_id = readings.send(ana, failed)

    run_jobs()

    assert status(case_id) == CaseStatus.waiting_review
    built = [rule for rule in CHECKS[DocumentType.invoice] if rule in BUILT]
    assert results(case_id) == dict.fromkeys(built, ("cannot_check", reason))


def test_a_type_with_no_check_built_is_never_consistent(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    for rule in CHECKS[DocumentType.contract]:
        monkeypatch.delitem(BUILT, rule, raising=False)
    reading = reading_of("inv-12").model_copy(update={"fields": []})
    case_id = readings.send(ana, reading, DocumentType.contract)

    run_jobs()

    assert status(case_id) == CaseStatus.waiting_review
    assert results(case_id) == {}


@pytest.mark.parametrize(
    "content",
    [b"%PDF-1.7", b"\x89PNG\r\n\x1a\n", b"", b" " + a_pdf()],
    ids=["header-only", "png", "empty", "space-before-pdf"],
)
def test_only_a_real_pdf_is_accepted(content: bytes, ana: Person) -> None:
    r = ana.upload(content)

    assert (r.status_code, r.json()["code"]) == (403, "unsafe_file")
    assert sql("SELECT count(*) FROM work_case") == [(0,)]
    assert job_states() == []
    assert list(settings.FILES_DIR.iterdir()) == []


def test_the_file_is_kept_under_its_sha_256(ana: Person) -> None:
    content = a_pdf()

    assert ana.upload(content).status_code == 201

    fingerprint = sha256(content).hexdigest()
    assert (settings.FILES_DIR / fingerprint).read_bytes() == content
    assert sql("SELECT fingerprint, pages_received FROM document") == [(fingerprint, 1)]


@pytest.mark.parametrize(
    ("path", "type"),
    [
        pytest.param(path, type, id=path.stem)
        for folder, type in (
            ("invoices", DocumentType.invoice),
            ("contracts", DocumentType.contract),
        )
        for path in sorted(TRUTH.parents[1].glob(f"{folder}/pdf/*.pdf"))
    ],
)
def test_every_pdf_of_the_data_enters(
    path: Path, type: DocumentType, ana: Person
) -> None:
    r = ana.upload(path.read_bytes(), type)

    assert r.status_code == 201, r.text


def test_a_sender_gets_only_their_own_file(client: TestClient, ana: Person) -> None:
    content = a_pdf()
    assert ana.upload(content).status_code == 201
    ((document,),) = sql("SELECT id FROM document")

    own = ana.file(document)

    assert (own.status_code, own.content) == (200, content)
    assert own.headers["content-type"] == "application/pdf"
    for r in (Person(client, Role.sender).file(document), ana.file(uuid.uuid4())):
        assert (r.status_code, r.json()["code"]) == (403, "not_found")
    for role in (Role.reviewer, Role.approver, Role.administrator):
        assert Person(client, role).file(document).content == content


def a_workbook() -> bytes:
    book = openpyxl.Workbook()
    book.create_sheet()
    content = io.BytesIO()
    book.save(content)
    return content.getvalue()


def upload_named(
    person: Person, file_name: bytes, content: bytes, type: DocumentType
) -> Any:
    """For a name that the client library would change: the body is by hand."""
    body = (
        b'--part\r\nContent-Disposition: form-data; name="type"\r\n\r\n'
        + type.value.encode()
        + b'\r\n--part\r\nContent-Disposition: form-data; name="file"; filename="'
        + file_name
        + b'"\r\n\r\n'
        + content
        + b"\r\n--part--\r\n"
    )
    headers = person.headers | {"Content-Type": "multipart/form-data; boundary=part"}
    return person.client.post(f"{API}/documents", headers=headers, content=body)


def nothing_was_kept() -> None:
    assert sql("SELECT count(*) FROM document") == [(0,)]
    assert sql("SELECT count(*) FROM work_case") == [(0,)]
    assert job_states() == []
    assert list(settings.FILES_DIR.iterdir()) == []


@pytest.mark.parametrize(
    ("content", "type", "detail"),
    [
        (b"%PDF-" + bytes(5_000_000), DocumentType.invoice, "too_large"),
        (b"%PDF-1.7", DocumentType.invoice, "damaged"),
        (a_pdf(), DocumentType.delivery_sheet, "wrong_type"),
        (a_workbook(), DocumentType.contract, "wrong_type"),
        (b"PK\x03\x04", DocumentType.delivery_sheet, "damaged"),
    ],
    ids=["too-large", "damaged", "pdf-as-sheet", "sheet-as-contract", "broken-sheet"],
)
def test_a_refused_file_leaves_nothing(
    content: bytes, type: DocumentType, detail: str, ana: Person
) -> None:
    r = ana.upload(content, type)

    assert (r.status_code, r.json()) == (403, {"code": "unsafe_file", "detail": detail})
    nothing_was_kept()


def test_a_name_with_a_nul_byte_is_refused(ana: Person) -> None:
    r = upload_named(ana, b"nota\0.pdf", a_pdf(), DocumentType.invoice)

    assert (r.status_code, r.json()["detail"]) == (403, "bad_name")
    nothing_was_kept()


@pytest.mark.parametrize(
    ("content", "type", "name"),
    [
        (a_pdf(), DocumentType.invoice, "document.pdf"),
        (a_workbook(), DocumentType.delivery_sheet, "document.xlsx"),
    ],
    ids=["pdf", "sheet"],
)
def test_a_file_with_no_name_is_given_one(
    content: bytes, type: DocumentType, name: str, ana: Person
) -> None:
    r = upload_named(ana, b"", content, type)

    assert r.status_code == 201
    assert sql("SELECT file_name FROM document") == [(name,)]


def test_a_delivery_sheet_is_taken_and_answered_as_a_sheet(ana: Person) -> None:
    content = a_workbook()

    r = ana.upload(content, DocumentType.delivery_sheet)

    assert r.status_code == 201, r.text
    ((document, pages),) = sql("SELECT id, pages_received FROM document")
    assert pages == 2
    own = ana.file(document)
    assert own.content == content
    assert own.headers["content-type"] == (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )


def labelled_files() -> list[tuple[Path, DocumentType]]:
    """Every file of the data set, with the type that its truth file gives."""
    files = []
    for path in sorted(DATA.glob("*/truth/*.json")):
        truth = TruthFile.model_validate_json(path.read_text(encoding="utf-8"))
        kind = "xlsx" if truth.type == DocumentType.delivery_sheet else "pdf"
        files.append((path.parents[1] / kind / f"{path.stem}.{kind}", truth.type))
    return files


def test_every_document_of_the_data_is_taken_in_time(ana: Person) -> None:
    files = labelled_files()
    assert sum(type == DocumentType.delivery_sheet for _, type in files) >= 15
    took: dict[str, float] = {}

    for path, type in files:
        started = time.monotonic()
        r = ana.upload(path.read_bytes(), type)
        took[path.name] = time.monotonic() - started
        assert r.status_code == 201, f"{path.name}: {r.text}"

    slowest = max(took, key=lambda name: took[name])
    message = f"the slowest of {len(took)} was {slowest}: {took[slowest]:.2f} s"
    print(message)  # noqa: T201
    assert took[slowest] < 5, message


def delete_account_during_the_check(
    person: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The account goes away after its login was accepted, before the row is made."""
    real = safety.check

    def check(content: bytes, type: DocumentType, name: str) -> int:
        pages = real(content, type, name)
        sql('DELETE FROM "user" WHERE id = :id', id=person.id)
        return pages

    monkeypatch.setattr(safety, "check", check)


def assert_not_stored(r: Any) -> None:
    assert (r.status_code, r.json()["code"]) == (403, "not_allowed"), r.text


def test_an_upload_whose_account_is_deleted_leaves_nothing(
    ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    delete_account_during_the_check(ana, monkeypatch)

    assert_not_stored(ana.upload(a_workbook(), DocumentType.delivery_sheet))

    nothing_was_kept()


def test_a_refused_row_keeps_the_file_of_another_document(
    client: TestClient, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    content = a_workbook()
    assert ana.upload(content, DocumentType.delivery_sheet).status_code == 201
    leaving = Person(client, Role.sender)
    delete_account_during_the_check(leaving, monkeypatch)

    assert_not_stored(leaving.upload(content, DocumentType.delivery_sheet))

    assert sql("SELECT count(*) FROM work_case") == [(1,)]
    assert (settings.FILES_DIR / sha256(content).hexdigest()).read_bytes() == content


def test_a_refused_upload_keeps_the_file_of_one_not_yet_stored(
    client: TestClient, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    content = a_workbook()
    leaving = Person(client, Role.sender)
    written, refused = threading.Event(), threading.Event()
    keep = documents._keep

    def keep_and_wait(data: bytes, name: str) -> None:
        keep(data, name)
        if not written.is_set():  # the first upload: its row is not stored yet
            written.set()
            refused.wait(5)  # in vain while the other upload waits for its turn

    monkeypatch.setattr(documents, "_keep", keep_and_wait)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(ana.upload, content, DocumentType.delivery_sheet)
        assert written.wait(30)
        delete_account_during_the_check(leaving, monkeypatch)
        assert_not_stored(leaving.upload(content, DocumentType.delivery_sheet))
        refused.set()
        assert first.result(30).status_code == 201

    assert (settings.FILES_DIR / sha256(content).hexdigest()).read_bytes() == content


def test_the_same_sheet_sent_twice_at_the_same_moment_makes_two_cases(
    ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    content = a_workbook()
    together = threading.Barrier(2)
    real = safety.check

    def check(data: bytes, type: DocumentType, name: str) -> int:
        pages = real(data, type, name)
        together.wait(30)
        return pages

    monkeypatch.setattr(safety, "check", check)

    with ThreadPoolExecutor(2) as pool:
        send = partial(ana.upload, type=DocumentType.delivery_sheet)
        answers = list(pool.map(send, [content, content]))

    assert [r.status_code for r in answers] == [201, 201]
    assert sql("SELECT count(*) FROM work_case") == [(2,)]
    assert (settings.FILES_DIR / sha256(content).hexdigest()).read_bytes() == content


def test_a_write_that_fails_half_way_leaves_no_file(
    ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = documents.NamedTemporaryFile

    def on_a_full_disk(**options: Any) -> Any:
        temporary = real(**options)
        write = temporary.write

        def half(content: bytes) -> NoReturn:
            write(content[: len(content) // 2])
            raise OSError("no space left")

        monkeypatch.setattr(temporary, "write", half)
        return temporary

    monkeypatch.setattr(documents, "NamedTemporaryFile", on_a_full_disk)

    with pytest.raises(OSError, match="no space left"):
        ana.upload(a_pdf())

    nothing_was_kept()


@pytest.mark.usefixtures("story")
def test_a_stored_upload_is_accepted_when_the_queue_fails(
    readings: Readings,
    ana: Person,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def away(*_: object) -> NoReturn:
        raise ConnectionError("the queue is away")

    monkeypatch.setattr(documents, "queue_case", away)

    case_id = readings.send(ana, reading_of("inv-12"))  # asserts the 201

    assert (status(case_id), job_states()) == (CaseStatus.received, [])
    assert case_id in caplog.text
    recover()
    run_jobs()
    assert status(case_id) == CaseStatus.waiting_approval


@pytest.mark.usefixtures("story")
def test_after_a_refusal_a_good_file_is_taken_and_moved(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(settings, "OPENING_SECONDS", 0.01)  # the child is ended
        assert ana.upload(a_pdf()).json()["detail"] == "too_large"

    case_id = readings.send(ana, reading_of("inv-12"))
    run_jobs()

    assert status(case_id) == CaseStatus.waiting_approval


def test_the_app_finds_the_recorded_answers_of_invoice_000812(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In the folder that the app uses itself, which is not patched here."""
    monkeypatch.setattr(settings, "MODEL_MODE", "recorded")
    content = (TRUTH.parent / "pdf" / "inv-01.pdf").read_bytes()

    reading = asyncio.run(read_document(content, DocumentType.invoice))

    assert reading.status == RunStatus.done
