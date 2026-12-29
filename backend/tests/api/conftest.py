from collections.abc import Generator

import pytest
from sqlmodel import Session, create_engine

from app.api.deps import get_db
from app.main import app
from tests.utils.scratch import alembic, scratch_database


@pytest.fixture
def scratch() -> Generator[Session]:
    """A database of its own that the routes use too, for what would stay behind."""
    with scratch_database() as url:
        alembic(url, "upgrade", "head")
        engine = create_engine(url)

        def get_scratch_db() -> Generator[Session]:
            with Session(engine) as session:
                yield session

        app.dependency_overrides[get_db] = get_scratch_db
        try:
            with Session(engine) as session:
                yield session
        finally:
            del app.dependency_overrides[get_db]
            engine.dispose()
