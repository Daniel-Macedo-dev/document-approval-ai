from datetime import timedelta

from fastapi.testclient import TestClient
from sqlmodel import Session

from app import crud
from app.core import security
from app.core.config import settings
from app.models import User, UserCreate, UserUpdate
from app.statuses import Role
from tests.utils.utils import random_email, random_lower_string


def create_person(db: Session, role: Role = Role.sender) -> tuple[User, dict[str, str]]:
    """A user with that role and the headers of a login of theirs."""
    user_in = UserCreate(
        email=random_email(),
        password=random_lower_string(),
        role=role,
        approval_level=1 if role == Role.approver else None,
    )
    user = crud.create_user(session=db, user_create=user_in)
    token = security.create_access_token(user.id, timedelta(minutes=5))
    return user, {"Authorization": f"Bearer {token}"}


def user_authentication_headers(
    *, client: TestClient, email: str, password: str
) -> dict[str, str]:
    data = {"username": email, "password": password}

    r = client.post(f"{settings.API_V1_STR}/login/access-token", data=data)
    response = r.json()
    auth_token = response["access_token"]
    headers = {"Authorization": f"Bearer {auth_token}"}
    return headers


def create_random_user(db: Session) -> User:
    email = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=email, password=password)
    user = crud.create_user(session=db, user_create=user_in)
    return user


def authentication_token_from_email(
    *, client: TestClient, email: str, db: Session
) -> dict[str, str]:
    """
    Return a valid token for the user with given email.

    If the user doesn't exist it is created first.
    """
    password = random_lower_string()
    user = crud.get_user_by_email(session=db, email=email)
    if not user:
        user_in_create = UserCreate(email=email, password=password)
        user = crud.create_user(session=db, user_create=user_in_create)
    else:
        user_in_update = UserUpdate(password=password)
        if not user.id:
            raise Exception("User id not set")
        user = crud.update_user(session=db, db_user=user, user_in=user_in_update)

    return user_authentication_headers(client=client, email=email, password=password)
