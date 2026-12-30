"""What the checks share: reading fields, normalising and building a result."""

import re
import uuid
from collections.abc import Callable, Collection, Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from app.checks import CheckOutput, Facts, OtherCase
from app.reading import Reading
from app.statuses import (
    CaseStatus,
    CheckOutcome,
    FieldState,
    Finding,
    Reason,
    RunStatus,
)

CENT = Decimal("0.01")
# A case in these statuses counts whenever it was received
COUNTED_ALWAYS = frozenset({CaseStatus.approved, CaseStatus.posting, CaseStatus.posted})
Values = dict[str, str | int]


def as_cnpj(text: str) -> str | None:
    digits = re.sub(r"[^0-9]", "", text)
    return digits if len(digits) == 14 else None


def as_number(text: str) -> str | None:
    """An order, contract, sheet, invoice or item number, ready to compare."""
    kept = "".join(char for char in text.upper() if char.isalnum())
    return (kept.lstrip("0") or "0") if kept else None


def as_amendment_number(text: str) -> int | None:
    """From 1 to 999999, in the digits 0 to 9, with spaces around allowed."""
    digits = re.fullmatch(r" *0*([1-9][0-9]{0,5}) *", text)
    return int(digits[1]) if digits else None


def as_decimal(text: str) -> Decimal | None:
    plain = re.fullmatch(r"-?[0-9]{1,12}(\.[0-9]{1,6})?", text)
    return Decimal(text) if plain else None


def as_date(text: str) -> date | None:
    """Only YYYY-MM-DD, though Python also reads other ISO forms."""
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def read[T](
    reading: Reading, name: str, parse: Callable[[str], T | None]
) -> tuple[T | None, Reason | None]:
    """The value of a field, or why there is none."""
    field = next((field for field in reading.fields if field.name == name), None)
    if field is None or field.state == FieldState.missing:
        return None, Reason.data_missing
    value: T | None = None
    if field.state == FieldState.found and field.value is not None:
        value = parse(field.value)
    return value, Reason.data_unclear if value is None else None


def printed(reading: Reading, name: str) -> str:
    return next((f.value or "" for f in reading.fields if f.name == name), "")


def line_numbers(reading: Reading) -> list[int]:
    matches = (re.match(r"lines\.([0-9]+)\.", f.name) for f in reading.fields)
    return sorted({int(match[1]) for match in matches if match})


def money(value: Decimal) -> str:
    cents = value.quantize(CENT)
    return f"{cents if cents == value else value:f}"


def fits_price_column(value: Decimal) -> bool:
    """Whether contract_term.max_price, Numeric(14, 4), holds the value exactly."""
    return value < 10**10 and value == value.quantize(Decimal("0.0001"))


def percent(part: Decimal, whole: Decimal) -> str:
    """Rounded half up to 2 places."""
    value = (part * 100 / whole).quantize(CENT, ROUND_HALF_UP)
    return f"{+value:f}"  # the plus turns -0.00 into 0.00


def units(value: Decimal) -> str:
    return f"{value.normalize():f}"


def counted(facts: Facts, if_before: Collection[CaseStatus]) -> list[OtherCase]:
    """The other cases that count (RULES.md, "Other cases"), oldest first."""
    own = (facts.received_at, facts.case_id)  # at the same time, the id decides
    cases = sorted(facts.other_cases, key=lambda case: (case.received_at, case.id))
    return [
        case
        for case in cases
        if case.id != facts.case_id
        and (
            case.status in COUNTED_ALWAYS
            or (case.status in if_before and (case.received_at, case.id) < own)
        )
    ]


class Report:
    """The findings of one check, and the result they give."""

    def __init__(self, facts: Facts, policy: str) -> None:
        self.facts = facts
        self.policy = policy
        self.findings: list[Finding] = []

    def add(
        self,
        section: str,
        reason: Reason | None,
        fields: Sequence[str] = (),
        expected: Values | None = None,
        found: Values | None = None,
        difference: Values | None = None,
        contract_term_id: uuid.UUID | None = None,
        policy: str | None = None,  # when the rule is in another policy
    ) -> None:
        self.findings.append(
            Finding(
                reason=reason,
                expected=expected or {},
                found=found or {},
                difference=difference or {},
                fields=list(fields),
                passage_id=self.facts.passages[(policy or self.policy, section)],
                contract_term_id=contract_term_id,
            )
        )

    def unknown(
        self,
        section: str,
        reason: Reason,
        data: str,
        fields: Sequence[str] = (),
        policy: str | None = None,
    ) -> None:
        """A cannot_check: `data` says what is not known."""
        self.add(section, reason, fields, found={"missing": data}, policy=policy)

    def output(
        self,
        section: str,
        fields: Sequence[str] = (),
        expected: Values | None = None,
        found: Values | None = None,
        difference: Values | None = None,
        contract_term_id: uuid.UUID | None = None,
    ) -> CheckOutput:
        """The result. The arguments make the finding of a pass."""
        # Only a cannot_check says that something is "missing"
        failed = any("missing" not in finding.found for finding in self.findings)
        status = self.facts.reading.status
        if status != RunStatus.done and not failed:
            self.findings = []
            if status == RunStatus.model_error:
                self.unknown(section, Reason.model_error, "model")
            else:
                self.unknown(section, Reason.data_missing, "reading")
        result = CheckOutcome.fail if failed else CheckOutcome.cannot_check
        if not self.findings:
            result = CheckOutcome.pass_
            self.add(
                section, None, fields, expected, found, difference, contract_term_id
            )
        return CheckOutput(result=result, findings=self.findings)
