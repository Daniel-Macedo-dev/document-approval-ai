import os
import subprocess
import sys
import uuid
from collections.abc import Generator
from pathlib import Path

import pytest
from sqlalchemy import Engine, make_url
from sqlmodel import Session, create_engine, select, text

from app.core.config import settings
from app.models import User
from app.statuses import Role

BACKEND_DIR = Path(__file__).parents[2]


@pytest.fixture
def scratch() -> Generator[Engine]:
    """An empty database of its own, dropped after the test."""
    url = make_url(str(settings.DATABASE_URL))
    name = f"scratch_{uuid.uuid4().hex}"
    server = create_engine(url, isolation_level="AUTOCOMMIT")
    with server.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    engine = create_engine(url.set(database=name))

    try:
        yield engine
    finally:
        engine.dispose()
        with server.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        server.dispose()


def run(engine: Engine, *command: str) -> str:
    """Runs a Python command against that database and returns its log."""
    url = engine.url.render_as_string(hide_password=False)
    result = subprocess.run(
        [sys.executable, *command],
        cwd=BACKEND_DIR,
        env={**os.environ, "DATABASE_URL": url},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return result.stderr


def accounts(engine: Engine) -> list[tuple[str, bool]]:
    with Session(engine) as session:
        users = session.exec(select(User)).all()
        return [(user.email, user.is_superuser) for user in users]


def change_only_user(engine: Engine, *, email: str, is_superuser: bool) -> None:
    with Session(engine) as session:
        user = session.exec(select(User)).one()
        user.email = email
        user.is_superuser = is_superuser
        session.add(user)
        session.commit()


def test_empty_database_gets_exactly_one_administrator(scratch: Engine) -> None:
    run(scratch, "-m", "alembic", "upgrade", "head")
    run(scratch, "-m", "alembic", "downgrade", "base")
    run(scratch, "-m", "alembic", "upgrade", "head")
    run(scratch, "app/initial_data.py")
    run(scratch, "app/initial_data.py")

    assert accounts(scratch) == [(settings.FIRST_SUPERUSER, True)]
    with Session(scratch) as session:
        assert session.exec(select(User.role)).one() == Role.administrator

    change_only_user(scratch, email="renamed@example.com", is_superuser=True)
    run(scratch, "app/initial_data.py")

    assert accounts(scratch) == [("renamed@example.com", True)]


def test_deleted_first_administrator_is_not_recreated(scratch: Engine) -> None:
    run(scratch, "-m", "alembic", "upgrade", "head")
    run(scratch, "app/initial_data.py")
    with Session(scratch) as session:
        first = session.exec(select(User)).one()
        second = User(
            email="second@example.com",
            is_superuser=True,
            hashed_password=first.hashed_password,
        )
        session.add(second)
        session.delete(first)
        session.commit()

    run(scratch, "app/initial_data.py")

    assert accounts(scratch) == [("second@example.com", True)]


def test_ordinary_user_with_the_first_email_is_left_alone(scratch: Engine) -> None:
    run(scratch, "-m", "alembic", "upgrade", "head")
    run(scratch, "app/initial_data.py")
    change_only_user(scratch, email=settings.FIRST_SUPERUSER, is_superuser=False)

    log = run(scratch, "app/initial_data.py")

    assert accounts(scratch) == [(settings.FIRST_SUPERUSER, False)]
    assert "belongs to an ordinary user" in log
