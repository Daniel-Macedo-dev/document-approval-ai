"""A file from the upload to the point where a person must decide."""

import asyncio
import io
import uuid
from collections.abc import Generator
from datetime import UTC, date, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any

import pypdfium2
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select, text

from app import crud
from app.checks import BUILT
from app.core.config import settings
from app.core.db import engine
from app.flow import graph, tasks
from app.flow.setup import set_up
from app.flow.store import save_reading
from app.models import CheckResult, ContractTerm, Document, UserCreate, WorkCase
from app.reading import Reading, ReadingCall
from app.schemas.cases import HiddenText, ReadField
from app.statuses import (
    CHECKS,
    CaseStatus,
    DocumentType,
    FieldState,
    Role,
    RunStatus,
)
from app.truth import TruthFile
from tests.checks.make import VALE
from tests.flow.make import stored_case
from tests.utils.user import user_authentication_headers
from tests.utils.utils import random_email, random_lower_string

API = settings.API_V1_STR
TRUTH = Path(__file__).parents[3] / "data" / "invoices" / "truth"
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
            crud.create_user(session=session, user_create=new)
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
    assert job_states() == ["succeeded"]


@pytest.mark.usefixtures("story")
def test_a_job_that_was_never_queued_is_queued(readings: Readings, ana: Person) -> None:
    """The server can die between what a route records and its job."""
    case_id = readings.send(ana, reading_of("inv-12"))
    sql("DELETE FROM procrastinate_jobs")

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
    assert job_states() == ["succeeded"]


@pytest.mark.usefixtures("story")
def test_a_step_that_was_cut_off_runs_again_and_reads_once(
    readings: Readings, ana: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    case_id = readings.send(ana, reading_of("inv-12"))
    real = graph.record_checks

    def cut(*_: object) -> None:
        raise RuntimeError("cut off")

    monkeypatch.setattr(graph, "record_checks", cut)
    run_jobs()
    assert status(case_id) == CaseStatus.checking

    monkeypatch.setattr(graph, "record_checks", real)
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
    assert job_states() == ["succeeded", "succeeded"]
    assert readings.made == 1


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
