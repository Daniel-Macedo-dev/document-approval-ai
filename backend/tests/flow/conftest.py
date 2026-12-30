"""A real database with the policies, the ERP server and the calls made to it."""

import faulthandler
import os
import uuid
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from sqlmodel import Session, col, delete, text

from app import crud
from app.core.config import settings
from app.core.db import engine
from app.flow import erp as erp_client
from app.initial_data import load_policies
from app.models import User, UserCreate
from tests.utils.erp import URL, ErpServer, running_erp
from tests.utils.scratch import APPLICATION
from tests.utils.utils import random_email, random_lower_string


class ErpCalls:
    """The calls made to the ERP, and which of them does not answer."""

    def __init__(self) -> None:
        self.made: list[tuple[str, dict[str, Any]]] = []
        self.fails_at: int | None = None  # 1 is the first call

    @property
    def tools(self) -> list[str]:
        return [tool for tool, _ in self.made]


@pytest.fixture(autouse=True)
def bounded_test(request: pytest.FixtureRequest) -> Generator[None]:
    """Ends the run, with the traceback of every thread, if a test never ends.

    For the waits that no timeout can interrupt: a blocked loop, a joined thread.
    """
    capture = request.config.pluginmanager.getplugin("capturemanager")
    with capture.global_and_fixture_disabled():
        stderr = os.dup(2)  # the real one: what is captured dies with the process
    faulthandler.dump_traceback_later(300, exit=True, file=stderr)
    yield
    faulthandler.cancel_dump_traceback_later()
    os.close(stderr)


@pytest.fixture(autouse=True)
def as_the_application() -> Generator[None]:
    """Every new connection has just the rights of the application's user: the
    engine's, the job queue's and the checkpointer's. libpq reads PGOPTIONS.

    A fixture of a wider scope, such as `libraries`, runs before this one, as the
    owner. A statement of a test that only the owner may run is made after
    SET LOCAL ROLE NONE.
    """
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PGOPTIONS", f"{os.environ['PGOPTIONS']} -c role={APPLICATION}")
        engine.dispose()
        yield
    engine.dispose()


@pytest.fixture(scope="module", autouse=True)
def policies() -> None:
    with Session(engine) as session:
        load_policies(session)


@pytest.fixture(autouse=True)
def erp_url(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    # The server runs on between tests, so a test without `erp` gets an address
    # where nothing listens: for it the ERP is unavailable
    url = URL if "erp" in request.fixturenames else "http://127.0.0.1:1/mcp"
    monkeypatch.setattr(settings, "ERP_URL", url)


@pytest.fixture
def files(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """An empty folder for the stored files."""
    monkeypatch.setattr(settings, "FILES_DIR", tmp_path)
    return tmp_path


@pytest.fixture
def erp() -> Generator[ErpServer]:
    yield from running_erp()


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> ErpCalls:
    seen = ErpCalls()
    real = erp_client.call

    async def call(tool: str, /, **arguments: Any) -> Any:
        seen.made.append((tool, arguments))
        if len(seen.made) == seen.fails_at:
            raise erp_client.ErpUnavailable(tool)
        return await real(tool, **arguments)

    monkeypatch.setattr(erp_client, "call", call)
    return seen


@pytest.fixture
def sender() -> Generator[uuid.UUID]:
    """Who sent the stored cases. All that a test stores goes away with them."""
    with Session(engine) as session:
        user = UserCreate(email=random_email(), password=random_lower_string())
        user_id = crud.create_user(session=session, user_create=user).id
    yield user_id
    with Session(engine) as session:
        session.connection().execute(text("SET LOCAL lock_timeout = '10s'"))
        session.connection().execute(text("SET LOCAL ROLE NONE"))  # to TRUNCATE
        session.connection().execute(
            text("TRUNCATE document, work_case, sheet_layout CASCADE")
        )
        session.exec(delete(User).where(col(User.id) == user_id))
        session.commit()


@pytest.fixture
def session(sender: uuid.UUID) -> Generator[Session]:  # noqa: ARG001
    # Asking for the sender closes this session before the clean-up
    with Session(engine) as session:
        yield session
