"""More requests than database connections wait their turn."""

import asyncio
import threading
from collections import Counter
from collections.abc import Awaitable, Callable, Generator
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine, text
from starlette.types import Message, Scope

from app.api import deps, permissions
from app.api.routes import users
from app.core import db as db_module
from app.core.config import settings
from app.main import app
from app.models import User
from app.statuses import Role
from tests.utils.user import create_person

API = settings.API_V1_STR
AT_ONCE = 100
# More than the 40 threads of the pool and the places together
BURST = 60
SECONDS = 10
POOL_SECONDS = 5  # what a request waits for a connection
# A refusal is not in activity: its author is that of the transaction that wrote it
AUTHORS_OF_REFUSALS = text(
    "SELECT t.actor_id FROM denied_attempt d "
    "JOIN transaction t ON xid(t.native_transaction_id) = d.xmin "
    "WHERE d.person_id = :id"
)


@pytest.fixture
def narrow(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Generator[None]:
    """The real `get_db`, with 2 places (or those asked) and as many connections."""
    places: int = getattr(request, "param", 2)
    engine = create_engine(
        str(settings.DATABASE_URL),
        pool_size=places,
        max_overflow=0,
        pool_timeout=POOL_SECONDS,
    )
    monkeypatch.setattr(deps, "engine", engine)
    monkeypatch.setattr(db_module, "PLACES", places, raising=False)
    yield
    engine.dispose()


def asgi_client() -> httpx.AsyncClient:
    """Requests in the event loop of the test, so that they can be cancelled."""
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.usefixtures("narrow")
def test_a_hundred_requests_at_once_are_all_answered(db: Session) -> None:
    _, headers = create_person(db)

    with TestClient(app, raise_server_exceptions=False) as client:

        def ask(_: int) -> int:
            return client.get(f"{API}/users/me", headers=headers).status_code

        with ThreadPoolExecutor(max_workers=AT_ONCE) as pool:
            answers = Counter(pool.map(ask, range(AT_ONCE)))

    assert answers == {200: AT_ONCE}


@pytest.mark.usefixtures("narrow")
def test_a_hundred_refusals_at_once_are_each_recorded_by_their_author(
    db: Session,
) -> None:
    people = [create_person(db) for _ in range(20)]
    other, _ = create_person(db)
    path = f"{API}/users/{other.id}"
    requests = [headers for _, headers in people] * 5

    with TestClient(app, raise_server_exceptions=False) as client:

        def ask(headers: dict[str, str]) -> int:
            return client.get(path, headers=headers).status_code

        with ThreadPoolExecutor(max_workers=AT_ONCE) as pool:
            answers = Counter(pool.map(ask, requests))

    assert answers == {403: AT_ONCE}
    for person, _ in people:
        rows = db.connection().execute(AUTHORS_OF_REFUSALS, {"id": person.id})
        assert rows.scalars().all() == [str(person.id)] * 5


def burst_then_one(
    send: Callable[[httpx.AsyncClient], Awaitable[httpx.Response]],
    headers: dict[str, str],
) -> tuple[Counter[int], int]:
    """The answers to a burst, and to an ordinary request that comes after it."""

    async def run() -> tuple[Counter[int], int]:
        async with asgi_client() as client:
            burst = await asyncio.gather(*(send(client) for _ in range(BURST)))
            after = await client.get(f"{API}/users/me", headers=headers)
        return Counter(r.status_code for r in burst), after.status_code

    # A place that does not come back ends here, instead of hanging
    return asyncio.run(asyncio.wait_for(run(), SECONDS))


@pytest.mark.usefixtures("narrow")
def test_refused_requests_give_their_places_back(db: Session) -> None:
    _, headers = create_person(db)

    answers, after = burst_then_one(
        lambda client: client.get(f"{API}/users/", headers=headers), headers
    )

    assert answers == {403: BURST}
    assert after == 200


@pytest.mark.usefixtures("narrow")
def test_requests_that_end_in_an_error_give_their_places_back(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, headers = create_person(db, Role.administrator)
    raised: list[None] = []

    def broken(*_: object) -> None:
        raised.append(None)
        raise RuntimeError("broken on purpose")

    monkeypatch.setattr(users, "verify_password", broken)
    body = {"current_password": "old-password", "new_password": "new-password"}

    answers, after = burst_then_one(
        lambda client: client.patch(
            f"{API}/users/me/password", headers=headers, json=body
        ),
        headers,
    )

    assert answers == {500: BURST}
    assert len(raised) == BURST  # each had its session and got as far as the route
    assert after == 200


@pytest.mark.usefixtures("narrow")
def test_requests_given_up_by_their_client_give_their_places_back(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, headers = create_person(db)
    inside: list[None] = []
    go_on = threading.Event()
    real = deps.read_user  # the same function that `permissions` calls

    def held(session: Session, token: str) -> User:
        user = real(session, token)
        inside.append(None)
        go_on.wait(SECONDS)
        return user

    monkeypatch.setattr(permissions, "read_user", held)

    async def run() -> int:
        async with asgi_client() as client:

            async def ask() -> int:
                r = await client.get(f"{API}/users/me", headers=headers)
                return r.status_code

            tasks = [asyncio.create_task(ask()) for _ in range(BURST)]
            while len(inside) < 2:  # these hold the places, the others wait
                await asyncio.sleep(0.01)
            await asyncio.sleep(0.2)
            for task in tasks:
                task.cancel()
            go_on.set()
            ended = await asyncio.gather(*tasks, return_exceptions=True)
            assert all(isinstance(end, asyncio.CancelledError) for end in ended)
            return await ask()

    try:
        # Less than POOL_SECONDS: nobody may be left waiting for a connection
        assert asyncio.run(asyncio.wait_for(run(), POOL_SECONDS - 1)) == 200
    finally:
        go_on.set()


@pytest.mark.parametrize("narrow", [1], indirect=True)
@pytest.mark.usefixtures("narrow")
def test_a_client_that_reads_slowly_holds_no_place(db: Session) -> None:
    _, headers = create_person(db)
    path = f"{API}/users/me"
    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"authorization", headers["Authorization"].encode())],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }

    async def run() -> int:
        answering = asyncio.Event()
        read_on = asyncio.Event()

        async def receive() -> Message:
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message: Message) -> None:
            if message["type"] == "http.response.start":
                answering.set()
                await read_on.wait()  # the client does not read further yet

        slow = asyncio.create_task(app(scope, receive, send))
        try:
            await answering.wait()
            async with asgi_client() as client:
                r = await client.get(path, headers=headers)
            return r.status_code
        finally:
            read_on.set()
            await slow

    assert asyncio.run(asyncio.wait_for(run(), SECONDS)) == 200
