"""The database set-up that runs at every start."""

import pytest
from sqlmodel import create_engine, text

from tests.utils.scratch import alembic, run_python, scratch_database


@pytest.fixture(autouse=True)
def as_the_application() -> None:
    """In place of the fixture of conftest: only the owner may make a database."""


def state(url: str) -> list[object]:
    """Every table and type of the database, and the version of the checkpoints."""
    engine = create_engine(url)
    with engine.connect() as connection:
        rows = [
            connection.execute(text(query)).all()
            for query in (
                "SELECT relname FROM pg_class"
                " WHERE relnamespace = 'public'::regnamespace ORDER BY relname",
                "SELECT typname FROM pg_type"
                " WHERE typnamespace = 'public'::regnamespace ORDER BY typname",
                "SELECT v FROM checkpoint_migrations ORDER BY v",
            )
        ]
    engine.dispose()
    return list(rows)


def test_a_second_set_up_changes_nothing_and_does_not_fail() -> None:
    with scratch_database() as url:
        alembic(url, "upgrade", "head")
        run_python(url, "-m", "app.flow.setup")
        first = state(url)

        run_python(url, "-m", "app.flow.setup")

        assert state(url) == first
        assert ("procrastinate_jobs",) in first[0]
        assert ("checkpoints",) in first[0]
        alembic(url, "check")
        # The command line of the worker finds its app and the tables of the queue
        run_python(
            url, "-m", "procrastinate", "--app=app.flow.tasks.app", "healthchecks"
        )
