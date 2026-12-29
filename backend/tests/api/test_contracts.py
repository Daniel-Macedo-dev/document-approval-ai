"""The shared API contracts: who is refused, and what the empty routes answer."""

import asyncio
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core import security
from app.core.config import settings
from app.main import app
from app.statuses import Role
from tests.utils.user import create_person, create_random_user

API = settings.API_V1_STR
ID = "00000000-0000-0000-0000-000000000000"
PUBLIC = {
    ("post", f"{API}/login/access-token"),
    ("get", f"{API}/utils/health-check/"),
}
ROUTES = [
    (method, path)
    for path, methods in app.openapi()["paths"].items()
    for method in methods
]
# Built: what they answer is tested in tests/flow
BUILT_ROUTES = {
    ("post", f"{API}/documents"),
    ("get", f"{API}/documents/{{id}}/file"),
    ("get", f"{API}/cases"),
    ("get", f"{API}/cases/{{id}}"),
    ("post", f"{API}/cases/{{id}}/decisions"),  # but for one action, sampled below
}
# A valid request for every route or action that is not built yet
SAMPLES: dict[tuple[str, str], dict[str, Any]] = {
    ("post", f"{API}/cases/{{id}}/decisions"): {
        "json": {
            "action": "pass_to_approver",
            "reason": "Wrong",
            "seen_fingerprint": "abc",
        }
    },
    ("get", f"{API}/cases/{{id}}/history"): {},
    ("put", f"{API}/cases/{{id}}/sheet-columns"): {
        "json": {
            "columns": {
                "item": "A",
                "description": "B",
                "quantity": "C",
                "header_rows": [1],
            },
            "seen_fingerprint": "abc",
        }
    },
    ("get", f"{API}/metrics"): {},
    ("get", f"{API}/policy-limits"): {},
    ("put", f"{API}/policy-limits"): {
        "json": {"code": "QUANTITY_TOLERANCE", "value": "1", "sentence": "1 unidade"}
    },
}
# Who may call each of them
CALLERS: dict[tuple[str, str], tuple[Role, ...]] = {
    ("post", f"{API}/cases/{{id}}/decisions"): (Role.reviewer, Role.approver),
    ("get", f"{API}/cases/{{id}}/history"): tuple(Role),
    ("put", f"{API}/cases/{{id}}/sheet-columns"): (Role.reviewer,),
    ("get", f"{API}/metrics"): (Role.reviewer, Role.approver, Role.administrator),
    ("get", f"{API}/policy-limits"): (Role.administrator,),
    ("put", f"{API}/policy-limits"): (Role.administrator,),
}


def url(path: str) -> str:
    return path.replace("{id}", ID).replace("{user_id}", ID)


@pytest.mark.parametrize(("method", "path"), [r for r in ROUTES if r not in PUBLIC])
def test_a_route_refuses_a_call_without_login(
    client: TestClient, method: str, path: str
) -> None:
    r = client.request(method, url(path))

    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == "Bearer"
    assert set(r.json()) == {"detail"}


def test_every_new_route_has_a_sample_request() -> None:
    older = (f"{API}/users", f"{API}/login", f"{API}/utils")

    new = {r for r in ROUTES if not r[1].startswith(older)}
    assert new == set(SAMPLES) | BUILT_ROUTES


@pytest.mark.parametrize(("method", "path"), SAMPLES)
def test_a_new_route_answers_not_implemented(
    client: TestClient, db: Session, method: str, path: str
) -> None:
    for role in CALLERS[method, path]:
        _, headers = create_person(db, role)
        r = client.request(method, url(path), headers=headers, **SAMPLES[method, path])

        assert r.status_code == 501, r.text
        assert r.json() == {
            "code": "not_implemented",
            "detail": "This feature is not built yet.",
        }


def test_every_login_problem_is_401(client: TestClient, db: Session) -> None:
    user = create_random_user(db)
    user.is_active = False
    db.add(user)
    db.commit()
    minute = timedelta(minutes=1)

    for token, detail in (
        ("broken", "Could not validate credentials"),
        (
            security.create_access_token(user.id, -minute),
            "Could not validate credentials",
        ),
        (
            security.create_access_token(uuid.uuid4(), minute),
            "Could not validate credentials",
        ),
        (security.create_access_token(user.id, minute), "Inactive user"),
    ):
        r = client.get(f"{API}/cases", headers={"Authorization": f"Bearer {token}"})

        assert r.status_code == 401
        assert r.headers["WWW-Authenticate"] == "Bearer"
        assert r.json() == {"detail": detail}


def test_a_superuser_route_refuses_another_user(
    client: TestClient, normal_user_token_headers: dict[str, str]
) -> None:
    r = client.get(f"{API}/users/", headers=normal_user_token_headers)

    assert r.status_code == 403
    assert r.json() == {
        "code": "not_allowed",
        "detail": "The user doesn't have enough privileges",
    }


def test_a_user_is_answered_with_role_and_approval_level(
    client: TestClient, normal_user_token_headers: dict[str, str]
) -> None:
    user = client.get(f"{API}/users/me", headers=normal_user_token_headers).json()

    assert user["role"] == "sender"
    assert user["approval_level"] is None


def test_money_leaves_the_api_as_text_with_two_decimals() -> None:
    from app.schemas.cases import CasePayable

    payable = CasePayable(
        payable_id=1, amount=Decimal("5900"), payment_date=date(2026, 12, 21)
    )
    schema = app.openapi()["components"]["schemas"]["CasePayable"]

    assert payable.model_dump(mode="json")["amount"] == "5900.00"
    assert schema["properties"]["amount"]["type"] == "string"


def test_a_history_entry_is_answered_with_from_and_to() -> None:
    properties = app.openapi()["components"]["schemas"]["HistoryEntry"]["properties"]

    assert {"from", "to"} <= set(properties)


def test_the_reader_and_the_checks_are_only_types() -> None:
    from app import checks, reading
    from app.statuses import CheckOutcome, DocumentType

    with pytest.raises(ValueError, match="findings"):
        checks.CheckOutput(result=CheckOutcome.pass_, findings=[])
    with pytest.raises(NotImplementedError):
        asyncio.run(reading.read_document(b"", DocumentType.contract))
