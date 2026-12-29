"""The limits of the policies, each with the sentence of its policy."""

from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, col, select

from app.core.config import settings
from app.initial_data import LIMITS, PASSAGE, POLICIES_DIR, load_policies
from app.models import PolicyLimit, PolicyPassage
from app.statuses import Role
from tests.utils.user import create_person

URL = f"{settings.API_V1_STR}/policy-limits"


@pytest.fixture
def administrator(scratch: Session) -> dict[str, str]:
    load_policies(scratch)
    return create_person(scratch, Role.administrator)[1]


def written(code: str, section: str) -> str:
    """The sentence of that section in the file of the policy."""
    lines = (POLICIES_DIR / f"{code}.md").read_text(encoding="utf-8").splitlines()
    found = (PASSAGE.fullmatch(line.strip()) for line in lines)
    return next(line[2] for line in found if line and line[1] == section)


def state(db: Session) -> tuple[Any, ...]:
    db.rollback()  # to see what the requests committed
    return (
        db.exec(
            select(
                PolicyLimit.code, PolicyLimit.value, PolicyLimit.passage_id
            ).order_by(col(PolicyLimit.code))
        ).all(),
        db.exec(
            select(
                PolicyPassage.id, PolicyPassage.policy_id, PolicyPassage.text
            ).order_by(col(PolicyPassage.id))
        ).all(),
    )


def test_each_limit_comes_with_its_passage(
    client: TestClient, administrator: dict[str, str]
) -> None:
    r = client.get(URL, headers=administrator)

    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == len(LIMITS) == 8
    answered = {
        row["code"]: (
            Decimal(row["value"]),
            row["passage"]["policy_code"],
            row["passage"]["section"],
            row["passage"]["text"],
        )
        for row in rows
    }
    assert answered == {
        limit: (Decimal(value), code, section, written(code, section))
        for limit, value, code, section in LIMITS
    }


def test_reading_the_limits_changes_nothing(
    client: TestClient, scratch: Session, administrator: dict[str, str]
) -> None:
    before = state(scratch)

    assert client.get(URL, headers=administrator).status_code == 200

    assert state(scratch) == before
