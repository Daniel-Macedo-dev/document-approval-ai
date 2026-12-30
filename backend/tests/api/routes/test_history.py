import uuid
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, col, delete, text

from app import history
from app.core.config import settings
from app.core.db import engine
from app.models import Decision, DeniedAttempt, Document, User, WorkCase
from app.statuses import Action, CaseStatus, Role, change_status
from tests.api.test_authors import database_of_their_own, logged_in_as
from tests.flow.make import stored_case
from tests.utils.scratch import APPLICATION, application_url
from tests.utils.user import create_person

NewCase = Callable[[uuid.UUID], uuid.UUID]


@pytest.fixture
def new_case(db: Session) -> Generator[NewCase]:
    """
    Makes a case of a sender. It is taken away with its rows afterwards: the
    session ends by deleting every user, which these rows would block.
    """
    made: list[tuple[uuid.UUID, uuid.UUID]] = []

    def new(sender: uuid.UUID) -> uuid.UUID:
        case = stored_case(db, sender, None)
        made.append((case.id, case.document_id))
        return case.id

    yield new
    db.rollback()
    for case_id, document_id in made:
        db.exec(delete(Decision).where(col(Decision.case_id) == case_id))
        db.exec(delete(DeniedAttempt).where(col(DeniedAttempt.case_id) == case_id))
        db.exec(delete(WorkCase).where(col(WorkCase.id) == case_id))
        db.exec(delete(Document).where(col(Document.id) == document_id))
    db.commit()


def start_of(year: int) -> datetime:
    return datetime(year, 1, 1, tzinfo=UTC)


def decision(
    case_id: uuid.UUID, person_id: uuid.UUID, year: int, reason: str
) -> Decision:
    return Decision(
        case_id=case_id,
        action=Action.reject,
        reason=reason,
        person_id=person_id,
        decided_at=start_of(year),
        seen_fingerprint="0" * 64,
    )


def refused_attempt(
    case_id: uuid.UUID, person_id: uuid.UUID, year: int, action: str, reason: str
) -> DeniedAttempt:
    return DeniedAttempt(
        at=start_of(year),
        person_id=person_id,
        action=action,
        case_id=case_id,
        reason=reason,
    )


def person_called(
    db: Session, name: str | None, role: Role = Role.sender
) -> tuple[User, dict[str, str]]:
    user, headers = create_person(db, role)
    user.full_name = name
    db.add(user)
    db.commit()
    return user, headers


@contextmanager
def acting_as(person_id: uuid.UUID) -> Generator[None]:
    """What is written inside is recorded as written by this person."""
    token = history.actor.set(str(person_id))
    try:
        yield
    finally:
        history.actor.reset(token)


def move(db: Session, case_id: uuid.UUID, status: CaseStatus) -> None:
    """Also commits what the session still holds, in the same transaction."""
    change_status(db, db.get_one(WorkCase, case_id), status)
    db.commit()


def url(case_id: uuid.UUID) -> str:
    return f"{settings.API_V1_STR}/cases/{case_id}/history"


def history_of(
    client: TestClient, headers: dict[str, str], case_id: uuid.UUID
) -> list[dict[str, Any]]:
    r = client.get(url(case_id), headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def entry(
    event: str, person: str | None, actor: str = "person", **values: str
) -> dict[str, Any]:
    empty = dict.fromkeys(["from", "to", "action", "reason"])
    return {"event": event, "person": person, "actor": actor, **empty, **values}


def received(person: str | None, actor: str = "person") -> dict[str, Any]:
    return entry("received", person, actor, to="received")


def moved(
    person: str | None, old: str, new: str, actor: str = "person"
) -> dict[str, Any]:
    return entry("status_changed", person, actor, **{"from": old, "to": new})


def without_time(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in e.items() if k != "at"} for e in entries]


def times(entries: list[dict[str, Any]]) -> list[datetime]:
    return [datetime.fromisoformat(e["at"]) for e in entries]


def test_the_history_tells_a_case_from_its_arrival_to_its_decision(
    client: TestClient, db: Session, new_case: NewCase
) -> None:
    sender, _ = person_called(db, "Ana Teste")
    refused, _ = person_called(db, "Caio Teste", Role.approver)
    decider, headers = person_called(db, "Bia Teste", Role.reviewer)
    with acting_as(sender.id):
        case_id = new_case(sender.id)
    move(db, case_id, CaseStatus.reading)
    move(db, case_id, CaseStatus.checking)
    move(db, case_id, CaseStatus.waiting_review)
    with acting_as(refused.id):
        db.add(
            DeniedAttempt(
                person_id=refused.id,
                action=Action.approve,
                case_id=case_id,
                reason="not_allowed",
            )
        )
        db.commit()
    with acting_as(decider.id):
        db.add(
            Decision(
                case_id=case_id,
                action=Action.reject,
                reason="Wrong supplier",
                person_id=decider.id,
                seen_fingerprint="0" * 64,
            )
        )
        move(db, case_id, CaseStatus.rejected)

    entries = history_of(client, headers, case_id)

    assert without_time(entries) == [
        received("Ana Teste"),
        moved(None, "received", "reading", "platform"),
        moved(None, "reading", "checking", "platform"),
        moved(None, "checking", "waiting_review", "platform"),
        entry("denied", "Caio Teste", action="approve", reason="not_allowed"),
        entry("decision", "Bia Teste", action="reject", reason="Wrong supplier"),
        moved("Bia Teste", "waiting_review", "rejected"),
    ]
    assert times(entries) == sorted(times(entries))


def test_the_history_tells_who_was_behind_each_change_of_status(
    client: TestClient, db: Session, new_case: NewCase
) -> None:
    sender, headers = person_called(db, "Ana Teste")
    case_id, other_id = new_case(sender.id), new_case(sender.id)
    move(db, case_id, CaseStatus.reading)
    with engine.begin() as connection:  # as psql would
        connection.execute(
            text("UPDATE work_case SET status = 'checking' WHERE id = :id"),
            {"id": case_id},
        )
    with acting_as(uuid.uuid4()):  # an account that is no longer there
        move(db, case_id, CaseStatus.waiting_review)
    move(db, other_id, CaseStatus.reading)
    db.get_one(WorkCase, case_id).order_number = "PO-1"  # not a change of status
    db.commit()

    entries = history_of(client, headers, case_id)

    assert without_time(entries) == [
        received(None, "platform"),
        moved(None, "received", "reading", "platform"),
        moved(None, "reading", "checking", "unknown"),
        moved(None, "checking", "waiting_review"),
    ]
    for at in times(entries):
        assert abs(datetime.now(UTC) - at) < timedelta(minutes=5)


@pytest.mark.parametrize("name", [None, ""])
def test_a_person_with_no_name_is_not_shown_by_their_email(
    client: TestClient, db: Session, new_case: NewCase, name: str | None
) -> None:
    person, headers = person_called(db, name, Role.reviewer)
    with acting_as(person.id):
        case_id = new_case(person.id)
        move(db, case_id, CaseStatus.reading)
    db.add_all(
        [
            decision(case_id, person.id, 2100, "Wrong supplier"),
            refused_attempt(case_id, person.id, 2101, Action.approve, "not_allowed"),
        ]
    )
    db.commit()

    r = client.get(url(case_id), headers=headers)

    assert r.status_code == 200, r.text
    assert "@" not in r.text
    assert without_time(r.json()) == [
        received(None),
        moved(None, "received", "reading"),
        entry("decision", None, action="reject", reason="Wrong supplier"),
        entry("denied", None, action="approve", reason="not_allowed"),
    ]


def test_the_history_is_read_as_the_application_user(
    client: TestClient, db: Session, new_case: NewCase
) -> None:
    sender, headers = person_called(db, "Ana Teste")
    with acting_as(sender.id):
        case_id = new_case(sender.id)
        move(db, case_id, CaseStatus.reading)

    with database_of_their_own(application_url(str(settings.DATABASE_URL))) as own:
        assert logged_in_as(own) == APPLICATION
        entries = history_of(client, headers, case_id)

    assert without_time(entries) == [
        received("Ana Teste"),
        moved("Ana Teste", "received", "reading"),
    ]


def test_the_history_holds_the_decisions_and_refusals_of_one_case_oldest_first(
    client: TestClient, db: Session, new_case: NewCase
) -> None:
    sender, _ = create_person(db)
    decider, headers = person_called(db, "Bia Teste", Role.reviewer)
    refused, _ = create_person(db, Role.approver)
    case_id, other_id = new_case(sender.id), new_case(sender.id)
    columns = "PUT /cases/{id}/sheet-columns"
    db.add_all(
        [
            decision(case_id, decider.id, 2001, "Wrong supplier"),
            refused_attempt(case_id, refused.id, 2002, columns, "not_allowed"),
            refused_attempt(case_id, refused.id, 2000, Action.approve, "above_limit"),
            decision(other_id, decider.id, 2000, "Of the other case"),
            refused_attempt(other_id, refused.id, 2001, Action.approve, "not_allowed"),
        ]
    )
    db.commit()

    entries = history_of(client, headers, case_id)

    assert without_time(entries) == [
        entry("denied", None, action="approve", reason="above_limit"),
        entry("decision", "Bia Teste", action="reject", reason="Wrong supplier"),
        entry("denied", None, reason="not_allowed"),
        received(None, "platform"),  # stored now, after the years above
    ]
    assert times(entries)[:3] == [start_of(2000), start_of(2001), start_of(2002)]


def test_a_sender_gets_the_history_of_their_own_cases_only(
    client: TestClient, db: Session, new_case: NewCase
) -> None:
    sender, headers = create_person(db)
    _, others_headers = create_person(db)
    decider, _ = create_person(db, Role.reviewer)
    case_id = new_case(sender.id)
    db.add(decision(case_id, decider.id, 2000, "Wrong supplier"))
    db.commit()

    assert without_time(history_of(client, headers, case_id)) == [
        entry("decision", None, action="reject", reason="Wrong supplier"),
        received(None, "platform"),
    ]

    r = client.get(url(case_id), headers=others_headers)

    assert r.status_code == 403
    assert r.json()["code"] == "not_found"


def test_the_history_of_an_unknown_case_is_not_found(
    client: TestClient, normal_user_token_headers: dict[str, str]
) -> None:
    r = client.get(url(uuid.uuid4()), headers=normal_user_token_headers)

    assert r.status_code == 403
    assert r.json()["code"] == "not_found"
