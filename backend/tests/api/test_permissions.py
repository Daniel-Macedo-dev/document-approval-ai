"""Who may call each route, and what is recorded when someone may not."""

import uuid
from collections.abc import Generator

import pytest
from fastapi import APIRouter, FastAPI, Request
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient
from sqlmodel import Session, col, delete, func, select

from app.api.deps import CurrentUser, SessionDep
from app.api.main import join
from app.api.permissions import PERMISSIONS, refuse
from app.api.refusal import RefusalRoute
from app.core.config import settings
from app.main import app
from app.models import DeniedAttempt, Document, User, WorkCase
from app.statuses import Role
from tests.flow.make import stored_case
from tests.utils.user import create_person

API = settings.API_V1_STR
OWN_RULE = "Super users are not allowed to delete themselves"
EVERYONE = set(Role)
DECIDERS = {Role.reviewer, Role.approver}
ADMIN = {Role.administrator}
# None: public, no login needed
ACCESS: dict[tuple[str, str], set[Role] | None] = {
    ("POST", "/login/access-token"): None,
    ("GET", "/utils/health-check/"): None,
    ("POST", "/login/test-token"): EVERYONE,
    ("GET", "/users/me"): EVERYONE,
    ("PATCH", "/users/me"): EVERYONE,
    ("PATCH", "/users/me/password"): EVERYONE,
    ("DELETE", "/users/me"): EVERYONE,
    ("GET", "/users/{user_id}"): EVERYONE,
    ("GET", "/users/"): ADMIN,
    ("POST", "/users/"): ADMIN,
    ("PATCH", "/users/{user_id}"): ADMIN,
    ("DELETE", "/users/{user_id}"): ADMIN,
    ("POST", "/documents"): {Role.sender},
    ("GET", "/documents/{id}/file"): EVERYONE,
    ("GET", "/cases"): EVERYONE,
    ("GET", "/cases/{id}"): EVERYONE,
    ("GET", "/cases/{id}/history"): EVERYONE,
    ("POST", "/cases/{id}/decisions"): DECIDERS,
    ("PUT", "/cases/{id}/sheet-columns"): {Role.reviewer},
    ("GET", "/metrics"): DECIDERS | ADMIN,
    ("GET", "/policy-limits"): ADMIN,
    ("PUT", "/policy-limits"): ADMIN,
}
# From the app, not the OpenAPI document, which a route can stay out of
ROUTES = {
    (method, context.path.removeprefix(API))
    for context in iter_route_contexts(app.routes)
    if isinstance(context.original_route, APIRoute)
    for method in context.methods
}


def denied(db: Session, person: User) -> list[tuple[str, str, uuid.UUID | None]]:
    rows = db.exec(
        select(DeniedAttempt)
        .where(DeniedAttempt.person_id == person.id)
        .order_by(col(DeniedAttempt.at))
    ).all()
    return [(row.action, row.reason, row.case_id) for row in rows]


@pytest.fixture
def case_id(db: Session) -> Generator[uuid.UUID]:
    sender, _ = create_person(db)
    case = stored_case(db, sender.id, None)
    case_id, document_id = case.id, case.document_id
    yield case_id
    db.exec(delete(DeniedAttempt).where(col(DeniedAttempt.case_id) == case_id))
    db.exec(delete(WorkCase).where(col(WorkCase.id) == case_id))
    db.exec(delete(Document).where(col(Document.id) == document_id))
    db.commit()


def test_every_route_has_its_line() -> None:
    assert ROUTES == set(PERMISSIONS) == set(ACCESS)


def test_every_route_is_tried_with_every_role(client: TestClient, db: Session) -> None:
    people = {role: create_person(db, role) for role in Role}
    wrong = []
    for (method, path), allowed in ACCESS.items():
        for role in (None, *Role):
            user, headers = None, {}
            if role:
                # A delete may remove who asks: each one has a person of its own
                new = method == "DELETE"
                user, headers = create_person(db, role) if new else people[role]
            # Their own record for a read; an id nobody has otherwise, and no body,
            # so that no other call changes anything
            user_id = user.id if user and method == "GET" else uuid.uuid4()
            url = path.replace("{user_id}", str(user_id))
            url = API + url.replace("{id}", str(uuid.uuid4()))
            r = client.request(method, url, headers=headers)
            if (method, path, role) == ("DELETE", "/users/me", Role.administrator):
                # The table lets it through: the route has a rule of its own
                right = r.json()["detail"] == OWN_RULE
            elif allowed is None or role in allowed:
                right = (
                    r.status_code not in (401, 403)
                    or r.json().get("code") == "not_found"
                )
            elif role is None:
                right = r.status_code == 401
            else:
                right = r.status_code == 403 and r.json().get("code") == "not_allowed"
            if not right:
                wrong.append((method, path, role, r.status_code))

    assert wrong == []


def test_a_route_that_is_not_in_the_table_is_refused_for_everybody(
    db: Session,
) -> None:
    router = APIRouter(route_class=RefusalRoute)

    @router.get("/unlisted")
    def unlisted() -> bool:
        return True

    other = FastAPI()
    other.include_router(join(router), prefix=API)
    with TestClient(other) as client:
        assert client.get(f"{API}/unlisted").status_code == 401
        for role in Role:
            person, headers = create_person(db, role)
            r = client.get(f"{API}/unlisted", headers=headers)
            assert (r.status_code, r.json().get("code")) == (403, "not_allowed"), role
            assert denied(db, person) == [("GET /unlisted", "not_allowed", None)]


def test_a_refusal_is_recorded_with_the_person_the_route_and_the_case(
    client: TestClient, db: Session, case_id: uuid.UUID
) -> None:
    person, headers = create_person(db)

    for id in (case_id, uuid.uuid4(), "not-an-id"):
        r = client.post(f"{API}/cases/{id}/decisions", headers=headers)
        assert r.status_code == 403

    action = "POST /cases/{id}/decisions"
    assert denied(db, person) == [
        (action, "not_allowed", case_id),
        (action, "not_allowed", None),
        (action, "not_allowed", None),
    ]


def test_reading_another_user_is_recorded(client: TestClient, db: Session) -> None:
    person, headers = create_person(db, Role.reviewer)
    other, _ = create_person(db)

    r = client.get(f"{API}/users/{other.id}", headers=headers)

    assert r.status_code == 403
    assert denied(db, person) == [("GET /users/{user_id}", "not_allowed", None)]


def test_a_refusal_undoes_the_work_of_its_request_and_keeps_the_row(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(PERMISSIONS, ("POST", "/busy"), frozenset(Role))
    router = APIRouter(route_class=RefusalRoute)

    @router.post("/busy")
    def busy(session: SessionDep, request: Request, user: CurrentUser) -> None:
        user.full_name = "Written before the refusal"
        session.add(user)
        session.flush()
        refuse(session, request, user)

    other = FastAPI()
    other.include_router(join(router), prefix=API)
    person, headers = create_person(db)
    with TestClient(other) as client:
        assert client.post(f"{API}/busy", headers=headers).status_code == 403

    db.refresh(person)
    assert person.full_name is None
    assert denied(db, person) == [("POST /busy", "not_allowed", None)]


def test_no_login_bad_input_and_not_found_record_nothing(
    client: TestClient, db: Session
) -> None:
    count = select(func.count()).select_from(DeniedAttempt)
    before = db.exec(count).one()
    _, administrator = create_person(db, Role.administrator)
    _, sender = create_person(db)

    assert client.get(f"{API}/cases").status_code == 401
    r = client.post(f"{API}/users/", headers=administrator, json={})
    assert r.status_code == 422
    r = client.get(f"{API}/cases/{uuid.uuid4()}", headers=sender)
    assert r.json()["code"] == "not_found"

    assert db.exec(count).one() == before
    db.rollback()  # an open transaction of the shared session would hold its locks
