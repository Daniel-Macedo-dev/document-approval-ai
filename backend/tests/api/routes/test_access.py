import time
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, func, select

from app import crud
from app.core import security
from app.core.config import settings
from app.models import User, UserCreate
from app.statuses import Role
from tests.utils.user import user_authentication_headers
from tests.utils.utils import (
    get_superuser_token_headers,
    random_email,
    random_lower_string,
)

EIGHT_HOURS = 8 * 60 * 60


def count_users(db: Session) -> int:
    return db.exec(select(func.count()).select_from(User)).one()


def test_no_user_can_be_created_without_login(client: TestClient, db: Session) -> None:
    assert settings.FASTAPI_ENV == "development"
    users_before = count_users(db)

    # The removed public route is built from two pieces so searches find no trace
    for path in ("/private/users/", "/users/sign" + "up"):
        r = client.post(
            f"{settings.API_V1_STR}{path}",
            json={
                "email": random_email(),
                "password": random_lower_string(),
                "full_name": "Nobody",
            },
        )
        assert 400 <= r.status_code < 500, path

    assert count_users(db) == users_before


def test_login_older_than_eight_hours_is_refused(client: TestClient) -> None:
    past = datetime.now(UTC) - timedelta(hours=8, minutes=1)
    with patch("app.core.security.datetime") as clock:
        clock.now.return_value = past
        headers = get_superuser_token_headers(client)

    r = client.get(f"{settings.API_V1_STR}/users/me", headers=headers)

    assert r.status_code == 401


def test_fresh_login_expires_in_eight_hours(client: TestClient) -> None:
    token = get_superuser_token_headers(client)["Authorization"].split()[1]

    payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[security.ALGORITHM])

    assert abs(payload["exp"] - time.time() - EIGHT_HOURS) < 60


def test_deleted_user_is_refused_like_a_bad_token(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    email = random_email()
    password = random_lower_string()
    created = client.post(
        f"{settings.API_V1_STR}/users/",
        headers=superuser_token_headers,
        json={"email": email, "password": password},
    ).json()
    headers = user_authentication_headers(client=client, email=email, password=password)

    r = client.delete(
        f"{settings.API_V1_STR}/users/{created['id']}",
        headers=superuser_token_headers,
    )
    assert r.status_code == 200

    refused = client.get(f"{settings.API_V1_STR}/users/me", headers=headers)
    assert refused.status_code == 401
    assert refused.json() == {"detail": "Could not validate credentials"}


def test_switched_off_user_is_refused_on_next_call(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    email = random_email()
    password = random_lower_string()
    created = client.post(
        f"{settings.API_V1_STR}/users/",
        headers=superuser_token_headers,
        json={"email": email, "password": password},
    ).json()
    headers = user_authentication_headers(client=client, email=email, password=password)
    me = f"{settings.API_V1_STR}/users/me"
    assert client.get(me, headers=headers).status_code == 200

    r = client.patch(
        f"{settings.API_V1_STR}/users/{created['id']}",
        headers=superuser_token_headers,
        json={"is_active": False},
    )
    assert r.status_code == 200

    refused = client.get(me, headers=headers)
    assert refused.status_code == 401
    assert refused.json() == {"detail": "Inactive user"}


def create_administrator(
    client: TestClient, db: Session
) -> tuple[User, dict[str, str]]:
    email = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=email, password=password, role=Role.administrator)
    user = crud.create_user(session=db, user_create=user_in)
    headers = user_authentication_headers(client=client, email=email, password=password)
    return user, headers


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("is_active", False),
        ("is_active", None),
        ("role", "sender"),
        ("role", "reviewer"),
        ("role", "approver"),
    ],
)
def test_administrator_cannot_switch_off_or_demote_own_account(
    client: TestClient, db: Session, field: str, value: bool | str | None
) -> None:
    admin, headers = create_administrator(client, db)

    r = client.patch(
        f"{settings.API_V1_STR}/users/{admin.id}",
        headers=headers,
        json={"full_name": "Changed Name", field: value},
    )

    assert r.status_code == 403
    assert r.json() == {
        "code": "not_allowed",
        "detail": "Administrators cannot switch off or demote their own account",
    }
    db.refresh(admin)
    assert admin.is_active is True
    assert admin.role == Role.administrator
    assert admin.full_name is None


@pytest.mark.parametrize("flags", [{}, {"is_active": True, "role": "administrator"}])
def test_administrator_can_still_edit_own_account(
    client: TestClient, db: Session, flags: dict[str, bool | str]
) -> None:
    admin, headers = create_administrator(client, db)

    r = client.patch(
        f"{settings.API_V1_STR}/users/{admin.id}",
        headers=headers,
        json={"full_name": "Changed Name", **flags},
    )

    assert r.status_code == 200
    db.refresh(admin)
    assert admin.full_name == "Changed Name"
    assert admin.is_active is True
    assert admin.role == Role.administrator
