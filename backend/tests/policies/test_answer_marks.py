"""The measured answers to the policy questions, replayed with no model."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlmodel import Session, create_engine

from app import policies
from app.core.config import settings
from app.initial_data import load_policies
from app.reading import recordings
from tests.policies.measure_answers import NOT_FOUND, QUESTIONS, measure, totals
from tests.utils.scratch import alembic, scratch_database

RECORDINGS = Path(__file__).parents[3] / "data" / "recordings"

type Rows = list[dict[str, Any]]


def no_server(*_args: object, **_kwargs: object) -> None:
    # Not an Exception, so the answer step cannot turn it into "not available"
    pytest.fail("the replay tried to call a model server")


@pytest.fixture(scope="module")
def measured() -> dict[str, Rows]:
    asked = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    with pytest.MonkeyPatch.context() as patch, scratch_database() as url:
        patch.setattr(settings, "MODEL_MODE", "recorded")
        patch.setattr(recordings, "recording", False)
        patch.setattr(recordings, "DIRECTORY", RECORDINGS)
        patch.setattr(httpx.Client, "send", no_server)
        alembic(url, "upgrade", "head")
        engine = create_engine(url)
        with Session(engine) as session:
            load_policies(session)
            policies.make_vectors(session, embed=policies.embed_from_file)
            rows = {
                name: [measure(session, entry) for entry in asked[name]]
                for name in ("questions", "new")
            }
        engine.dispose()
    return rows


def wrongly_not_found(rows: Rows) -> list[str]:
    return [row["id"] for row in rows if row["right"] and row["outcome"] in NOT_FOUND]


def test_the_result_over_the_40(measured: dict[str, Rows]) -> None:
    rows = measured["questions"]

    assert totals(rows) == {
        "answerable": 32,
        "right_passage": 28,
        "wrong_not_found": 2,
        "unanswerable": 8,
        "right_not_found": 8,
        "wrong_passage": 2,
        "quote_refused": 1,
        "not_available": 0,
    }
    assert wrongly_not_found(rows) == ["P05", "P19"]
    assert {
        row["id"]: row["passage"] for row in rows if row["outcome"] == "wrong_passage"
    } == {"P02": "POL-01 3.1", "P11": "POL-07 3.2"}
    assert {
        row["id"]: row["quote"] for row in rows if row["outcome"] == "quote_refused"
    } == {"N02": "null"}


def test_the_result_over_the_new_questions(measured: dict[str, Rows]) -> None:
    rows = measured["new"]

    assert totals(rows) == {
        "answerable": 6,
        "right_passage": 5,
        "wrong_not_found": 1,
        "unanswerable": 6,
        "right_not_found": 6,
        "wrong_passage": 0,
        "quote_refused": 0,
        "not_available": 0,
    }
    assert wrongly_not_found(rows) == ["V01"]


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="28 of the 32 answerable quote a right passage; the mark is 29",
)
def test_answerable_questions_quote_a_right_passage(
    measured: dict[str, Rows],
) -> None:
    assert totals(measured["questions"])["right_passage"] >= 29


def test_the_right_quotes_over_the_40_do_not_get_fewer(
    measured: dict[str, Rows],
) -> None:
    # The expected failure above would also hide a fall
    assert totals(measured["questions"])["right_passage"] >= 28


def test_unanswerable_questions_say_not_found(measured: dict[str, Rows]) -> None:
    assert totals(measured["questions"])["right_not_found"] >= 7
