"""Asks the real model to explain fictitious cases, and shows what the guard does.

Run in the check image, from /app, with MODEL_MODE=live:
python evals/record_explanation.py
"""

import argparse
import sys
import uuid

from app.core.config import settings
from app.explanation import explain
from app.explanation.model import by_model, question_of
from app.initial_data import PASSAGE, POLICIES_DIR
from app.reading import recordings
from app.schemas.cases import CaseCheck, CaseFinding, Passage
from app.statuses import CheckOutcome, Reason, Rule


def passage(policy: str, section: str) -> Passage:
    """A passage of the policies, as they are written."""
    path = POLICIES_DIR / f"{policy}.md"
    for line in path.read_text(encoding="utf-8").splitlines():
        if (found := PASSAGE.fullmatch(line.strip())) and found[1] == section:
            key = uuid.uuid5(uuid.NAMESPACE_URL, f"{policy} {section}")
            return Passage(id=key, policy_code=policy, section=section, text=found[2])
    raise ValueError(f"{policy} has no section {section}")


def failed(
    rule: Rule,
    reason: Reason,
    policy: str,
    section: str,
    *,
    expected: dict[str, str | int] | None = None,
    found: dict[str, str | int] | None = None,
    difference: dict[str, str | int] | None = None,
) -> CaseCheck:
    finding = CaseFinding(
        reason=reason,
        expected=expected or {},
        found=found or {},
        difference=difference or {},
        fields=[],
        passage=passage(policy, section),
        contract=None,
    )
    return CaseCheck(rule=rule, result=CheckOutcome.fail, findings=[finding])


def cases() -> dict[str, list[CaseCheck]]:
    """The first two are those of the tests of the step: their questions are the
    keys of the recordings that the tests read.
    """
    above = failed(
        Rule.K6,
        Reason.total_above_tolerance,
        "POL-07",
        "3.2",
        expected={"order_total": "5000.00", "maximum": "5100.00"},
        found={"charged": "5900.00"},
        difference={"amount": "900.00", "percent": "18.00"},
    )
    recipient = failed(Rule.K1, Reason.other_recipient, "POL-01", "3.1")
    total = failed(
        Rule.K3,
        Reason.total_differs,
        "POL-07",
        "2.2",
        expected={"total": "5900.00"},
        found={"total": "5900.01"},
        difference={"amount": "0.01"},
    )
    line = failed(
        Rule.K3,
        Reason.line_total_differs,
        "POL-07",
        "2.1",
        expected={"line": "2", "line_total": "500.00"},
        found={"line_total": "550.00"},
        difference={"amount": "50.00"},
    )
    return {
        "above the order": [above],
        "other recipient, total differs": [recipient, total],
        "inactive supplier, above the order": [
            failed(Rule.K1, Reason.inactive_supplier, "POL-01", "2.1"),
            above,
        ],
        "a line that differs": [line],
        "same number": [failed(Rule.K7, Reason.same_number, "POL-06", "2.2")],
    }


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true", help="keep the answers")
    options = parser.parse_args(arguments)
    if settings.MODEL_MODE != "live":
        parser.error("needs MODEL_MODE=live")

    before, recordings.recording = recordings.recording, options.record
    try:
        for name, checks in cases().items():
            coded = explain(checks)
            assert coded, f"code has no text for: {name}"
            heard: list[str] = []
            _, call = by_model(checks, coded, heard=heard)
            sys.stdout.write(
                f"## {name}\n\nQuestion:\n{question_of(checks)}\n\n"
                f"Model:\n{heard[0] if heard else '(no text)'}\n\n"
                f"Status: {call.status}\n\n"
            )
    finally:
        recordings.recording = before


if __name__ == "__main__":
    main()
