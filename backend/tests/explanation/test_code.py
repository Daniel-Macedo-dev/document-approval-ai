"""The explanation written by code, over what the checks give."""

from decimal import Decimal
from typing import Any

import pytest

from app.checks.k6 import check_k6
from app.explanation import by_code, explain, refusals
from app.explanation import code as written
from app.schemas.cases import CaseCheck, CaseFinding
from app.statuses import CheckOutcome, Reason, Rule
from tests.checks.labelled import LIMIT_VALUES
from tests.checks.make import facts, order, other
from tests.explanation.test_guard import CHECKS, TOTAL

RULE = "Vale a POL-07, seção 3.2: uma pessoa precisa decidir."
STORY = (
    "A soma cobrada no pedido é de R$ 6.195,00, acima do máximo de R$ 6.018,00. "
    "A diferença para o total do pedido, de R$ 5.900,00, é de R$ 295,00 (5,00%). "
    f"{RULE}"
)


def k6(total: str = "6195.00", **parts: Any) -> CaseCheck:
    """K6 as the check gives it, with its passage written out."""
    output = check_k6(facts({"total": total}, **parts))
    findings = [
        CaseFinding(
            **finding.model_dump(exclude={"passage_id", "contract_term_id"}),
            passage=TOTAL,
            contract=None,
        )
        for finding in output.findings
    ]
    return CaseCheck(rule=Rule.K6, result=output.result, findings=findings)


# What k6 is given for each sentence that code can write
PARTS: dict[str, dict[str, Any]] = {
    "one invoice": {},
    "two invoices": {"total": "3100.00", "other_cases": [other(total="3000.00")]},
    "percent that rounds to zero": {
        "total": "5900.01",
        "limits": {**LIMIT_VALUES, "TOTAL_TOLERANCE_PERCENT": Decimal(0)},
    },
    "order of zero, with no percent": {"total": "10.00", "order": order(total="0")},
}


@pytest.mark.parametrize(
    ("parts", "text"),
    [
        pytest.param(PARTS["one invoice"], STORY, id="one invoice"),
        pytest.param(
            PARTS["two invoices"],
            "A soma cobrada no pedido é de R$ 6.100,00, acima do máximo de "
            "R$ 6.018,00. A diferença para o total do pedido, de R$ 5.900,00, "
            f"é de R$ 200,00 (3,39%). {RULE}",
            id="two invoices",
        ),
        pytest.param(
            PARTS["percent that rounds to zero"],
            "A soma cobrada no pedido é de R$ 5.900,01, acima do máximo de "
            "R$ 5.900,00. A diferença para o total do pedido, de R$ 5.900,00, "
            f"é de R$ 0,01. {RULE}",
            id="percent that rounds to zero",
        ),
        pytest.param(
            PARTS["order of zero, with no percent"],
            f"A soma cobrada no pedido é de R$ 10,00, acima do total do pedido. {RULE}",
            id="order of zero, with no percent",
        ),
    ],
)
def test_a_total_above_the_tolerance_is_told_and_proved(
    parts: dict[str, Any], text: str
) -> None:
    checks = [k6(**parts)]
    assert checks[0].result == CheckOutcome.fail

    told = by_code(checks)

    assert told.text == text
    assert told.source == "code"
    assert told.passages == [TOTAL]
    assert refusals(told.text, checks, told.passages) == []
    assert explain(checks) == told


def test_the_guard_proves_every_sentence_that_code_writes() -> None:
    reasons: set[Reason | None] = set()
    for name, parts in PARTS.items():
        checks = [k6(**parts)]

        told = by_code(checks)

        assert refusals(told.text, checks, told.passages) == [], (name, told.text)
        reasons |= {finding.reason for finding in checks[0].findings}

    assert reasons == set(written._SENTENCES)  # a new sentence needs a case here


def test_the_checks_that_pass_add_nothing_to_the_text() -> None:
    passing = CHECKS[0]  # K1

    told = explain([passing, k6()])

    assert told
    assert (told.text, told.passages) == (STORY, [TOTAL])


def test_no_text_when_every_check_passes() -> None:
    assert explain([CHECKS[0], k6("5900.00")]) is None


@pytest.mark.parametrize(
    "beside",
    [
        pytest.param(CHECKS[1], id="K5 price above the contract"),
        pytest.param(CHECKS[3], id="K8 due too early"),
    ],
)
def test_no_part_of_a_text_when_a_reason_has_no_sentence(beside: CaseCheck) -> None:
    assert explain([beside, k6()]) is None


@pytest.mark.parametrize("total", ["not a number", "5900,00"])
def test_a_total_that_cannot_be_checked_has_no_sentence(total: str) -> None:
    check = k6(total)
    assert check.result == CheckOutcome.cannot_check

    assert explain([check]) is None


def test_a_text_that_the_guard_refuses_is_not_given(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setitem(
        written._SENTENCES,
        Reason.total_above_tolerance,
        lambda _: "A nota pode ser aprovada.",
    )

    assert explain([k6()]) is None
    assert "approval_statement" in caplog.text
