"""The explanation that code writes (docs/EXPLANATION.md)."""

import logging
from collections.abc import Callable
from decimal import Decimal

from app.explanation.guard import refusals
from app.schemas.cases import CaseCheck, CaseFinding, Explanation
from app.statuses import CheckOutcome, Reason

logger = logging.getLogger(__name__)


def _number(value: str | int) -> str:
    """The Brazilian form, with the decimal places that the finding has."""
    return f"{Decimal(value):,f}".translate(str.maketrans(",.", ".,"))


def _total_above_tolerance(finding: CaseFinding) -> str:
    expected, difference = finding.expected, finding.difference
    charged = f"A soma cobrada no pedido é de R$ {_number(finding.found['charged'])}"
    rule = (
        f"Vale a {finding.passage.policy_code}, seção {finding.passage.section}: "
        "uma pessoa precisa decidir."
    )
    # An order of zero has no percent, and the guard refuses "R$ 0,00"
    if not Decimal(expected["order_total"]):
        return f"{charged}, acima do total do pedido. {rule}"
    # One that rounds to 0,00% says nothing, and the guard refuses it too
    percent = difference["percent"]
    shown = f" ({_number(percent)}%)" if Decimal(percent) else ""
    return (
        f"{charged}, acima do máximo de R$ {_number(expected['maximum'])}. "
        f"A diferença para o total do pedido, de R$ {_number(expected['order_total'])}, "
        f"é de R$ {_number(difference['amount'])}{shown}. {rule}"
    )


# The reasons that have a sentence
_SENTENCES: dict[Reason, Callable[[CaseFinding], str]] = {
    Reason.total_above_tolerance: _total_above_tolerance,
}


def _not_passed(checks: list[CaseCheck]) -> list[CaseFinding]:
    return [
        finding
        for check in checks
        if check.result != CheckOutcome.pass_
        for finding in check.findings
    ]


def by_code(checks: list[CaseCheck]) -> Explanation:
    """Every finding of a check that is not a pass must have a sentence."""
    findings = _not_passed(checks)
    return Explanation(
        text=" ".join(_SENTENCES[f.reason](f) for f in findings if f.reason),
        source="code",
        passages=list({f.passage.id: f.passage for f in findings}.values()),
    )


def explain(checks: list[CaseCheck]) -> Explanation | None:
    """Why the case needs a person, or None: never a part of it."""
    findings = _not_passed(checks)
    if not findings or any(f.reason not in _SENTENCES for f in findings):
        return None
    explanation = by_code(checks)
    if broken := refusals(explanation.text, checks, explanation.passages):
        logger.warning("The guard refuses the text of code: %s", ", ".join(broken))
        return None
    return explanation
