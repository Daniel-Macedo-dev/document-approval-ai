"""The command that measures the answers, with no model."""

import json
import shutil
from pathlib import Path

import pytest

from app import policies
from app.core.config import settings
from app.reading import recordings
from tests.policies import measure_answers
from tests.policies.conftest import vector

RECORDED = recordings.DIRECTORY
FOUND = policies.Passage("POL-03", "1.0", "2.1", "text", 0.5)


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (None, "not_available"),
        (policies.PolicyAnswer(passage=FOUND), "right_passage"),
        (policies.PolicyAnswer(), "not_found"),
        (policies.PolicyAnswer(refused=""), "quote_refused"),
    ],
)
def test_the_outcome_of_an_answer(
    answer: policies.PolicyAnswer | None, expected: str
) -> None:
    assert measure_answers.outcome(["POL-03 2.1"], answer) == expected


def test_any_passage_is_wrong_for_a_question_with_no_answer() -> None:
    answer = policies.PolicyAnswer(passage=FOUND)

    assert measure_answers.outcome([], answer) == "wrong_passage"


def test_the_totals_count_a_refused_quote_as_not_found() -> None:
    answerable = ["right_passage", "not_found", "quote_refused", "wrong_passage"]
    others = ["not_found", "quote_refused", "wrong_passage", "not_available"]
    rows = [{"right": ["POL-03 2.1"], "outcome": one} for one in answerable]
    rows += [{"right": [], "outcome": one} for one in others]

    assert measure_answers.totals(rows) == {
        "answerable": 4,
        "right_passage": 1,
        "wrong_not_found": 2,
        "unanswerable": 4,
        "right_not_found": 2,
        "wrong_passage": 2,
        "quote_refused": 2,
        "not_available": 1,
    }


@pytest.fixture
def folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Recordings of their own; the command's global settings are put back."""
    monkeypatch.setattr(recordings, "DIRECTORY", tmp_path)
    monkeypatch.setattr(recordings, "recording", False)
    monkeypatch.setattr(settings, "MODEL_MODE", "recorded")
    return tmp_path


def run(folder: Path, *arguments: str) -> list[dict[str, object]]:
    out = folder / "out.json"
    measure_answers.main([*arguments, "--out", str(out)])
    return json.loads(out.read_text(encoding="utf-8"))


def test_a_replay_with_no_recorded_answer_says_so_for_each_question(
    folder: Path,
) -> None:
    (folder / "policies").mkdir()
    shutil.copy(RECORDED / "policies" / "vectors.json", folder / "policies")

    rows = run(folder, "--list", "calibration")

    assert len(rows) == 22
    assert {(row["outcome"], row["reason"]) for row in rows} == {
        ("not_available", "no recorded answer")
    }


def test_the_vectors_are_recorded_for_the_new_questions_too(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(policies, "embed_with_model", lambda _: vector(0.5, -0.25))

    rows = run(folder, "--list", "new", "--record-vectors")

    saved = json.loads((folder / "policies" / "vectors.json").read_bytes())["vectors"]
    asked = json.loads(measure_answers.QUESTIONS.read_text(encoding="utf-8"))
    for listed in measure_answers.LISTS:
        for entry in asked[listed]:
            assert policies.query_prompt(entry["question"]) in saved
    # The vector of each question was found, and only its answer is missing
    assert {row["reason"] for row in rows} == {"no recorded answer"}
