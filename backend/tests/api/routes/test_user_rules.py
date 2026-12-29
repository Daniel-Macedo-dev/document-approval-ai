"""The role alone says who is an administrator, and only an approver has a level."""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app import crud
from app.core.config import settings
from app.statuses import Role
from tests.utils.user import create_person
from tests.utils.utils import random_email, random_lower_string

USERS = f"{settings.API_V1_STR}/users/"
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
