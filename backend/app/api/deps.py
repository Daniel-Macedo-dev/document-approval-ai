import asyncio
from collections.abc import AsyncGenerator, Callable
from functools import partial
from typing import Annotated

import anyio
import jwt
from anyio.lowlevel import RunVar
from fastapi import Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from fastapi.security import OAuth2PasswordBearer
from jwt.exceptions import InvalidTokenError
from pydantic import ValidationError
from sqlalchemy import Engine
from sqlmodel import Session

from app import history
from app.core import db, security
from app.core.config import settings
from app.core.db import engine
from app.models import TokenPayload, User

reusable_oauth2 = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_STR}/login/access-token"
)
_places: RunVar[anyio.Semaphore] = RunVar("places")  # one for each event loop


class _PlacedSession(Session):
    """A session that holds one of the places until it is first closed.

    Closed early (the upload does it) and used again, it takes no new place: its
    write is one thread step that commits, on one of the spare connections. A
    thread must never wait for a place: those who hold the places need a thread to
    finish, so with every thread waiting nobody would ever finish.
    """

    def __init__(self, bind: Engine, give_back: Callable[[], object]) -> None:
        super().__init__(bind)
        self._give_back: Callable[[], object] | None = give_back

    def close(self) -> None:
        try:
            super().close()
        finally:
            give_back, self._give_back = self._give_back, None
            if give_back:
                give_back()


async def get_db() -> AsyncGenerator[Session]:
    # The wait for a place is in the event loop, before the request uses a thread
    try:
        places = _places.get()
    except LookupError:
        places = anyio.Semaphore(db.PLACES)
        _places.set(places)
    await places.acquire()
    loop = asyncio.get_running_loop()
    # close() may run in a worker thread, and the semaphore belongs to the loop
    give_back = partial(loop.call_soon_threadsafe, places.release)
    with _PlacedSession(engine, give_back) as session:
        yield session


# "function": the place is free once the answer is made, not once a client read it
SessionDep = Annotated[Session, Depends(get_db, scope="function")]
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
