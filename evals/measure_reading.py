"""Measures the reading of the committed documents against their truth files.

Run in the check image, from /app: python evals/measure_reading.py --out <dir>
Invoices by default; --type contract measures the contracts.
"""

import argparse
import asyncio
import sys
import time
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from app.core.config import settings
from app.reading import Reading, read_document, recordings
from app.statuses import DocumentType, RunStatus
from app.truth import TruthFile

DATA = Path(__file__).parents[1] / "data"
INVOICES = DATA / "invoices"
CRITICAL = (
    "supplier_name",
    "supplier_cnpj",
    "order_number",
    "number",
    "issue_date",
    "total",
)
# The header fields of a contract, the only ones that this command compares
CONTRACT_FIELDS = (
    "number",
    "supplier_name",
    "supplier_cnpj",
    "recipient_cnpj",
    "valid_from",
    "valid_until",
    "payment_term_days",
)
# What the report says of the fields counted, by the type of document
COUNTED = {
    DocumentType.invoice: "Critical fields: supplier name and CNPJ, order number,"
    " number, issue date, total. Check fields: all but supplier name and"
    " descriptions.",
    DocumentType.contract: "Only the fields read so far are compared. Critical"
    " fields: number, supplier name and CNPJ, recipient CNPJ, validity dates and"
    " payment term. Check fields: all of these but supplier name.",
}
NUMBERS = {
    "quantity",
    "unit_price",
    "line_total",
    "freight",
    "other_charges",
    "taxes",
    "discount",
    "total",
}
TABLE = (
    "| Document | Status | Model status | Model s | Total s | Critical right |"
    " Check fields right | Unclear, should be found | Wrong with no doubt |\n"
    "|---|---|---|---|---|---|---|---|---|"
)

Got = dict[str, tuple[str, str | None, int | None]]  # state, value, page
Expected = dict[str, tuple[str, int]]  # value, page


@dataclass
class Score:
    critical: tuple[int, int]  # right, of how many
    used: tuple[int, int]  # the same for every field a check uses
    unclear: list[str]  # names that should have been found
    silent: list[str]  # wrong or left out, with no sign of doubt
    lines: dict[str, tuple[int, list[str]]]  # by pass line: how many, the wrong ones


def same(name: str, got: str, expected: str) -> bool:
    kind = name.removesuffix(".2").rsplit(".", 1)[-1]
    if kind in NUMBERS:
        try:
            return Decimal(got) == Decimal(expected)
        except InvalidOperation:
            return False
    if kind in ("supplier_name", "description"):
        return " ".join(got.split()).casefold() == " ".join(expected.split()).casefold()
    return got == expected


def score(
    got: Got,
    truth: Expected,
    done: bool = True,
    critical: tuple[str, ...] = CRITICAL,
) -> Score:
    """With `done` false, the status of the reading is the doubt about omissions."""

    def state(name: str) -> str:
        return got[name][0] if name in got else "missing"

    def right(name: str) -> bool:
        if name not in truth:
            return state(name) == "missing"
        if state(name) != "found":
            return False
        _, value, page = got[name]
        expected, expected_page = truth[name]
        return page == expected_page and same(name, value or "", expected)

    def count(names: list[str] | tuple[str, ...]) -> tuple[int, int]:
        return sum(map(right, names)) if done else 0, len(names)

    names = {name for name in got if state(name) != "missing"} | set(truth)
    used = [
        name
        for name in names
        if name != "supplier_name" and not name.endswith(".description")
    ]
    no_doubt = {"found", "missing"} if done else {"found"}
    silent = []
    for name in sorted(names):
        if state(name) not in no_doubt or right(name):
            continue
        wanted = truth.get(name)
        expected = f"{wanted[0]} (page {wanted[1]})" if wanted else "nothing"
        if state(name) == "missing":
            silent.append(f"{name}: missing, expected {expected}")
        else:
            _, value, page = got[name]
            silent.append(f"{name}: got {value} (page {page}), expected {expected}")
    unclear = sorted(name for name in truth if state(name) == "unclear")
    # All fields are also the supplier name and the descriptions
    groups: dict[str, Collection[str]] = {
        "critical_fields": critical,
        "check_fields": used,
        "all_fields": names,
    }
    lines = {
        line: (len(group), sorted(n for n in group if not (done and right(n))))
        for line, group in groups.items()
    }
    return Score(count(critical), count(used), unclear, silent, lines)


def folder_of(kind: DocumentType) -> Path:
    return INVOICES if kind == DocumentType.invoice else DATA / f"{kind}s"


def truth_of(
    name: str, kind: DocumentType = DocumentType.invoice
) -> tuple[DocumentType, Expected]:
    truth = TruthFile.model_validate_json(
        (folder_of(kind) / "truth" / f"{name}.json").read_bytes()
    )
    return truth.type, {key: (f.value, f.page) for key, f in truth.fields.items()}


def read(
    name: str, kind: DocumentType = DocumentType.invoice
) -> tuple[Reading, Score, float]:
    content = (folder_of(kind) / "pdf" / f"{name}.pdf").read_bytes()
    found_type, expected = truth_of(name, kind)
    started = time.perf_counter()
    reading = asyncio.run(read_document(content, found_type))
    seconds = time.perf_counter() - started
    got = {f.name: (str(f.state), f.value, f.page) for f in reading.fields}
    critical: tuple[str, ...] = CRITICAL
    if kind == DocumentType.contract:
        critical = CONTRACT_FIELDS
        got = {key: got[key] for key in got if key in critical}
        expected = {key: expected[key] for key in expected if key in critical}
    done = reading.status == RunStatus.done
    return reading, score(got, expected, done, critical), seconds


def one_pass(kind: DocumentType, names: list[str], folder: Path) -> str:
    """Reads each document once and gives the table and the lists of errors."""
    folder.mkdir(parents=True, exist_ok=True)
    rows = [TABLE]
    silent: list[str] = []
    unclear: list[str] = []
    totals = [0.0, 0.0]
    counts = [0] * 6
    for name in names:
        reading, found, seconds = read(name, kind)
        (folder / f"{name}.json").write_bytes(
            f"{reading.model_dump_json(indent=2)}\n".encode()
        )
        model_seconds = sum(call.latency_ms for call in reading.model_calls) / 1000
        status = ", ".join(call.status for call in reading.model_calls) or "not asked"
        numbers = (*found.critical, *found.used, len(found.unclear), len(found.silent))
        counts = [a + b for a, b in zip(counts, numbers, strict=True)]
        totals = [totals[0] + model_seconds, totals[1] + seconds]
        rows.append(
            f"| {name} | {reading.status} | {status} | {model_seconds:.1f} |"
            f" {seconds:.1f} | {numbers[0]}/{numbers[1]} | {numbers[2]}/{numbers[3]} |"
            f" {numbers[4]} | {numbers[5]} |"
        )
        silent += [f"- {name} {line}" for line in found.silent]
        unclear += [f"- {name} {field}" for field in found.unclear]
    rows.append(
        f"| **Total** | | | {totals[0]:.1f} | {totals[1]:.1f} |"
        f" {counts[0]}/{counts[1]} | {counts[2]}/{counts[3]} |"
        f" {counts[4]} | {counts[5]} |"
    )
    return "\n".join(
        [
            *rows,
            "",
            f"Critical fields right: {counts[0]}/{counts[1]}"
            f" ({100 * counts[0] / counts[1]:.1f}%)",
            "",
            "Wrong values with no sign of doubt:",
            "",
            *(silent or ["- none"]),
            "",
            "Unclear values that should be found:",
            "",
            *(unclear or ["- none"]),
        ]
    )


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docs", help="for example inv-01,inv-12; default all")
    parser.add_argument(
        "--type",
        type=DocumentType,
        choices=list(COUNTED),
        default=DocumentType.invoice,
    )
    parser.add_argument("--record", action="store_true", help="keep the answers")
    parser.add_argument("--passes", type=int, default=1)
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args(arguments)
    if options.record and settings.MODEL_MODE != "live":
        parser.error("--record needs MODEL_MODE=live")
    kind: DocumentType = options.type
    if options.docs:
        names = options.docs.split(",")
    else:  # the folder of the contracts holds the amendments too
        every = (folder_of(kind) / "truth").glob("*.json")
        names = sorted(p.stem for p in every if truth_of(p.stem, kind)[0] == kind)

    report = [
        f"# Reading of the {kind}s",
        "",
        f"Model {settings.MODEL_NAME}, mode {settings.MODEL_MODE},"
        f" {date.today().isoformat()}, {len(names)} documents.",
        "",
        f"{COUNTED[kind]} Right means"
        " found with the value and page of the truth file, or missing where it has"
        " none. A value that a finished reading leaves out is wrong with no doubt."
        " Model s is the time the model's answer reports.",
    ]
    before, recordings.recording = recordings.recording, options.record
    try:
        for number in range(1, options.passes + 1):
            several = options.passes > 1
            folder = options.out / f"pass-{number}" if several else options.out
            report += ["", f"## Pass {number}", "", one_pass(kind, names, folder)]
    finally:
        recordings.recording = before
    text = "\n".join(report) + "\n"
    (options.out / "report.md").write_bytes(text.encode())
    sys.stdout.write(text)


if __name__ == "__main__":
    main()
