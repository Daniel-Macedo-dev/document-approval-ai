"""Scores the saved model answers of the documents, and what the checks do with
them, against the pass lines and the accepted result.

Run from the repository root: bash scripts/check.sh evals. It calls no model and
needs no network. See docs/EVALUATION.md.
"""

import argparse
import asyncio
import hashlib
import json
import os
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass
from functools import partial
from pathlib import Path
from typing import Any

import anyio.to_thread
import inspect_ai
import measure_reading
import route
from inspect_ai.dataset import Sample
from inspect_ai.scorer import Score, Scorer, Target, mean, scorer
from inspect_ai.solver import Generate, Solver, TaskState, solver

from app.core.config import settings
from app.reading import Reading, ReadingCall, answer, contract, recordings, sheet_name
from app.reading.sheet import read_sheet
from app.schemas.cases import ReadField
from app.statuses import DocumentType, FieldState, RunStatus
from app.truth import TruthFile

# The two lines about where a document goes
FAULTY = "planted_faults_sent_as_consistent"
GOOD = "good_documents_sent_to_a_person"
PASS_LINES = Path(__file__).with_name("pass_lines.json")
# The documents received: a kind has to measure those of its folder
ARRIVAL = Path(__file__).parents[1] / "data" / "reference" / "arrival.json"
# The last accepted result. A person copies it here: the command never writes it
ACCEPTED = Path(__file__).with_name("accepted.json")
ROOT = Path(__file__).parents[1]
# The files that a result comes from, by their part of the fingerprints
FILES = {
    "reading_code": ("backend/app/reading/**/*.py", "backend/app/truth.py"),
    "check_code": (
        "backend/app/checks/**/*.py",
        "backend/app/flow/facts.py",
        "backend/app/flow/store.py",
        "backend/app/statuses.py",
        "backend/app/initial_data.py",
    ),
    "policy_text": ("docs/policies/*.md",),
}
# In the result for information, and not compared with the accepted one: a worse
# score shows in the numbers, and Git already names a change of code
NOT_COMPARED = ("reading_code", "check_code")
ABSENT = object()  # a key that only one of two results has
# The marks of a pass line. Any other key, such as a misspelled one, is a mistake
MARKS = {"at_least_percent", "at_least", "at_most", "at_most_percent"}
LINE_KEYS = MARKS | {"title", "measured", "of"}  # of goes with at_least
STATUSES = (RunStatus.done, RunStatus.model_error, RunStatus.reading_error)
# The status of a call whose answer was saved. Any other status is a problem
SAVED_ANSWER = (
    "ok",
    "the answer was cut",
    "the answer does not match the schema",
    "the model did not get the whole prompt",
)
NO_ANSWER = "no recorded answer"
# A sheet has no total, and its date is the day of the delivery
SHEET_CRITICAL = (
    "supplier_name",
    "supplier_cnpj",
    "order_number",
    "number",
    "delivered_on",
)
A_KIND = {
    DocumentType.invoice: "an invoice",
    DocumentType.contract: "a contract",
    DocumentType.delivery_sheet: "a delivery sheet",
}
type Scored = tuple[Reading, measure_reading.Score]


@dataclass
class Outcome:
    """What one document gives."""

    score: measure_reading.Score
    latency_ms: int | None  # of the model calls, as saved with the answers
    problems: list[str]
    faults: list[str] | None  # planted in it; None when its truth file is unreadable
    held: list[str]  # why it goes to a person; with no problem, none is consistent
    stops: dict[str, str]  # by silent field, the checks that stop its value


def names_of(kind: DocumentType, suffix: str) -> list[str]:
    folder = measure_reading.folder_of(kind)
    found = [*folder.glob(f"{suffix}/*.{suffix}"), *folder.glob("truth/*.json")]
    return sorted({path.stem for path in found})


def invoices() -> list[str]:
    return names_of(DocumentType.invoice, "pdf")


def got_of(reading: Reading) -> measure_reading.Got:
    return {f.name: (str(f.state), f.value, f.page) for f in reading.fields}


def critical_of(kind: DocumentType, truth: measure_reading.Expected) -> tuple[str, ...]:
    if kind == DocumentType.delivery_sheet:
        return SHEET_CRITICAL
    if kind == DocumentType.invoice:
        return measure_reading.CRITICAL
    # Of a contract also each price agreed
    prices = [n for n in truth if n.startswith("lines.") and n.endswith(".unit_price")]
    return (*measure_reading.CONTRACT_FIELDS, *prices)


def invoice_reading(name: str) -> Scored:
    reading, score, _ = measure_reading.read(name)
    return reading, score


def contract_reading(name: str) -> Scored:
    """Scored against every field of the truth file, lines included."""
    kind = DocumentType.contract
    reading, _, _ = measure_reading.read(name, kind)
    _, truth = measure_reading.truth_of(name, kind)
    done = reading.status == RunStatus.done
    critical = critical_of(kind, truth)
    return reading, measure_reading.score(got_of(reading), truth, done, critical)


def sheet_reading(name: str, confirmed: bool) -> Scored:
    """As the file arrives; or, `confirmed`, as after a person confirms the columns of
    its truth file: the header fields of that first reading, which may ask the model
    for those that code leaves missing, and the lines read from those columns."""
    kind = DocumentType.delivery_sheet
    folder = measure_reading.folder_of(kind)
    content = (folder / "xlsx" / f"{name}.xlsx").read_bytes()
    reading = asyncio.run(read_sheet(content))
    asked = [call.status for call in reading.model_calls]
    if confirmed:
        path = folder / "truth" / f"{name}.json"
        columns = TruthFile.model_validate_json(path.read_bytes()).columns
        lines = asyncio.run(read_sheet(content, columns))
        header = [f for f in reading.fields if not f.name.startswith("lines.")]
        # An answer that was cut or does not fit leaves nothing right, as elsewhere
        unusable = any(status in SAVED_ANSWER[1:] for status in asked)
        reading = lines.model_copy(
            update={
                "status": reading.status if unusable else lines.status,
                "fields": header + lines.fields,
                "model": reading.model,
                "prompt_version": reading.prompt_version,
                "model_calls": reading.model_calls,
            }
        )
    _, truth = measure_reading.truth_of(name, kind)
    got = got_of(reading)
    unsaved = asked == [NO_ANSWER]
    if unsaved:  # what was asked is a doubt, not an omission with no doubt
        got |= {
            key: (FieldState.unclear, None, None)
            for key, (state, _, _) in got.items()
            if state == FieldState.missing and not key.startswith("lines.")
        }
    done = unsaved or reading.status == RunStatus.done
    return reading, measure_reading.score(got, truth, done, SHEET_CRITICAL)


def spoils(kind: DocumentType, problems: list[str]) -> bool:
    """Whether nothing of a document counts. A sheet whose only problem is an answer
    that was not saved keeps what code read."""
    sheet = kind == DocumentType.delivery_sheet
    return bool(problems) and not (sheet and problems == [NO_ANSWER])


def measure_document(
    name: str,
    kind: DocumentType,
    read: Callable[[str], Scored],
    confirmed: bool = True,
) -> Outcome:
    """`confirmed` is what the checks are told of the columns of a sheet."""
    truth: measure_reading.Expected = {}
    fields: list[ReadField] = []
    calls: list[ReadingCall] = []
    problems: list[str] = []
    faults: list[str] | None = None
    held: list[str] = []
    stops: dict[str, str] = {}
    reading: Reading | None = None
    folder = measure_reading.folder_of(kind)
    suffix = "xlsx" if kind == DocumentType.delivery_sheet else "pdf"
    try:
        found, truth = measure_reading.truth_of(name, kind)
        path = folder / "truth" / f"{name}.json"
        file = TruthFile.model_validate_json(path.read_bytes())
        faults, expected = file.planted_faults, file.expected_route
        # Hidden text is a warning that changes no check: approved, it is a good one
        if faults == ["hidden_text"] and expected == "waiting_approval":
            faults = []
        if bool(faults) != (expected == "waiting_review"):
            problems.append(
                f"planted_faults is {faults} but expected_route is {expected}"
            )
            faults = None  # whether it has a fault is not known
        if kind == DocumentType.contract and found == DocumentType.amendment:
            problems.append("no code reads an amendment yet")
        elif found != kind:
            problems.append(f"the truth file is not of {A_KIND[kind]}")
        if kind == DocumentType.delivery_sheet and not file.columns:
            problems.append("the truth file has no columns")
    except Exception as error:
        problems.append(f"truth file missing or damaged ({type(error).__name__})")
    if not (folder / suffix / f"{name}.{suffix}").is_file():
        problems.append(f"{suffix.upper()} file missing")
    if not problems:
        try:
            reading, score = read(name)
            fields, calls = reading.fields, reading.model_calls
            if reading.status not in STATUSES:
                problems.append(f"unknown reading status '{reading.status}'")
            if reading.status == RunStatus.reading_error and not reading.pages_received:
                problems.append(f"{suffix.upper()} file damaged")
            problems += [
                f"unknown field state '{f.state}' of {f.name}"
                for f in fields
                if f.state not in tuple(FieldState)
            ]
            problems += [c.status for c in calls if c.status not in SAVED_ANSWER]
        except Exception as error:
            problems.append(f"could not be read ({type(error).__name__})")
    if reading is not None and not spoils(kind, problems):
        try:
            document = f"{kind}s/{name}"
            outputs = route.run(document, reading, confirmed)
            held = route.held(kind, reading, outputs)
            for entry in score.silent:
                field = entry.split(": ", 1)[0]
                right = truth.get(field)
                stops[field] = route.stopped_by(
                    document, reading, outputs, field, right, confirmed
                )
        except Exception as error:
            problems.append(f"the checks did not run ({type(error).__name__})")
    if spoils(kind, problems):  # nothing counts as right, all counts as unclear
        got: measure_reading.Got = {}
        for key in {*truth, *(f.name for f in fields)}:
            got[key] = (FieldState.unclear, None, None)
        critical = critical_of(kind, truth)
        score, calls = measure_reading.score(got, truth, False, critical), []
    # A call with no saved answer has no time: it was not 0 seconds
    times = [c.latency_ms for c in calls if c.status in SAVED_ANSWER]
    latency = sum(times) if times else None
    return Outcome(score, latency, problems, faults, held, stops)


# One more kind of document, or of answer, is one entry here (its names, how one is
# measured and its folder in arrival.json) and its lines in pass_lines.json
type Kind = tuple[Callable[[], list[str]], Callable[[str], Outcome], str]
contracts = partial(names_of, DocumentType.contract, "pdf")
sheets = partial(names_of, DocumentType.delivery_sheet, "xlsx")
KINDS: dict[str, Kind] = {
    "invoice": (
        invoices,
        partial(measure_document, kind=DocumentType.invoice, read=invoice_reading),
        "invoices/",
    ),
    "contract": (
        contracts,
        partial(measure_document, kind=DocumentType.contract, read=contract_reading),
        "contracts/",
    ),
    "sheet": (
        sheets,
        partial(
            measure_document,
            kind=DocumentType.delivery_sheet,
            read=partial(sheet_reading, confirmed=True),
        ),
        "delivery_sheets/",
    ),
    "sheet_as_it_arrives": (
        sheets,
        partial(
            measure_document,
            kind=DocumentType.delivery_sheet,
            read=partial(sheet_reading, confirmed=False),
            confirmed=False,
        ),
        "delivery_sheets/",
    ),
}


@solver
def keep() -> Solver:
    """Asks no model: the scorer does all the work."""

    async def solve(state: TaskState, generate: Generate) -> TaskState:  # noqa: ARG001
        return state

    return solve


@scorer(metrics=[mean()])
def compare(outcomes: dict[str, Outcome]) -> Scorer:
    async def score(state: TaskState, target: Target) -> Score:  # noqa: ARG001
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


def status_of(line: dict[str, Any], right: int, of: int) -> str:
    """Compared as whole numbers, so a count is never rounded up to a mark."""
    wrong = of - right
    met = (
        of >= max(1, line.get("of", 0))
        and right >= line.get("at_least", 0)
        and right * 100 >= line.get("at_least_percent", 0) * of
        and wrong <= line.get("at_most", of)
        and wrong * 100 <= line.get("at_most_percent", 100) * of
    )
    if not met:
        return "missed"
    return "met" if MARKS & line.keys() else "published"


def routed(
    key: str, outcomes: dict[str, Outcome]
) -> tuple[int, int, dict[str, list[str]]]:
    """For a line about where documents go: how many are right, of how many, and the
    misses. With its truth file unreadable a document is in neither line."""
    faulty = key == FAULTY
    found = {
        name: o
        for name, o in outcomes.items()
        if o.faults is not None and bool(o.faults) == faulty
    }
    misses: dict[str, list[str]] = {}
    for name, o in found.items():
        reasons = o.problems or o.held
        if faulty and not reasons:  # sent on as consistent
            misses[name] = o.faults or []
        elif not faulty and reasons:
            misses[name] = reasons
    # A document with a problem is never right
    right = sum(name not in misses and not o.problems for name, o in found.items())
    return right, len(found), misses


def judge(
    key: str,
    line: dict[str, Any],
    outcomes: dict[str, Outcome],
    incomplete: bool = False,
    beside: bool = False,
) -> dict[str, Any]:
    """`beside`: not measured, so counted, and never met or missed."""
    unknown = sorted(line.keys() - LINE_KEYS)
    if unknown:  # a misspelled mark must not leave its line with no mark
        return {"status": "missed", "unknown_keys": unknown}
    if not line["measured"] and not beside:
        return {"status": "not measured"}
    # These two are only published: a mark on them must not look like it holds
    marks = sorted(line.keys() & (MARKS | {"of"}))
    unused: dict[str, Any] = {}
    if marks and not beside:
        unused = {"status": "missed", "marks_not_compared": marks}
    if key == "silent_values":
        values = {
            f"{name}/{field}": {"value": text, "check": o.stops[field]}
            for name, o in outcomes.items()
            for field, text in (entry.split(": ", 1) for entry in o.score.silent)
        }
        status = "published" if values else "none measured"
        status = "not measured" if beside else status
        return {"status": status, "count": len(values), "values": values} | unused
    if key == "seconds":
        times = [o.latency_ms for o in outcomes.values() if o.latency_ms is not None]
        return {
            "status": "not measured" if beside else "published",
            "documents": len(times),
            "median": seconds(times, 50),
            "slowest_5_percent": seconds(times, 95),
        } | unused
    # A line marked as measured that nothing counts has 0 of 0, so it is missed
    if key in (FAULTY, GOOD):
        right, of, misses = routed(key, outcomes)
    else:
        found = {n: o.score.lines.get(key, (0, [])) for n, o in outcomes.items()}
        misses = {name: wrong for name, (_, wrong) in found.items() if wrong}
        of = sum(count for count, _ in found.values())
        right = of - sum(map(len, misses.values()))
    status = "not measured" if beside else status_of(line, right, of)
    if incomplete and status == "met":  # never met about less than it should measure
        status = "missed"
    # Cut, never rounded up to a mark
    percent = f"{right * 100 // of}.{right * 1000 // of % 10}" if of else None
    counted = {"status": status, "right": right, "of": of}
    return counted | {"percent": percent, "misses": misses}


def judged(
    key: str,
    line: dict[str, Any],
    outcomes: dict[str, Outcome],
    incomplete: bool,
    beside: bool = False,
) -> dict[str, Any]:
    """The line of the result, with the marks of its pass line, so that a loosened
    mark differs from the accepted result."""
    marks = {k: line[k] for k in line.keys() & (MARKS | {"of"})}
    found = judge(key, line, outcomes, incomplete, beside)
    return found | {"marks": marks} if marks else found


def miscounted(block: dict[str, Any], folder: str, names: list[str]) -> str | None:
    """Why the documents are not those the pass lines ask for, naming them."""
    arrived = [row["document"] for row in json.loads(ARRIVAL.read_bytes())]
    listed = {e.removeprefix(folder) for e in arrived if e.startswith(folder)}
    extra = sorted(set(names) - listed)
    missing = sorted(listed - set(names))
    wanted = block.get("documents", "no number")
    if len(names) == wanted and not extra and not missing:
        return None
    return (
        f"{len(names)} documents, the pass lines say {wanted}"
        f" (missing: {', '.join(missing) or 'none'};"
        f" not in arrival.json: {', '.join(extra) or 'none'})"
    )


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def digest(value: Any) -> str:
    return sha256(json.dumps(value, sort_keys=True).encode())


def digest_files(root: Path, *patterns: str) -> str:
    """Of paths and contents, so a renamed, added or removed file changes it."""
    found = {
        path.relative_to(root).as_posix(): sha256(path.read_bytes())
        for pattern in patterns
        for path in root.glob(pattern)
    }
    return digest(found)


def fingerprints() -> dict[str, Any]:
    """What a result is made from, so that a change of it is named."""
    data = measure_reading.DATA
    arrived = {row["document"] for row in json.loads(ARRIVAL.read_bytes())}
    documents: dict[str, str] = {}
    for key in arrived | {f"invoices/{name}" for name in invoices()}:
        folder, name = key.split("/")
        base = measure_reading.INVOICES if folder == "invoices" else data / folder
        files = (f"pdf/{name}.*", f"xlsx/{name}.*", f"truth/{name}.json")
        documents[key] = digest_files(base, *files)
    for path in data.glob("reference/*.json"):
        key = f"reference/{path.name}"
        documents[key] = digest_files(data, key)
    schema = answer.InvoiceAnswer.model_json_schema()
    prompts = [answer.RULES, answer.QUESTION, answer.PROMPT_VERSION, schema]
    prompts += [contract.RULES, contract.QUESTION, contract.PROMPT_VERSION]
    prompts.append(contract.ContractAnswer.model_json_schema())
    prompts += [sheet_name.RULES, sheet_name.QUESTION, sheet_name.PROMPT_VERSION]
    prompts.append(sheet_name._FIELDS)
    parts = {part: digest_files(ROOT, *paths) for part, paths in FILES.items()}
    return parts | {
        "prompts": digest(prompts),
        "model": digest([settings.MODEL_NAME, answer.OPTIONS]),
        "documents": documents,
    }


def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """For the pass lines: of a key that stands twice, json keeps only the last."""
    keys = [key for key, _ in pairs]
    if twice := sorted({key for key in keys if keys.count(key) > 1}):
        raise ValueError(f"key twice: {', '.join(twice)}")
    return dict(pairs)


def report(
    documents: dict[str, list[str]],
    outcomes: dict[str, Outcome],
    result: dict[str, Any],  # the pass lines: the result has their shape
) -> dict[str, Any]:
    problems = {key: o.problems for key, o in outcomes.items() if o.problems}
    problems |= {k: ["no documents"] for k, n in documents.items() if not n}
    for kind, (_, _, folder) in KINDS.items():
        block = result["kinds"].get(kind)
        wrong = (
            "not in the pass lines"
            if block is None
            else miscounted(block, folder, documents[kind])
        )
        if wrong:
            problems.setdefault(kind, []).append(wrong)
    # What is not measured is counted and named apart, and fails nothing
    beside = {k for k, b in result["kinds"].items() if b.get("measured") is False}
    apart = {n: problems.pop(n) for n in list(problems) if n.split("/")[0] in beside}
    incomplete = {key.split("/")[0] for key in problems}  # kinds with a problem
    for kind, block in result["kinds"].items():
        found = {n: outcomes[f"{kind}/{n}"] for n in documents.get(kind, [])}
        short = kind in incomplete
        block["lines"] = {  # a line not measured keeps its numbers, as a kind does
            k: judged(k, v, found, short, kind in beside or v.get("measured") is False)
            for k, v in block["lines"].items()
        }
        if kind in beside:
            block["problems"] = {
                n: p for n, p in apart.items() if n.split("/")[0] == kind
            }
    counted = {n: o for n, o in outcomes.items() if n.split("/")[0] not in beside}
    result["lines"] = {  # over the documents of the measured kinds
        k: judged(k, v, counted, bool(problems)) for k, v in result["lines"].items()
    }
    result["documents"] = documents
    result["problems"] = problems
    result["fingerprints"] = fingerprints()
    return result


def summarize(result: dict[str, Any]) -> int:
    """Prints the pass lines, the misses and the problems; gives the exit code."""
    blocks = [(f"{kind} ", b["lines"]) for kind, b in result["kinds"].items()]
    missed = False
    for prefix, lines in [*blocks, ("", result["lines"])]:
        for key, line in lines.items():
            missed = missed or line["status"] == "missed"
            counts = f" {line['right']}/{line['of']}" if "of" in line else ""
            if "unknown_keys" in line:
                counts = f", unknown keys: {', '.join(line['unknown_keys'])}"
            if "count" in line:  # with no value, no number: nothing was measured
                counts = f" {line['count']}" if line["count"] else ""
            if line.get("median"):
                counts = f" median {line['median']}, slowest 5% "
                counts += f"{line['slowest_5_percent']}"
            if "marks_not_compared" in line:
                marks = ", ".join(line["marks_not_compared"])
                counts += f", mark not compared: {marks}"
            sys.stdout.write(f"{prefix}{key}: {line['status']}{counts}\n")
            if line["status"] == "not measured":
                continue  # its misses and values stay in the result file
            for name, value in line.get("values", {}).items():
                text = f"{value['value']}; check: {value['check']}"
                sys.stdout.write(f"silent {prefix}{name}: {text}\n")
            for name, fields in line.get("misses", {}).items():
                sys.stdout.write(f"miss {prefix}{name} {key}: {', '.join(fields)}\n")
    problems = dict(result["problems"])
    for block in result["kinds"].values():
        problems |= block.get("problems", {})
    for name, found in sorted(problems.items()):
        for problem in found:
            sys.stdout.write(f"problem {name}: {problem}\n")
    return int(missed or bool(result["problems"]))


def differences(old: Any, new: Any, path: str = "") -> list[str]:
    """One line for each leaf that differs: its dotted path and both values."""
    if isinstance(old, dict) and isinstance(new, dict):
        return [
            line
            for key in sorted(old.keys() | new.keys())
            for line in differences(
                old.get(key, ABSENT),
                new.get(key, ABSENT),
                f"{path}.{key}" if path else key,
            )
        ]
    if old == new:
        return []
    before, after = (
        "missing" if value is ABSENT else json.dumps(value, ensure_ascii=False)
        for value in (old, new)
    )
    return [f"{path}: {before} -> {after}"]


def serialized(result: dict[str, Any]) -> bytes:
    text = json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False)
    return f"{text}\n".encode()


def unaccepted(written: bytes) -> list[str]:
    """Why the result just written is not the accepted one. It is compared byte for
    byte, with the accepted file's digests of the code in the place of its own."""
    try:
        accepted = ACCEPTED.read_bytes()
        old = json.loads(accepted)
    except (OSError, ValueError) as error:
        return [f"accepted.json is missing or unreadable ({type(error).__name__})"]
    new = json.loads(written)
    theirs = old.get("fingerprints") if isinstance(old, dict) else None
    if isinstance(theirs, dict):  # a digest that it lacks stays, and is a difference
        new["fingerprints"] |= {k: theirs[k] for k in NOT_COMPARED if k in theirs}
    if accepted == serialized(new):
        return []
    found = differences(old, new)
    return found or ["accepted.json is not byte for byte what the command writes"]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args(argv).out
    out.mkdir(parents=True, exist_ok=True)
    result_file, temporary = out / "result.json", out / "result.json.tmp"
    result_file.unlink(missing_ok=True)  # a stopped run must leave no old result
    temporary.unlink(missing_ok=True)
    try:
        pass_lines = json.loads(PASS_LINES.read_bytes(), object_pairs_hook=unique)
    except ValueError as error:
        sys.stdout.write(f"{PASS_LINES.name}: {error}\n")
        return 1

    settings.MODEL_MODE = "recorded"
    recordings.recording = False
    documents = {kind: names() for kind, (names, _, _) in KINDS.items()}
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

    result = report(documents, outcomes, pass_lines)
    written = serialized(result)
    temporary.write_bytes(written)
    os.replace(temporary, result_file)
    code = summarize(result)
    changes = unaccepted(written)
    for change in changes:
        sys.stdout.write(f"not the accepted result: {change}\n")
    if changes:
        sys.stdout.write(
            "To accept this result, copy evals/out/result.json to"
            " evals/accepted.json and commit it.\n"
        )
    return int(code or bool(changes))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
