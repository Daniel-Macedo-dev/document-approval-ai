import uuid
from collections.abc import Callable, Generator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, col, delete

from app.core.config import settings
from app.models import Decision, DeniedAttempt, Document, WorkCase
from app.statuses import Action, Role
from tests.flow.make import stored_case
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


def url(case_id: uuid.UUID) -> str:
    return f"{settings.API_V1_STR}/cases/{case_id}/history"


def history_of(
    client: TestClient, headers: dict[str, str], case_id: uuid.UUID
) -> list[dict[str, Any]]:
    r = client.get(url(case_id), headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def entry(event: str, person: str, **values: str) -> dict[str, Any]:
    empty = dict.fromkeys(["from", "to", "action", "reason"])
    return {"event": event, "person": person, **empty, **values}


def without_time(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in e.items() if k != "at"} for e in entries]


def test_the_history_holds_the_decisions_and_refusals_of_one_case_oldest_first(
    client: TestClient, db: Session, new_case: NewCase
) -> None:
    sender, _ = create_person(db)
    decider, headers = create_person(db, Role.reviewer)
    refused, _ = create_person(db, Role.approver)
    decider.full_name = "Bia Teste"
    db.add(decider)
    db.commit()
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
        entry("denied", refused.email, action="approve", reason="above_limit"),
        entry("decision", "Bia Teste", action="reject", reason="Wrong supplier"),
        entry("denied", refused.email, reason="not_allowed"),
    ]
    assert [datetime.fromisoformat(e["at"]) for e in entries] == [
        start_of(2000),
        start_of(2001),
        start_of(2002),
    ]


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
        entry("decision", decider.email, action="reject", reason="Wrong supplier")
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
