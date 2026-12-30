"""Records again the saved model answers of the invoices, the contracts and the
delivery sheets, with the real model, in one pass.

Run by a person, in the check image, from /app, with MODEL_MODE=live and
data/recordings mounted: python evals/record.py --out <dir>
"""

import argparse
import shutil
import sys
from collections.abc import Callable
from functools import partial
from pathlib import Path

import evaluate
import httpx
import measure_reading

from app.core.config import settings
from app.reading import recordings
from app.statuses import DocumentType


def refusal() -> str | None:
    """Why the model may not be asked now."""
    if settings.MODEL_MODE != "live":
        return "MODEL_MODE is not live"
    try:
        response = httpx.get(f"{settings.OLLAMA_URL}/api/ps", timeout=10)
        loaded = response.raise_for_status().json()["models"]
    except Exception as error:
        return f"the model server cannot be reached ({type(error).__name__})"
    if loaded:
        return "the model server has a model loaded, so someone else may be using it"
    return None


def read_all() -> int:
    """Reads every document and gives the number of calls with no saved answer."""
    kind = DocumentType.contract
    contracts = [  # their folder holds the amendments too
        name
        for name in evaluate.contracts()
        if measure_reading.truth_of(name, kind)[0] == kind
    ]
    # A sheet with no columns given, as it arrives, is the only one that asks
    as_it_arrives = partial(evaluate.sheet_reading, confirmed=False)
    kinds: list[tuple[str, list[str], Callable[[str], evaluate.Scored]]] = [
        ("invoices", evaluate.invoices(), evaluate.invoice_reading),
        ("contracts", contracts, evaluate.contract_reading),
        ("delivery_sheets", evaluate.sheets(), as_it_arrives),
    ]
    documents = asked = unsaved = 0
    for folder, names, read in kinds:
        for name in names:
            calls = read(name)[0].model_calls
            statuses = ", ".join(call.status for call in calls) or "not asked"
            seconds = sum(call.latency_ms for call in calls) / 1000
            sys.stdout.write(f"{folder}/{name}: {statuses}, {seconds:.1f} s\n")
            documents += 1
            asked += len(calls)
            unsaved += sum(c.status not in evaluate.SAVED_ANSWER for c in calls)
    sys.stdout.write(
        f"{documents} documents, {asked} calls asked, {unsaved} with no saved answer\n"
    )
    return unsaved


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.set_defaults(record=True)  # this command always saves the answers
    options = parser.parse_args(arguments)
    staging = options.out / "recordings"
    real, before = recordings.DIRECTORY, recordings.recording
    problem = refusal()
    if staging.resolve() == real.resolve():  # it is emptied below
        problem = "--out would empty the recordings folder"
    if problem:
        sys.stdout.write(f"refused: {problem}\n")
        return 2
    if staging.exists():  # answers of a pass that was stopped
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    recordings.DIRECTORY, recordings.recording = staging, options.record
    try:
        unsaved = read_all()
    finally:
        recordings.DIRECTORY, recordings.recording = real, before
    if unsaved:
        sys.stdout.write("Nothing was copied into the recordings.\n")
        return 1
    real.mkdir(parents=True, exist_ok=True)
    for path in staging.glob("*.json"):
        shutil.copyfile(path, real / path.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
