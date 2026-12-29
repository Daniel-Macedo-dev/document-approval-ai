"""Measures the answers to a list of policy questions. From backend/:
python -m tests.policies.measure_answers --list calibration --out answers.json

Answers and vectors are the recorded ones, with no model. --record calls the model
and saves its answers. --record-vectors makes the saved vectors anew first.
"""

import argparse
import importlib.util
import json
import sys
import time
from pathlib import Path
from types import ModuleType
from typing import Any

from sqlmodel import Session, create_engine

from app import policies
from app.core.config import settings
from app.initial_data import load_policies
from app.reading import recordings
from tests.utils.scratch import alembic, scratch_database

ROOT = Path(__file__).parents[3]
QUESTIONS = ROOT / "data" / "policy_questions.json"
SCRIPT = ROOT / "backend" / "scripts" / "record_policy_vectors.py"
LISTS = ("calibration", "questions", "new")
NOT_FOUND = ("not_found", "quote_refused")


def name(passage: policies.Passage) -> str:
    return f"{passage.code} {passage.section}"


def outcome(right: list[str], answer: policies.PolicyAnswer | None) -> str:
    """What became of one question. No answer means it was not available."""
    if answer is None:
        return "not_available"
    if answer.passage:
        return "right_passage" if name(answer.passage) in right else "wrong_passage"
    return "not_found" if answer.refused is None else "quote_refused"


def totals(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Counts of rows that have "right" and "outcome"."""
    answerable = [row["outcome"] for row in rows if row["right"]]
    others = [row["outcome"] for row in rows if not row["right"]]
    every = answerable + others
    return {
        "answerable": len(answerable),
        "right_passage": answerable.count("right_passage"),
        "wrong_not_found": sum(one in NOT_FOUND for one in answerable),
        "unanswerable": len(others),
        "right_not_found": sum(one in NOT_FOUND for one in others),
        "wrong_passage": every.count("wrong_passage"),
        "quote_refused": every.count("quote_refused"),
        "not_available": every.count("not_available"),
    }


def measure(session: Session, entry: dict[str, Any]) -> dict[str, Any]:
    answer = None
    reason = None
    started = time.monotonic()
    try:
        answer = policies.answer_question(
            entry["question"], session=session, embed=policies.embed_from_file
        )
    except policies.SearchUnavailable as error:
        reason = str(error)
    seconds = time.monotonic() - started
    if answer and answer.seconds is not None:
        seconds = answer.seconds
    return {
        "id": entry["id"],
        "question": entry["question"],
        "right": entry["right"],
        "outcome": outcome(entry["right"], answer),
        "passage": name(answer.passage) if answer and answer.passage else None,
        "quote": answer and (answer.quote if answer.passage else answer.refused),
        "seconds": round(seconds, 3),
        "reason": reason,  # why it was not available
    }


def record_vectors() -> None:
    """The script of the vectors, with the questions of the list `new` too."""
    spec = importlib.util.spec_from_file_location("record_policy_vectors", SCRIPT)
    assert spec and spec.loader
    script: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    new = json.loads(QUESTIONS.read_text(encoding="utf-8"))["new"]
    prompts = script.prompts() + [
        policies.query_prompt(entry["question"]) for entry in new
    ]
    script.prompts = lambda: list(dict.fromkeys(prompts))
    script.VECTORS = recordings.DIRECTORY / "policies" / "vectors.json"
    script.main()


def report(rows: list[dict[str, Any]]) -> str:
    lines = [f"{'id':<5} {'outcome':<14} {'passage':<11} {'seconds':>7}  quote"]
    lines += [
        f"{row['id']:<5} {row['outcome']:<14} {row['passage'] or '-':<11} "
        f"{row['seconds']:>7.3f}  {row['quote'] or row['reason'] or '-'}"
        for row in rows
    ]
    lines += [f"{key}: {value}" for key, value in totals(rows).items()]
    return "\n".join(lines) + "\n"


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Measures the policy answers.")
    parser.add_argument("--list", required=True, choices=LISTS, dest="listed")
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--record-vectors", action="store_true")
    parser.add_argument("--out", required=True, type=Path)
    given = parser.parse_args(arguments)

    settings.MODEL_MODE = "live" if given.record else "recorded"
    recordings.recording = given.record
    if given.record_vectors:
        record_vectors()
    entries = json.loads(QUESTIONS.read_text(encoding="utf-8"))[given.listed]

    with scratch_database() as url:
        alembic(url, "upgrade", "head")
        engine = create_engine(url)
        with Session(engine) as session:
            load_policies(session)
            policies.make_vectors(session, embed=policies.embed_from_file)
            rows = [measure(session, entry) for entry in entries]
        engine.dispose()

    text = json.dumps(rows, ensure_ascii=False, indent=2)
    given.out.write_text(f"{text}\n", encoding="utf-8", newline="\n")
    sys.stdout.write(report(rows))


if __name__ == "__main__":
    main()
