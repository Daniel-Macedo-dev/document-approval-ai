"""Who may call each route. A route with no line here is refused for everybody."""

import uuid
from contextlib import suppress
from typing import NoReturn

from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from fastapi.security.utils import get_authorization_scheme_param

from app import history
from app.api.deps import SessionDep, get_current_user, login_problem
from app.api.refusal import Refused
from app.core.config import settings
from app.models import DeniedAttempt, User, WorkCase
from app.schemas.errors import RefusalCode
from app.statuses import Role

PUBLIC = None  # no login needed
EVERYONE = frozenset(Role)
DECIDERS = frozenset({Role.reviewer, Role.approver})
ADMINISTRATOR = frozenset({Role.administrator})

# The paths are those under the API prefix
PERMISSIONS: dict[tuple[str, str], frozenset[Role] | None] = {
    ("POST", "/login/access-token"): PUBLIC,
    ("GET", "/utils/health-check/"): PUBLIC,
    ("POST", "/login/test-token"): EVERYONE,
    ("GET", "/users/me"): EVERYONE,
    ("PATCH", "/users/me"): EVERYONE,
    ("PATCH", "/users/me/password"): EVERYONE,
    ("DELETE", "/users/me"): EVERYONE,
    # The route lets only an administrator read the record of somebody else
    ("GET", "/users/{user_id}"): EVERYONE,
    ("GET", "/users/"): ADMINISTRATOR,
    ("POST", "/users/"): ADMINISTRATOR,
    ("PATCH", "/users/{user_id}"): ADMINISTRATOR,
    ("DELETE", "/users/{user_id}"): ADMINISTRATOR,
    ("POST", "/documents"): frozenset({Role.sender}),
    # The route keeps a sender to their own files
    ("GET", "/documents/{id}/file"): EVERYONE,
    ("GET", "/cases"): EVERYONE,
    ("GET", "/cases/{id}"): EVERYONE,
    ("GET", "/cases/{id}/history"): EVERYONE,
    ("POST", "/cases/{id}/decisions"): DECIDERS,
    ("PUT", "/cases/{id}/sheet-columns"): frozenset({Role.reviewer}),
    ("GET", "/metrics"): DECIDERS | ADMINISTRATOR,
    ("GET", "/policy-limits"): ADMINISTRATOR,
    ("PUT", "/policy-limits"): ADMINISTRATOR,
}


def _route_of(request: Request) -> tuple[str, str]:
    # The path of the route, not of the request: "{user_id}", not the id. It has
    # the prefix of its router; the API prefix is cut off if it is there too.
    path: str = request.scope["route"].path
    return request.method, path.removeprefix(settings.API_V1_STR)


def refuse(session: SessionDep, request: Request, person: User) -> NoReturn:
    """Records the attempt, then refuses. Other work of the request is undone."""
    person_id = person.id
    method, path = _route_of(request)
    session.rollback()  # also releases the locks
    case_id = None
    if path.startswith("/cases/{id}"):
        with suppress(ValueError):
            case = session.get(WorkCase, uuid.UUID(request.path_params["id"]))
            case_id = case.id if case else None
    session.add(
        DeniedAttempt(
            person_id=person_id,
            action=f"{method} {path}",
            case_id=case_id,
            reason=RefusalCode.not_allowed,
        )
    )
    session.commit()
    raise Refused(RefusalCode.not_allowed, "The user doesn't have enough privileges")


async def check_permission(request: Request, session: SessionDep) -> None:
    # A pipelined request can start with a copy of the context of the one before
    # it: nobody is the author until this request's login is read
    history.actor.set("platform")
    roles = PERMISSIONS.get(_route_of(request), frozenset())
    if roles is None:  # PUBLIC
        return
    # The token is read here, not declared, so that a public route asks for none
    header = request.headers.get("Authorization")
    scheme, token = get_authorization_scheme_param(header)
    if scheme.lower() != "bearer" or not token:
        raise login_problem("Not authenticated")
    person = await get_current_user(session, token)
    if person.role not in roles:
        await run_in_threadpool(refuse, session, request, person)
