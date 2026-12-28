from collections.abc import Generator

import pytest
from sqlalchemy import Engine
from sqlmodel import create_engine

from tests.utils.scratch import alembic, scratch_database


@pytest.fixture
def scratch_url() -> Generator[str]:
    with scratch_database() as url:
        yield url


@pytest.fixture
def database(scratch_url: str) -> Generator[Engine]:
    """A migrated database of its own."""
    alembic(scratch_url, "upgrade", "head")
    engine = create_engine(scratch_url)
    yield engine
    engine.dispose()
