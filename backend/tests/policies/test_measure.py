"""The measure of the policy search, from saved vectors and with no model.

The vectors come from backend/scripts/record_policy_vectors.py.
"""

import base64
import json
import struct
import sys
from collections.abc import Generator
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from sqlmodel import Session, create_engine

from app import policies
from app.core.config import settings
from app.initial_data import load_policies
from tests.utils.scratch import alembic, scratch_database

DATA = Path(__file__).parents[3] / "data"
QUESTIONS = DATA / "policy_questions.json"
VECTORS = DATA / "recordings" / "policies" / "vectors.json"


@dataclass
class Answer:
    id: str
    right: list[str]
    found: list[str]  # the passages returned, as "POL-01 2.1", the closest first
    closest: float  # of the best passage, even one below the limit
    right_closest: float | None  # of the best right one within the first 5

    @property
    def place(self) -> int | None:
        """The place of the first right passage, counted from 1."""
        places = (n for n, name in enumerate(self.found, 1) if name in self.right)
        return next(places, None)


def name(passage: policies.Passage) -> str:
    return f"{passage.code} {passage.section}"


def answer(session: Session, embed: policies.Embed, entry: dict[str, Any]) -> Answer:
    def search() -> list[policies.Passage]:
        return policies.search_policies(
            entry["question"], session=session, embed=embed
        ).passages

    found = [name(passage) for passage in search()]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(settings, "POLICY_MIN_CLOSENESS", -1.0)
        nearest = search()  # the first five, whatever their closeness
    right = (p.closeness for p in nearest if name(p) in entry["right"])
    return Answer(
        entry["id"], entry["right"], found, nearest[0].closeness, next(right, None)
    )


def right_at(listed: list[Answer], limit: float) -> tuple[int, int]:
    """How many answers a limit would keep, and how many questions it would refuse."""
    kept = [
        one
        for one in listed
        if one.right_closest is not None and one.right_closest >= limit
    ]
    refused = [one for one in listed if not one.right and one.closest < limit]
    return len(kept), len(refused)


def ranges(listed: list[Answer]) -> list[tuple[float, float, int, int]]:
    """The ranges of limits, each above its first and up to its second number,
    inside which the result does not change: low, high, kept, refused."""
    edges = {one.right_closest if one.right else one.closest for one in listed}
    bounds = [-1.0, *sorted(edge for edge in edges if edge is not None), 1.0]
    return [(low, high, *right_at(listed, high)) for low, high in pairwise(bounds)]


def right_now(listed: list[Answer]) -> tuple[int, int]:
    """The same two numbers for what the search returned with the setting."""
    kept = [one for one in listed if one.place is not None]
    refused = [one for one in listed if not one.right and not one.found]
    return len(kept), len(refused)


@pytest.fixture(scope="module")
def answers() -> Generator[dict[str, list[Answer]]]:
    """The answer to every question of both lists."""
    recorded = json.loads(VECTORS.read_text(encoding="utf-8"))["vectors"]
    asked = json.loads(QUESTIONS.read_text(encoding="utf-8"))

    def embed(prompt: str) -> list[float]:
        return list(struct.unpack("<768e", base64.b64decode(recorded[prompt])))

    with scratch_database() as url:
        alembic(url, "upgrade", "head")
        engine = create_engine(url)
        with Session(engine) as session:
            load_policies(session)
            policies.make_vectors(session, embed=embed)
            yield {
                name: [answer(session, embed, entry) for entry in asked[name]]
                for name in ("questions", "calibration")
            }
        engine.dispose()


def test_the_table_of_answers_is_written(
    answers: dict[str, list[Answer]], capsys: pytest.CaptureFixture[str]
) -> None:
    with capsys.disabled():
        for title, listed in answers.items():
            sys.stdout.write(f"\n{title}\nid   place  closest  right    answer\n")
            for one in listed:
                right = "-"
                if one.right_closest is not None:
                    right = f"{one.right_closest:.4f}"
                sys.stdout.write(
                    f"{one.id:<4} {one.place or '-':<6} {one.closest:<8.4f} "
                    f"{right:<8} {', '.join(one.found) or 'not found'}\n"
                )
            kept, refused = right_now(listed)
            answerable = sum(1 for one in listed if one.right)
            sys.stdout.write(
                f"at {settings.POLICY_MIN_CLOSENESS}: {kept} of {answerable} "
                f"answerable find a right passage, {refused} of "
                f"{len(listed) - answerable} unanswerable find nothing\n"
            )
        sys.stdout.write("\ncalibration\nabove   up to   kept refused right\n")
        for low, high, kept, refused in ranges(answers["calibration"]):
            sys.stdout.write(
                f"{low:<7.4f} {high:<7.4f} {kept:<4} {refused:<7} {kept + refused}\n"
            )


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="21 of the 32 answerable find a right passage; the mark is 29",
)
def test_answerable_questions_find_a_right_passage(
    answers: dict[str, list[Answer]],
) -> None:
    answerable = [one for one in answers["questions"] if one.right]

    assert len(answerable) == 32
    missed = [one.id for one in answerable if one.place is None]
    assert len(answerable) - len(missed) >= 29, f"missed: {missed}"


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="2 of the 8 unanswerable find nothing; the mark is 7",
)
def test_unanswerable_questions_find_nothing(
    answers: dict[str, list[Answer]],
) -> None:
    unanswerable = [one for one in answers["questions"] if not one.right]

    assert len(unanswerable) == 8
    answered = [one.id for one in unanswerable if one.found]
    assert len(unanswerable) - len(answered) >= 7, f"answered: {answered}"


def test_the_result_over_the_40_does_not_get_worse(
    answers: dict[str, list[Answer]],
) -> None:
    listed = answers["questions"]
    kept, refused = right_now(listed)

    # The two expected failures above would also hide a change in these counts
    assert (len(listed), sum(1 for one in listed if one.right)) == (40, 32)
    assert kept >= 21
    assert refused >= 2


def test_no_other_limit_gets_more_calibration_questions_right(
    answers: dict[str, list[Answer]],
) -> None:
    listed = answers["calibration"]
    best = max(kept + refused for _, _, kept, refused in ranges(listed))

    assert sum(right_now(listed)) == best


def test_the_saved_vectors_are_under_one_megabyte() -> None:
    assert VECTORS.stat().st_size < 1024 * 1024
