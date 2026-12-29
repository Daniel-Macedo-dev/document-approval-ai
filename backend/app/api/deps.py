from collections.abc import Generator
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from fastapi.security import OAuth2PasswordBearer
from jwt.exceptions import InvalidTokenError
from pydantic import ValidationError
from sqlmodel import Session

from app import history
from app.core import security
from app.core.config import settings
from app.core.db import engine
from app.models import TokenPayload, User

reusable_oauth2 = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_STR}/login/access-token"
)


def get_db() -> Generator[Session]:
    with Session(engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_db)]
TokenDep = Annotated[str, Depends(reusable_oauth2)]


def login_problem(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def read_user(session: Session, token: str) -> User:
    """Who the token is of, or the 401 of a login that is not accepted."""
    try:
        payload = jwt.decode(
            token, settings.SECRET_KEY, algorithms=[security.ALGORITHM]
        )
        token_data = TokenPayload(**payload)
    except InvalidTokenError, ValidationError:
        raise login_problem("Could not validate credentials")
    user = session.get(User, token_data.sub)
    if not user:
        # The account was deleted: refused like any other login that is not valid
        raise login_problem("Could not validate credentials")
    if not user.is_active:
        raise login_problem("Inactive user")
    return user


async def get_current_user(session: SessionDep, token: TokenDep) -> User:
    # Async on purpose: a sync dependency runs in a thread with a copy of the
    # context, and the author set there would be lost
    user = await run_in_threadpool(read_user, session, token)
    history.actor.set(str(user.id))
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
