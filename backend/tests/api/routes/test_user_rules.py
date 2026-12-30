"""The role alone says who is an administrator, and only an approver has a level.
One active administrator always stays, and a person with a history is not deleted.
"""

import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlmodel import Session, col, func, select, text

from app import crud
from app.core.config import settings
from app.models import (
    Decision,
    DeniedAttempt,
    Document,
    SheetLayout,
    User,
)
from app.statuses import Action, DocumentType, Role
from tests.utils.scratch import add_case
from tests.utils.user import create_person
from tests.utils.utils import random_email, random_lower_string

USERS = f"{settings.API_V1_STR}/users/"
HAS_HISTORY = {
    "code": "has_history",
    "detail": "This user has history and cannot be deleted. Switch the account off.",
}
WAITING = text(
    "SELECT count(*) FROM pg_stat_activity"
    " WHERE wait_event_type = 'Lock' AND datname = current_database()"
)
DECISION_LOCK = text("SELECT pg_advisory_xact_lock(1)")
WRONG_LEVELS = [
    {"role": "approver"},
    {"role": "approver", "approval_level": None},
    {"role": "approver", "approval_level": 0},
    {"role": "approver", "approval_level": 3},
    {"approval_level": 1},
    {"role": "reviewer", "approval_level": 2},
    {"role": "administrator", "approval_level": 1},
]


def test_a_new_user_is_an_active_sender(client: TestClient, db: Session) -> None:
    _, administrator = create_person(db, Role.administrator)
    body = {"email": random_email(), "password": random_lower_string()}

    user = client.post(USERS, headers=administrator, json=body).json()

    assert (user["role"], user["approval_level"], user["is_active"]) == (
        "sender",
        None,
        True,
    )


@pytest.mark.parametrize("values", WRONG_LEVELS)
def test_a_user_cannot_be_created_with_a_level_that_does_not_fit(
    client: TestClient, db: Session, values: dict[str, object]
) -> None:
    _, administrator = create_person(db, Role.administrator)
    email = random_email()
    body = {"email": email, "password": random_lower_string(), **values}

    r = client.post(USERS, headers=administrator, json=body)

    assert r.status_code == 422
    assert crud.get_user_by_email(session=db, email=email) is None


@pytest.mark.parametrize("values", [*WRONG_LEVELS, {"role": None}])
def test_a_user_cannot_be_updated_to_a_level_that_does_not_fit(
    client: TestClient, db: Session, values: dict[str, object]
) -> None:
    _, administrator = create_person(db, Role.administrator)
    person, _ = create_person(db)

    r = client.patch(f"{USERS}{person.id}", headers=administrator, json=values)

    assert r.status_code == 422
    db.refresh(person)
    assert (person.role, person.approval_level) == (Role.sender, None)


def test_the_level_follows_the_role_through_updates(
    client: TestClient, db: Session
) -> None:
    _, administrator = create_person(db, Role.administrator)
    person, _ = create_person(db)

    def change(body: dict[str, object]) -> tuple[int, str, int | None]:
        r = client.patch(f"{USERS}{person.id}", headers=administrator, json=body)
        db.refresh(person)
        return r.status_code, person.role, person.approval_level

    assert change({"role": "approver", "approval_level": 2}) == (200, "approver", 2)
    assert change({"full_name": "Kept"}) == (200, "approver", 2)
    assert change({"role": "approver"}) == (200, "approver", 2)
    assert change({"approval_level": 1}) == (200, "approver", 1)
    assert change({"approval_level": None}) == (422, "approver", 1)
    assert change({"role": "reviewer", "approval_level": 1}) == (422, "approver", 1)
    assert change({"role": "reviewer"}) == (200, "reviewer", None)


@pytest.mark.parametrize("role", [r for r in Role if r != Role.administrator])
def test_a_role_sent_by_a_non_administrator_changes_nothing(
    client: TestClient, db: Session, role: Role
) -> None:
    person, headers = create_person(db, role)
    level = person.approval_level
    power = {"role": "administrator", "approval_level": None, "is_superuser": True}
    new = {"email": random_email(), "password": random_lower_string()}

    me = client.patch(f"{USERS}me", headers=headers, json=power)
    own = client.patch(f"{USERS}{person.id}", headers=headers, json=power)
    other = client.post(USERS, headers=headers, json={**new, **power})
    # A valid body: a level 1 approver asks for level 2
    higher = {"role": "approver", "approval_level": 2}
    higher_me = client.patch(f"{USERS}me", headers=headers, json=higher)
    higher_own = client.patch(f"{USERS}{person.id}", headers=headers, json=higher)

    assert (me.status_code, own.status_code, other.status_code) == (200, 403, 403)
    assert (higher_me.status_code, higher_own.status_code) == (200, 403)
    db.refresh(person)
    assert (person.role, person.approval_level) == (role, level)
    assert crud.get_user_by_email(session=db, email=new["email"]) is None
    assert client.get(USERS, headers=headers).status_code == 403


def test_a_login_made_before_a_role_change_follows_the_new_role(
    client: TestClient, db: Session
) -> None:
    _, administrator = create_person(db, Role.administrator)
    person, headers = create_person(db)

    for role, status in (("sender", 403), ("administrator", 200), ("reviewer", 403)):
        r = client.patch(
            f"{USERS}{person.id}", headers=administrator, json={"role": role}
        )
        assert r.status_code == 200
        assert client.get(USERS, headers=headers).status_code == status


@pytest.mark.parametrize("own", [False, True])
@pytest.mark.parametrize("field", ["is_active", "role", "email", "password"])
def test_a_field_that_cannot_be_empty_refuses_null(
    client: TestClient, db: Session, field: str, own: bool
) -> None:
    administrator, headers = create_person(db, Role.administrator)
    person = administrator if own else create_person(db)[0]

    def stored() -> tuple[object, ...]:
        db.refresh(person)
        return (
            person.email,
            person.is_active,
            person.role,
            person.hashed_password,
            person.full_name,
        )

    before = stored()
    body = {"full_name": "Changed Name", field: None}

    r = client.patch(f"{USERS}{person.id}", headers=headers, json=body)

    assert r.status_code == 422
    assert stored() == before


def test_nobody_empties_their_own_email(client: TestClient, db: Session) -> None:
    person, headers = create_person(db)
    email = person.email
    body = {"full_name": "Changed Name", "email": None}

    r = client.patch(f"{USERS}me", headers=headers, json=body)

    assert r.status_code == 422
    db.refresh(person)
    assert (person.email, person.full_name) == (email, None)


def engine_of(session: Session) -> Engine:
    engine = session.get_bind()
    assert isinstance(engine, Engine)
    return engine


def wait_until_waiting(engine: Engine, requests: int) -> None:
    """Returns when that many sessions of this database wait for a lock."""
    deadline = time.monotonic() + 20
    # Outside a transaction, which would keep showing what it saw first
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as watcher:
        while watcher.execute(WAITING).scalar_one() < requests:
            assert time.monotonic() < deadline, f"not {requests} requests wait"
            time.sleep(0.05)


@pytest.mark.parametrize("change", [{"is_active": False}, {"role": "sender"}])
def test_of_two_administrators_who_remove_each_other_one_stays(
    client: TestClient, scratch: Session, change: dict[str, object]
) -> None:
    first, first_headers = create_person(scratch, Role.administrator)
    second, second_headers = create_person(scratch, Role.administrator)
    clicks = [
        (f"{USERS}{second.id}", first_headers),
        (f"{USERS}{first.id}", second_headers),
    ]
    engine = engine_of(scratch)

    # The holder is closed first, so a failure here cannot leave a request waiting
    with ThreadPoolExecutor(2) as pool, Session(engine) as holder:
        # Both requests are logged in and inside before either changes anything
        holder.exec(
            select(User.id).where(User.role == Role.administrator).with_for_update()
        ).all()
        made = [
            pool.submit(client.patch, url, headers=headers, json=change)
            for url, headers in clicks
        ]
        wait_until_waiting(engine, 2)
        holder.rollback()
        answers = [click.result(timeout=60) for click in made]

    assert sorted(answer.status_code for answer in answers) == [200, 403]
    active = (
        select(func.count())
        .select_from(User)
        .where(User.role == Role.administrator, col(User.is_active))
    )
    assert scratch.exec(active).one() == 1


def test_the_same_delete_sent_twice_finds_nobody_the_second_time(
    client: TestClient, scratch: Session
) -> None:
    _, headers = create_person(scratch, Role.administrator)
    person, _ = create_person(scratch)
    url = f"{USERS}{person.id}"
    engine = engine_of(scratch)

    with ThreadPoolExecutor(2) as pool, Session(engine) as holder:
        holder.connection().execute(DECISION_LOCK)
        made = [pool.submit(client.delete, url, headers=headers) for _ in range(2)]
        wait_until_waiting(engine, 2)
        holder.rollback()
        answers = [click.result(timeout=60) for click in made]

    assert sorted(answer.status_code for answer in answers) == [200, 404]


def decision_of(session: Session, person_id: uuid.UUID) -> Decision:
    return Decision(
        case_id=add_case(session).id,
        action=Action.reject,
        reason="Invented",
        person_id=person_id,
        seen_fingerprint="seen",
    )


def history_row(session: Session, kind: str, person_id: uuid.UUID) -> None:
    """A row of another table that names the person."""
    if kind == "denied_attempt":
        session.add(
            DeniedAttempt(person_id=person_id, action="GET /x", reason="not_allowed")
        )
    elif kind == "decision":
        session.add(decision_of(session, person_id))
    elif kind == "document":
        session.add(
            Document(
                fingerprint="0" * 64,
                type=DocumentType.invoice,
                file_name="document.pdf",
                uploaded_by=person_id,
                pages_received=1,
            )
        )
    else:
        session.add(
            SheetLayout(
                supplier_cnpj="00000014000100",
                header_fingerprint="columns",
                columns={},
                confirmed_by=person_id,
            )
        )
    session.commit()


def refused_for_history(
    client: TestClient,
    session: Session,
    headers: dict[str, str],
    person_id: uuid.UUID,
) -> None:
    denials = select(func.count()).select_from(DeniedAttempt)
    before = session.exec(denials).one()

    r = client.delete(f"{USERS}{person_id}", headers=headers)

    assert (r.status_code, r.json()) == (403, HAS_HISTORY)
    assert session.get(User, person_id, populate_existing=True) is not None
    assert session.exec(denials).one() == before


@pytest.mark.parametrize(
    "kind", ["denied_attempt", "decision", "document", "sheet_layout"]
)
def test_a_person_named_in_another_table_is_not_deleted(
    client: TestClient, scratch: Session, kind: str
) -> None:
    _, headers = create_person(scratch, Role.administrator)
    person, _ = create_person(scratch, Role.reviewer)
    person_id = person.id
    history_row(scratch, kind, person_id)

    refused_for_history(client, scratch, headers, person_id)


def test_a_person_named_only_in_the_record_of_changes_is_not_deleted(
    client: TestClient, scratch: Session
) -> None:
    _, headers = create_person(scratch, Role.administrator)
    person, person_headers = create_person(scratch)
    person_id = person.id
    body = {"full_name": "Ana Teste"}
    r = client.patch(f"{USERS}me", headers=person_headers, json=body)
    assert r.status_code == 200

    refused_for_history(client, scratch, headers, person_id)


def test_a_decision_saved_before_the_delete_keeps_the_person(
    client: TestClient, scratch: Session
) -> None:
    _, headers = create_person(scratch, Role.administrator)
    person, _ = create_person(scratch, Role.reviewer)
    person_id = person.id
    engine = engine_of(scratch)

    with ThreadPoolExecutor(1) as pool, Session(engine) as holder:
        holder.connection().execute(DECISION_LOCK)
        holder.add(decision_of(holder, person_id))
        holder.flush()
        delete = pool.submit(client.delete, f"{USERS}{person_id}", headers=headers)
        wait_until_waiting(engine, 1)
        holder.commit()
        answer = delete.result(timeout=60)

    assert (answer.status_code, answer.json()) == (403, HAS_HISTORY)
    assert scratch.get(User, person_id, populate_existing=True) is not None


def test_a_decision_that_comes_after_the_delete_has_no_account(
    client: TestClient, scratch: Session
) -> None:
    _, headers = create_person(scratch, Role.administrator)
    person, person_headers = create_person(scratch, Role.reviewer)
    person_id = person.id
    case_id = add_case(scratch).id
    scratch.commit()
    url = f"{settings.API_V1_STR}/cases/{case_id}/decisions"
    body = {"action": "reject", "reason": "Invented", "seen_fingerprint": "seen"}
    engine = engine_of(scratch)

    with ThreadPoolExecutor(2) as pool, Session(engine) as holder:
        holder.connection().execute(DECISION_LOCK)
        delete = pool.submit(client.delete, f"{USERS}{person_id}", headers=headers)
        wait_until_waiting(engine, 1)  # first in line for the lock
        decision = pool.submit(client.post, url, headers=person_headers, json=body)
        wait_until_waiting(engine, 2)
        holder.rollback()
        deleted, decided = delete.result(timeout=60), decision.result(timeout=60)

    assert deleted.status_code == 200
    assert (decided.status_code, decided.json()) == (
        401,
        {"detail": "Could not validate credentials"},
    )
    assert scratch.exec(select(func.count()).select_from(Decision)).one() == 0
