"""Scores the saved model answers of the documents against the pass lines.

Run from the repository root: bash scripts/check.sh evals. It calls no model and
needs no network. See docs/EVALUATION.md.
"""

import argparse
import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import anyio.to_thread
import inspect_ai
import measure_reading
from inspect_ai.dataset import Sample
from inspect_ai.scorer import Score, Scorer, Target, mean, scorer
from inspect_ai.solver import Generate, Solver, TaskState, solver

from app.core.config import settings
from app.reading import recordings
from app.statuses import DocumentType, FieldState, RunStatus

PASS_LINES = Path(__file__).with_name("pass_lines.json")
STATUSES = (RunStatus.done, RunStatus.model_error, RunStatus.reading_error)
# The status of a call whose answer was saved. Any other status is a problem
SAVED_ANSWER = (
    "ok",
    "the answer was cut",
    "the answer does not match the schema",
    "the model did not get the whole prompt",
)


@dataclass
class Outcome:
    """What one document gives."""

    score: measure_reading.Score
    latency_ms: int | None  # of the model calls, as saved with the answers
    problems: list[str]


def invoices() -> list[str]:
    folder = measure_reading.INVOICES
    found = [*folder.glob("pdf/*.pdf"), *folder.glob("truth/*.json")]
    return sorted({path.stem for path in found})


def measure_invoice(name: str) -> Outcome:
    truth, fields, calls, problems = {}, [], [], []
    try:
        kind, truth = measure_reading.truth_of(name)
        if kind != DocumentType.invoice:
            problems.append("the truth file is not of an invoice")
    except Exception as error:
        problems.append(f"truth file missing or damaged ({type(error).__name__})")
    if not (measure_reading.INVOICES / "pdf" / f"{name}.pdf").is_file():
        problems.append("PDF file missing")
    if not problems:
        try:
            reading, score, _ = measure_reading.read(name)
            fields, calls = reading.fields, reading.model_calls
            if reading.status not in STATUSES:
                problems.append(f"unknown reading status '{reading.status}'")
            if reading.status == RunStatus.reading_error and not reading.pages_received:
                problems.append("PDF file damaged")
            problems += [
                f"unknown field state '{f.state}' of {f.name}"
                for f in fields
                if f.state not in tuple(FieldState)
            ]
            problems += [c.status for c in calls if c.status not in SAVED_ANSWER]
        except Exception as error:
            problems.append(f"could not be read ({type(error).__name__})")
    if problems:  # nothing of it counts as right, all of it counts as unclear
        names = {*truth, *(f.name for f in fields)}
        got = dict.fromkeys(names, (FieldState.unclear, None, None))
        score, calls = measure_reading.score(got, truth, done=False), []
    latency = sum(c.latency_ms for c in calls) if calls else None
    return Outcome(score, latency, problems)


# One more kind of document, or of answer, is one entry here (its names and how one
# is measured) and its lines in pass_lines.json
KINDS = {"invoice": (invoices, measure_invoice)}


@solver
def keep() -> Solver:
    """Asks no model: the scorer does all the work."""

    async def solve(state: TaskState, _generate: Generate) -> TaskState:
        return state

    return solve


@scorer(metrics=[mean()])
def compare(outcomes: dict[str, Outcome]) -> Scorer:
    async def score(state: TaskState, _target: Target) -> Score:
        kind, name = state.metadata["kind"], state.metadata["name"]

        def measure() -> Outcome:
            try:
                return KINDS[kind][1](name)
            except KeyboardInterrupt as stop:  # it must not cross the thread and loop
                raise RuntimeError("stopped") from stop

        # The reader starts an event loop of its own, so it needs another thread
        outcome = await anyio.to_thread.run_sync(measure)
        outcomes[f"{kind}/{name}"] = outcome
        right = not any(wrong for _, wrong in outcome.score.lines.values())
        return Score(value=int(right), metadata=asdict(outcome))

    return score


def seconds(times: list[int], percentile: int) -> str | None:
    """By nearest rank."""
    if not times:
        return None
    value = sorted(times)[(percentile * len(times) + 99) // 100 - 1]
    return f"{value // 1000}.{value % 1000:03d}"


def judge(key: str, line: dict, outcomes: dict[str, Outcome]) -> dict[str, Any]:
    if not line["measured"]:
        return {"status": "not measured"}
    if key == "silent_values":
        values = {
            f"{name}/{field}": {"value": text, "check": "not measured"}
            for name, o in outcomes.items()
            for field, text in (entry.split(": ", 1) for entry in o.score.silent)
        }
        return {"status": "published", "count": len(values), "values": values}
    if key == "seconds":
        times = [o.latency_ms for o in outcomes.values() if o.latency_ms is not None]
        return {
            "status": "published",
            "documents": len(times),
            "median": seconds(times, 50),
            "slowest_5_percent": seconds(times, 95),
        }
    # A line marked as measured that nothing counts has 0 of 0, so it is missed
    found = {n: o.score.lines.get(key, (0, [])) for n, o in outcomes.items()}
    misses = {name: wrong for name, (_, wrong) in found.items() if wrong}
    of = sum(count for count, _ in found.values())
    right = of - sum(map(len, misses.values()))
    status = "met" if "at_least_percent" in line else "published"
    if not of or right * 100 < line.get("at_least_percent", 0) * of:
        status = "missed"
    # Cut, never rounded up to a mark
    percent = f"{right * 100 // of}.{right * 1000 // of % 10}" if of else None
    counted = {"status": status, "right": right, "of": of}
    return counted | {"percent": percent, "misses": misses}


def report(documents: dict, outcomes: dict[str, Outcome]) -> dict[str, Any]:
    result = json.loads(PASS_LINES.read_bytes())  # the result has the same shape
    for kind, block in result["kinds"].items():
        found = {n: outcomes[f"{kind}/{n}"] for n in documents.get(kind, [])}
        block["lines"] = {k: judge(k, v, found) for k, v in block["lines"].items()}
    result["lines"] = {k: judge(k, v, {}) for k, v in result["lines"].items()}
    result["documents"] = documents
    result["problems"] = {key: o.problems for key, o in outcomes.items() if o.problems}
    result["problems"] |= {k: ["no documents"] for k, n in documents.items() if not n}
    return result


def summarize(result: dict[str, Any]) -> int:
    """Prints the pass lines, the misses and the problems; gives the exit code."""
    blocks = [(f"{kind} ", b["lines"]) for kind, b in result["kinds"].items()]
    missed = False
    for prefix, lines in [*blocks, ("", result["lines"])]:
        for key, line in lines.items():
            missed = missed or line["status"] == "missed"
            counts = f" {line['right']}/{line['of']}" if "of" in line else ""
            if "count" in line:
                counts = f" {line['count']}"
            if "median" in line:
                counts = f" median {line['median']}, slowest 5% "
                counts += f"{line['slowest_5_percent']}"
            sys.stdout.write(f"{prefix}{key}: {line['status']}{counts}\n")
            for name, value in line.get("values", {}).items():
                sys.stdout.write(f"silent {prefix}{name}: {value['value']}\n")
            for name, fields in line.get("misses", {}).items():
                sys.stdout.write(f"miss {prefix}{name} {key}: {', '.join(fields)}\n")
    for name, found in sorted(result["problems"].items()):
        for problem in found:
            sys.stdout.write(f"problem {name}: {problem}\n")
    return int(missed or bool(result["problems"]))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args(argv).out
    out.mkdir(parents=True, exist_ok=True)
    result_file, temporary = out / "result.json", out / "result.json.tmp"
    result_file.unlink(missing_ok=True)  # a stopped run must leave no old result
    temporary.unlink(missing_ok=True)

    settings.MODEL_MODE = "recorded"
    recordings.recording = False
    documents = {kind: names() for kind, (names, _) in KINDS.items()}
    samples = [
        Sample(input=name, id=f"{kind}/{name}", metadata={"kind": kind, "name": name})
        for kind, names in documents.items()
        for name in names
    ]
    outcomes: dict[str, Outcome] = {}
    if samples:
        task = inspect_ai.Task(dataset=samples, solver=keep(), scorer=compare(outcomes))
        log = inspect_ai.eval(
            task,
            model=None,
            max_samples=1,  # pypdfium2 is not thread safe
            display="none",
            log_dir=str(out / "log"),
            fail_on_error=True,
        )[0]
        if log.status != "success":
            sys.stdout.write("The run did not finish, so there is no result.\n")
            return 1

    result = report(documents, outcomes)
    text = json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False)
    temporary.write_bytes(f"{text}\n".encode())
    os.replace(temporary, result_file)
    return summarize(result)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
