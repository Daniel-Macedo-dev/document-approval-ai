"""The measure of the policy search, from saved vectors and with no model.

The vectors come from backend/scripts/record_policy_vectors.py, or from
tests/policies/measure_answers.py with --record-vectors.
"""

import json
import sys
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from sqlmodel import Session, create_engine

from app import policies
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

    @property
    def place(self) -> int | None:
        """The place of the first right passage, counted from 1."""
        places = (n for n, name in enumerate(self.found, 1) if name in self.right)
        return next(places, None)


def answer(session: Session, entry: dict[str, Any]) -> Answer:
    search = policies.search_policies(
        entry["question"], session=session, embed=policies.embed_from_file
    )
    found = [f"{passage.code} {passage.section}" for passage in search.passages]
    return Answer(entry["id"], entry["right"], found)


@pytest.fixture(scope="module")
def answers() -> Generator[dict[str, list[Answer]]]:
    """The answer to every question of both lists."""
    asked = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    with scratch_database() as url:
        alembic(url, "upgrade", "head")
        engine = create_engine(url)
        with Session(engine) as session:
            load_policies(session)
            policies.make_vectors(session, embed=policies.embed_from_file)
            yield {
                name: [answer(session, entry) for entry in asked[name]]
                for name in ("questions", "calibration")
            }
        engine.dispose()


def test_the_table_of_answers_is_written(
    answers: dict[str, list[Answer]], capsys: pytest.CaptureFixture[str]
) -> None:
    with capsys.disabled():
        for title, listed in answers.items():
            sys.stdout.write(f"\n{title}\nid   place  passages\n")
            for one in listed:
                sys.stdout.write(
                    f"{one.id:<4} {one.place or '-':<6} {', '.join(one.found)}\n"
                )


def test_every_question_gets_five_passages(
    answers: dict[str, list[Answer]],
) -> None:
    every = [one for listed in answers.values() for one in listed]

    assert [one.id for one in every if len(set(one.found)) != 5] == []


def test_answerable_questions_find_a_right_passage_in_the_first_five(
    answers: dict[str, list[Answer]],
) -> None:
    answerable = [one for one in answers["questions"] if one.right]

    assert (len(answers["questions"]), len(answerable)) == (40, 32)
    assert [one.id for one in answerable if one.place is None] == ["P11", "P19"]


def test_the_saved_vectors_are_under_one_megabyte() -> None:
    assert VECTORS.stat().st_size < 1024 * 1024
