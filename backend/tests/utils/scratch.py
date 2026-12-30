"""Scratch databases and the rows the database tests start from."""

import os
import subprocess
import sys
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import make_url
from sqlmodel import Session, create_engine, text

from app.core.config import settings
from app.models import Document, Run, User, WorkCase
from app.statuses import CaseStatus, DocumentType, RunStatus
from tests.utils.utils import random_email

BACKEND_DIR = Path(__file__).parents[2]
APPLICATION = "approval_app"  # the database user of the API and the worker


def application_url(url: str) -> str:
    """The same database, logged in to as that user."""
    password = os.environ["APP_DB_PASSWORD"]
    made = make_url(url).set(username=APPLICATION, password=password)
    return made.render_as_string(hide_password=False)


@contextmanager
def scratch_database() -> Generator[str]:
    """An empty database, dropped at the end. Yields its URL."""
    url = make_url(str(settings.DATABASE_URL))
    name = f"scratch_{uuid.uuid4().hex}"
    server = create_engine(url, isolation_level="AUTOCOMMIT")
    with server.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        yield url.set(database=name).render_as_string(hide_password=False)
    finally:
        with server.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        server.dispose()


def run_python(url: str, *arguments: str) -> None:
    subprocess.run(
        [sys.executable, *arguments],
        cwd=BACKEND_DIR,
        env={**os.environ, "DATABASE_URL": url},
        check=True,
        timeout=120,
    )


def alembic(url: str, *arguments: str) -> None:
    run_python(url, "-m", "alembic", *arguments)


def add_user(session: Session) -> User:
    user = User(email=random_email(), hashed_password="not a hash")
    session.add(user)
    session.flush()
    return user


def add_case(
    session: Session,
    document_type: DocumentType = DocumentType.invoice,
    status: CaseStatus = CaseStatus.received,
) -> WorkCase:
    document = Document(
        fingerprint="0" * 64,
        type=document_type,
        file_name="document.pdf",
        uploaded_by=add_user(session).id,
        pages_received=1,
    )
    session.add(document)
    session.flush()
    case = WorkCase(document_id=document.id, status=status)
    session.add(case)
    session.flush()
    return case


def add_run(session: Session) -> Run:
    run = Run(
        case_id=add_case(session).id,
        model="test-model",
        prompt_version="1",
        status=RunStatus.done,
    )
    session.add(run)
    session.flush()
    return run
