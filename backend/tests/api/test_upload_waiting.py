"""An upload that waits for its turn holds no database connection."""

import subprocess
import threading
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, col, delete, select

from app.api.routes import documents
from app.core.config import settings
from app.core.db import engine
from app.models import Document, User, WorkCase
from app.reading import safety
from tests.utils.user import create_person

API = settings.API_V1_STR
UPLOADS = 20  # more than the 5 and 10 connections of the pool
SECONDS = 10  # under the 30 that a request waits for a connection


@pytest.fixture
def senders() -> Generator[list[dict[str, str]]]:
    """The logins of two senders. What they stored goes away with them."""
    with Session(engine) as session:
        made = [create_person(session) for _ in range(2)]
        ids = [person.id for person, _ in made]
    yield [headers for _, headers in made]
    with Session(engine) as session:
        theirs = select(Document.id).where(col(Document.uploaded_by).in_(ids))
        session.exec(delete(WorkCase).where(col(WorkCase.document_id).in_(theirs)))
        session.exec(delete(Document).where(col(Document.uploaded_by).in_(ids)))
        session.exec(delete(User).where(col(User.id).in_(ids)))
        session.commit()


def opened_at_once(
    command: list[str], **_: object
) -> subprocess.CompletedProcess[bytes]:
    """In place of the child: a file of one page."""
    return subprocess.CompletedProcess(command, 0, b'{"pages": 1}', b"")


def test_other_routes_answer_while_many_uploads_wait(
    client: TestClient,
    senders: list[dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    sender, other = senders
    monkeypatch.setattr(settings, "FILES_DIR", tmp_path)
    monkeypatch.setattr(documents, "queue_case", lambda _: None)
    # The sessions, the pool and the turn are the real ones. Only the child is not
    monkeypatch.setattr(subprocess, "run", opened_at_once)
    arrived = threading.Semaphore(0)
    real = safety._open_apart

    def counted(*args: Any) -> int:
        arrived.release()
        return real(*args)

    monkeypatch.setattr(safety, "_open_apart", counted)
    uploaded: list[int] = []
    read: list[int] = []

    def upload() -> None:
        r = client.post(
            f"{API}/documents",
            headers=sender,
            files={"file": ("nota.pdf", b"%PDF-", "application/pdf")},
            data={"type": "invoice"},
        )
        uploaded.append(r.status_code)

    def list_cases() -> None:
        read.append(client.get(f"{API}/cases", headers=other).status_code)

    uploads = [threading.Thread(target=upload, daemon=True) for _ in range(UPLOADS)]
    reading = threading.Thread(target=list_cases, daemon=True)
    assert safety._ONE_AT_A_TIME.acquire(timeout=SECONDS)
    try:
        for thread in uploads:
            thread.start()
        # Stops at the first that does not come to wait for its turn
        all_wait = all(arrived.acquire(timeout=SECONDS) for _ in uploads)
        reading.start()
        reading.join(SECONDS)
        read_meanwhile = list(read)
    finally:
        safety._ONE_AT_A_TIME.release()
        for thread in (*uploads, reading):
            if thread.ident is not None:  # it was started
                thread.join(SECONDS)

    assert read_meanwhile == [200]
    assert all_wait
    assert uploaded == [201] * UPLOADS
