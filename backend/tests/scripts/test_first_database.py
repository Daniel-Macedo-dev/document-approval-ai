import os
import subprocess
import sys
import uuid
from pathlib import Path

from sqlalchemy import make_url
from sqlmodel import Session, create_engine, select, text

from app.core.config import settings
from app.models import User

BACKEND_DIR = Path(__file__).parents[2]


def test_empty_database_gets_exactly_one_administrator() -> None:
    url = make_url(str(settings.DATABASE_URL))
    name = f"scratch_{uuid.uuid4().hex}"
    scratch_url = url.set(database=name).render_as_string(hide_password=False)
    server = create_engine(url, isolation_level="AUTOCOMMIT")
    with server.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))

    try:
        for command in (
            ["-m", "alembic", "upgrade", "head"],
            ["-m", "alembic", "downgrade", "base"],
            ["-m", "alembic", "upgrade", "head"],
            ["app/initial_data.py"],
            ["app/initial_data.py"],
        ):
            subprocess.run(
                [sys.executable, *command],
                cwd=BACKEND_DIR,
                env={**os.environ, "DATABASE_URL": scratch_url},
                check=True,
            )

        scratch = create_engine(scratch_url)
        with Session(scratch) as session:
            users = session.exec(select(User)).all()
        scratch.dispose()

        assert [(user.email, user.is_superuser) for user in users] == [
            (settings.FIRST_SUPERUSER, True)
        ]
    finally:
        with server.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        server.dispose()
