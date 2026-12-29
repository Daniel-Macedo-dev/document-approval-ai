"""Whom the record of changes names for what the API writes."""

import asyncio
import threading
import time
import uuid
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session as OrmSession
from sqlmodel import Session, col, create_engine, func, select, text

from app import history
from app.api.deps import get_db
from app.api.permissions import check_permission
from app.core import security
from app.core.config import settings
from app.flow import tasks
from app.initial_data import load_policies
from app.main import app
from app.models import DeniedAttempt, User
from tests.utils.scratch import add_case
from tests.utils.user import create_person, create_random_user

CROWD = 40
ASKING = 60  # more than the 40 threads of the pool

AUTHOR_OF_USER_CHANGE = text(
    "SELECT t.actor_id FROM activity a "
    "LEFT JOIN transaction t ON t.id = a.transaction_id "
    "WHERE a.table_name = 'user' AND a.verb = 'update' "
    "AND a.old_data ->> 'id' = :id AND a.changed_data ->> 'full_name' = :name"
)
AUTHORS_OF_CASE_CHANGES = text(
    "SELECT DISTINCT t.actor_id FROM activity a "
    "LEFT JOIN transaction t ON t.id = a.transaction_id "
    "WHERE a.table_name = 'work_case' AND a.verb = 'update' "
    "AND a.old_data ->> 'id' = :id"
)
# A refusal is not in activity: its author is that of the transaction that wrote it
AUTHOR_OF_REFUSAL = text(
    "SELECT t.actor_id FROM denied_attempt d "
    "JOIN transaction t ON xid(t.native_transaction_id) = d.xmin "
    "WHERE d.person_id = :id"
)


@pytest.fixture
def case_id(db: Session) -> Generator[uuid.UUID]:
    load_policies(db)
    case_id = add_case(db).id
    db.commit()
    yield case_id
    db.rollback()
    # The session ends by deleting every user, which the document would block
    db.connection().execute(text("TRUNCATE document, work_case CASCADE"))
    db.commit()


def headers_of(user: User) -> dict[str, str]:
    token = security.create_access_token(user.id, timedelta(minutes=5))
    return {"Authorization": f"Bearer {token}"}


def author_of(db: Session, user: User, name: str) -> str | None:
    row = db.connection().execute(
        AUTHOR_OF_USER_CHANGE, {"id": str(user.id), "name": name}
    )
    return row.scalar_one()


def test_a_change_through_the_application_shows_its_author(
    client: TestClient, db: Session
) -> None:
    user = create_random_user(db)

    r = client.patch(
        f"{settings.API_V1_STR}/users/me",
        headers=headers_of(user),
        json={"full_name": "Ana Teste"},
    )

    assert r.status_code == 200
    assert author_of(db, user, "Ana Teste") == str(user.id)


def test_a_refusal_is_written_by_the_person_refused(
    client: TestClient, db: Session
) -> None:
    person, headers = create_person(db)

    r = client.post(
        f"{settings.API_V1_STR}/cases/{uuid.uuid4()}/decisions", headers=headers
    )

    assert r.status_code == 403
    row = db.connection().execute(AUTHOR_OF_REFUSAL, {"id": person.id})
    assert row.scalar_one() == str(person.id)


@pytest.mark.parametrize(
    "method, path",
    [("POST", "/login/access-token"), ("GET", "/utils/health-check/")],
)
def test_a_public_route_is_nobodys_whoever_came_before(
    db: Session, method: str, path: str
) -> None:
    route = SimpleNamespace(path=path)
    request = Request({"type": "http", "method": method, "headers": [], "route": route})

    async def after_a_person() -> str:
        history.actor.set(str(uuid.uuid4()))  # left by an earlier request
        await check_permission(request, db)
        return history.actor.get()

    assert asyncio.run(after_a_person()) == "platform"


def test_a_job_after_a_persons_request_is_shown_as_the_platform(
    client: TestClient, db: Session, case_id: uuid.UUID
) -> None:
    user = create_random_user(db)
    r = client.patch(
        f"{settings.API_V1_STR}/users/me",
        headers=headers_of(user),
        json={"full_name": "Ana Teste"},
    )
    assert r.status_code == 200
    assert author_of(db, user, "Ana Teste") == str(user.id)

    tasks._give_up(case_id)  # what a job writes when it hands a case to a person

    written = db.connection().execute(AUTHORS_OF_CASE_CHANGES, {"id": str(case_id)})
    assert written.scalars().all() == ["platform"]


@contextmanager
def database_of_their_own(**pool: Any) -> Generator[Engine]:
    """Requests reach the database through an engine of their own."""
    own = create_engine(str(settings.DATABASE_URL), **pool)

    def own_db() -> Generator[Session]:
        with Session(own) as session:
            session.info["own"] = True
            yield session

    app.dependency_overrides[get_db] = own_db
    try:
        yield own
    finally:
        del app.dependency_overrides[get_db]
        own.dispose()


def test_more_refusals_than_connections_and_threads_are_all_recorded(
    client: TestClient, db: Session
) -> None:
    people = [create_person(db) for _ in range(ASKING)]

    def ask(headers: dict[str, str]) -> int:
        return client.get(f"{settings.API_V1_STR}/users/", headers=headers).status_code

    with (
        database_of_their_own(pool_size=1, max_overflow=0, pool_timeout=10) as narrow,
        narrow.connect() as held,  # the only connection
        ThreadPoolExecutor(max_workers=ASKING) as pool,
    ):
        answers = pool.map(ask, [headers for _, headers in people])
        time.sleep(1)  # until all of them wait, for a connection or for a thread
        held.close()
        assert list(answers) == [403] * ASKING

    ids = [person.id for person, _ in people]
    recorded = (
        select(func.count())
        .select_from(DeniedAttempt)
        .where(col(DeniedAttempt.person_id).in_(ids))
    )
    assert db.exec(recorded).one() == ASKING


@contextmanager
def all_at_once() -> Generator[None]:
    """
    Requests get a database of their own with room for all of them, and none
    writes before every one of them is logged in.
    """
    together = threading.Barrier(CROWD, timeout=30)

    def wait(session: OrmSession, *_: Any) -> None:
        if session.info.get("own"):
            together.wait()

    with database_of_their_own(pool_size=CROWD):
        # Ahead of every other listener, so before any author is read
        event.listen(OrmSession, "before_flush", wait, insert=True)
        try:
            yield
        finally:
            event.remove(OrmSession, "before_flush", wait)


def change_forty_names(client: TestClient, db: Session) -> list[bool]:
    """Forty people rename themselves at once. Is each line under its own name?"""
    users = [create_random_user(db) for _ in range(CROWD)]
    requests = [(headers_of(user), f"Person {user.id}") for user in users]

    with all_at_once(), ThreadPoolExecutor(max_workers=CROWD) as pool:
        answers = pool.map(
            lambda request: client.patch(
                f"{settings.API_V1_STR}/users/me",
                headers=request[0],
                json={"full_name": request[1]},
            ),
            requests,
        )
        assert [r.status_code for r in answers] == [200] * CROWD

    return [
        author_of(db, user, name) == str(user.id)
        for user, (_, name) in zip(users, requests, strict=True)
    ]


def test_forty_changes_at_the_same_time_keep_their_authors(
    client: TestClient, db: Session
) -> None:
    assert change_forty_names(client, db) == [True] * CROWD


def test_one_author_shared_by_all_requests_would_be_seen(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The proof that the test above can fail."""

    class Shared:
        value = "platform"

        def set(self, value: str) -> None:
            self.value = value

        def get(self) -> str:
            return self.value

    monkeypatch.setattr(history, "actor", Shared())

    assert change_forty_names(client, db).count(True) == 1
