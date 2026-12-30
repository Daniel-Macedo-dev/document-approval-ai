"""K2. Order and K6. Total against the order (docs/RULES.md)."""

import uuid
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from app.checks import CheckOutput
from app.checks.k2 import check_k2
from app.checks.k6 import check_k6
from app.checks.order import passing_order
from app.statuses import CheckOutcome, DocumentType, Reason, RunStatus
from tests.checks import labelled
from tests.checks.make import (
    MISSING,
    UNCLEAR,
    VALE,
    facts,
    no_erp,
    order,
    other,
    reasons,
    sections,
)

FAIL, CANNOT, PASS = CheckOutcome.fail, CheckOutcome.cannot_check, CheckOutcome.pass_
ANOTHER = "22333444000100"
ABOVE = Reason.total_above_tolerance


def test_k2_worked_sum() -> None:
    output = check_k2(facts())

    assert output.result == PASS
    assert reasons(output) == [None]
    assert sections(output) == [("POL-02", "2.2")]
    finding = output.findings[0]
    assert finding.expected == {"order": "open", "supplier_cnpj": VALE}
    assert finding.found == {
        "order_number": "PO-4471",
        "supplier_cnpj": VALE,
        "status": "open",
    }
    assert finding.difference == {}
    assert finding.fields == ["order_number"]


@pytest.mark.parametrize(
    ("changes", "parts", "result", "why"),
    [
        ({"order_number.2": "po 4471"}, {}, PASS, [None]),
        ({}, {"order": order(status="closed")}, FAIL, [Reason.order_closed]),
        ({}, {"order": order(status="cancelled")}, FAIL, [Reason.order_cancelled]),
        ({}, {"order": order(supplier=ANOTHER)}, FAIL, [Reason.other_supplier]),
        (
            {"order_number": "PO-4472"},
            {"order": None},
            FAIL,
            [Reason.order_not_found],
        ),
        ({}, {"supplier": None}, CANNOT, [Reason.no_supplier]),
        (
            {},
            {"supplier": None, "order": order(status="closed")},
            FAIL,
            [Reason.order_closed],
        ),
        (
            {},
            {"supplier": None, "order": order(status="cancelled")},
            FAIL,
            [Reason.order_cancelled],
        ),
        ({}, {"supplier": None, "order": None}, FAIL, [Reason.order_not_found]),
        ({"order_number": MISSING}, {"order": None}, CANNOT, [Reason.data_missing]),
        ({"order_number": UNCLEAR}, {"order": None}, CANNOT, [Reason.data_unclear]),
        ({"order_number": "--"}, {"order": None}, CANNOT, [Reason.data_unclear]),
        (
            {"order_number": MISSING, "order_number.2": UNCLEAR},
            {"order": None},
            CANNOT,
            [Reason.data_unclear],
        ),
        # The order is looked up by order_number: nothing is known of the second
        (
            {"order_number": UNCLEAR, "order_number.2": "PO-4502"},
            {"order": None},
            CANNOT,
            [Reason.data_unclear],
        ),
        (
            {"order_number": MISSING, "order_number.2": "PO-4502"},
            {"order": None},
            CANNOT,
            [Reason.data_missing],
        ),
        ({"order_number.2": UNCLEAR}, {}, CANNOT, [Reason.data_unclear]),
        (
            {"order_number.2": UNCLEAR},
            {"order": order(status="closed")},
            FAIL,
            [Reason.data_unclear, Reason.order_closed],
        ),
        # An order that is not the one read says nothing about the one read
        ({"order_number": "PO-4472"}, {}, CANNOT, [Reason.data_missing]),
        (
            {"order_number": "PO-4472"},
            {"order": order(status="closed")},
            CANNOT,
            [Reason.data_missing],
        ),
        (
            {},
            {"erp_answered": False, "order": order(status="closed")},
            CANNOT,
            [Reason.erp_unavailable],
        ),
    ],
)
def test_k2_order(
    changes: dict[str, object],
    parts: dict[str, Any],
    result: CheckOutcome,
    why: list[Reason | None],
) -> None:
    given = facts(changes, **parts)
    output = check_k2(given)

    assert output.result == result
    assert reasons(output) == why
    assert set(sections(output)) == {("POL-02", "2.2")}
    assert (output.result == PASS) == (passing_order(given) is not None)
    if result == CANNOT:
        assert all(set(f.found) == {"missing"} for f in output.findings)
        assert all(f.difference == {} for f in output.findings)


@pytest.mark.parametrize(
    "parts",
    [
        {},
        {"order": None},
        {"erp_answered": False, "order": None, "supplier": None},
        {"status": RunStatus.model_error},
        {"status": RunStatus.reading_error},
    ],
)
def test_k2_two_numbers_fail_whatever_else_is_missing(parts: dict[str, Any]) -> None:
    output = check_k2(facts({"order_number.2": "PO-4502"}, **parts))

    assert output.result == FAIL
    assert reasons(output) == [Reason.more_than_one_order]
    assert sections(output) == [("POL-02", "2.1")]
    finding = output.findings[0]
    assert finding.found["order_number"] == "PO-4471"
    assert finding.found["order_number_2"] == "PO-4502"
    assert finding.fields == ["order_number", "order_number.2"]


def test_k2_without_the_erp_cannot_be_checked() -> None:
    output = check_k2(no_erp())

    assert reasons(output) == [Reason.erp_unavailable]
    assert output.findings[0].found == {"missing": "order"}


@pytest.mark.parametrize(
    ("number", "why"),
    [(MISSING, Reason.data_missing), (UNCLEAR, Reason.data_unclear)],
)
def test_k2_without_the_erp_says_so_also_without_a_number(
    number: object, why: Reason
) -> None:
    output = check_k2(no_erp({"order_number": number}))

    assert output.result == CANNOT
    assert reasons(output) == [why, Reason.erp_unavailable]
    assert output.findings[1].found == {"missing": "order"}


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (RunStatus.model_error, Reason.model_error),
        (RunStatus.reading_error, Reason.data_missing),
    ],
)
def test_a_reading_that_failed_never_passes(status: RunStatus, reason: Reason) -> None:
    for check in (check_k2, check_k6):
        output = check(facts(status=status))

        assert output.result == CANNOT
        assert reasons(output) == [reason]


def total(amount: object, **parts: Any) -> CheckOutput:
    return check_k6(facts({"total": amount}, **parts))


@pytest.mark.parametrize(
    ("amount", "result", "difference"),
    [
        ("5900.00", PASS, {"amount": "0.00", "percent": "0.00"}),
        ("6018.00", PASS, {"amount": "118.00", "percent": "2.00"}),
        ("6018.01", FAIL, {"amount": "118.01", "percent": "2.00"}),
        ("6195.00", FAIL, {"amount": "295.00", "percent": "5.00"}),
        ("3000.00", PASS, {"amount": "-2900.00", "percent": "-49.15"}),
    ],
)
def test_k6_allows_exactly_two_percent(
    amount: str, result: CheckOutcome, difference: dict[str, str]
) -> None:
    output = total(amount)

    assert output.result == result
    assert reasons(output) == [None if result == PASS else ABOVE]
    assert sections(output) == [("POL-07", "3.2")]
    finding = output.findings[0]
    assert finding.expected == {"order_total": "5900.00", "maximum": "6018.00"}
    assert finding.found == {"charged": amount}
    assert finding.difference == difference
    assert finding.fields == ["total"]


@given(
    st.integers(min_value=1, max_value=10**8),
    st.integers(min_value=-3, max_value=3),  # cents from the floor of the maximum
)
@example(590_000, -1)
@example(590_000, 0)  # exactly 2% above
@example(590_000, 1)
def test_k6_passes_up_to_exactly_two_percent(order_cents: int, offset: int) -> None:
    charged = order_cents * 102 // 100 + offset
    ordered = order(total=str(Decimal(order_cents).scaleb(-2)))
    output = total(str(Decimal(charged).scaleb(-2)), order=ordered)

    assert output.result == (PASS if charged * 100 <= order_cents * 102 else FAIL)


def test_k6_compares_with_the_maximum_that_is_not_rounded() -> None:
    small = order(total="100.25")  # the maximum is 102.255

    assert total("102.25", order=small).result == PASS
    output = total("102.26", order=small)
    assert output.result == FAIL
    assert output.findings[0].expected["maximum"] == "102.25"


@pytest.mark.parametrize(("amount", "result"), [("2.25", PASS), ("2.26", FAIL)])
def test_k6_a_sum_reaches_a_maximum_with_three_decimals(
    amount: str, result: CheckOutcome
) -> None:
    small = order(total="100.25")  # the maximum is 102.255

    output = total(amount, order=small, other_cases=[other(total="100.00")])

    assert output.result == result


@pytest.mark.parametrize(("amount", "result"), [("6195.00", PASS), ("6195.01", FAIL)])
def test_k6_takes_the_tolerance_from_the_limit(
    amount: str, result: CheckOutcome
) -> None:
    limits = {**labelled.LIMIT_VALUES, "TOTAL_TOLERANCE_PERCENT": Decimal(5)}

    output = total(amount, limits=limits)

    assert output.result == result
    assert output.findings[0].expected["maximum"] == "6195.00"


def test_k6_shows_a_tiny_shortfall_as_zero_percent() -> None:
    output = total("5899.99")

    assert output.findings[0].difference == {"amount": "-0.01", "percent": "0.00"}


def test_k6_rounds_the_percent_half_up() -> None:
    output = total("816.20", order=order(total="800.00"))

    assert output.findings[0].difference == {"amount": "16.20", "percent": "2.03"}


def test_k6_shows_no_percent_of_an_order_of_zero() -> None:
    output = total("10.00", order=order(total="0"))

    assert output.result == FAIL
    assert output.findings[0].difference == {"amount": "10.00"}


@pytest.mark.parametrize(("amount", "result"), [("2918.00", PASS), ("2918.01", FAIL)])
def test_k6_adds_two_earlier_invoices_of_the_order(
    amount: str, result: CheckOutcome
) -> None:
    earlier = [other(total="2000.00"), other(total="1100.00")]

    assert total(amount, other_cases=earlier).result == result


@pytest.mark.parametrize(
    ("status", "before", "after"),
    [
        ("approved", True, True),
        ("posting", True, True),
        ("posted", True, True),
        ("waiting_approval", True, False),
        ("waiting_review", True, False),
        ("received", False, False),
        ("reading", False, False),
        ("checking", False, False),
        ("rejected", False, False),
        ("sent_back", False, False),
    ],
)
def test_k6_which_other_invoices_are_added(
    status: str, before: bool, after: bool
) -> None:
    for minutes, counts in ((-1, before), (1, after)):
        case = other(status=status, minutes=minutes, total="3000.00")
        output = total("3100.00", other_cases=[case])

        assert output.findings[0].found == {
            "charged": "6100.00" if counts else "3100.00"
        }
        assert output.result == (FAIL if counts else PASS)


@pytest.mark.parametrize(
    ("changes", "charged"),
    [
        ({"order_numbers": ["PO-9", "po 4471"]}, "6100.00"),
        ({"order_numbers": ["PO-9"]}, "3100.00"),
        ({"supplier_cnpj": ANOTHER}, "3100.00"),
        ({"supplier_cnpj": None}, "3100.00"),
        ({"type": DocumentType.delivery_sheet}, "3100.00"),
        ({"id": uuid.UUID(int=2**100)}, "3100.00"),  # the case itself
        ({"total": "-3000.00"}, "3100.00"),
        ({"total": "0"}, "3100.00"),
    ],
)
def test_k6_adds_only_the_invoices_of_the_order_and_its_supplier(
    changes: dict[str, Any], charged: str
) -> None:
    case = other(**{"total": "3000.00", **changes})
    output = total("3100.00", other_cases=[case])

    assert output.findings[0].found == {"charged": charged}


@pytest.mark.parametrize(
    ("changes", "parts", "why"),
    [
        ({}, {"order": order(status="closed")}, Reason.order_not_valid),
        ({"order_number": MISSING}, {"order": None}, Reason.order_not_valid),
        ({"order_number.2": "PO-4502"}, {}, Reason.order_not_valid),
        ({"total": MISSING}, {}, Reason.data_missing),
        ({"total": UNCLEAR}, {}, Reason.data_unclear),
        ({"total": "5900,00"}, {}, Reason.data_unclear),
        ({}, {"other_cases": [other(total=None)]}, Reason.data_missing),
        ({}, {"limits": {}}, Reason.data_missing),
        (
            {},
            {"erp_answered": False, "order": None, "supplier": None},
            Reason.erp_unavailable,
        ),
    ],
)
def test_k6_cannot_check(
    changes: dict[str, object], parts: dict[str, Any], why: Reason
) -> None:
    output = check_k6(facts(changes, **parts))

    assert output.result == CANNOT
    assert reasons(output) == [why]
    assert sections(output) == [("POL-07", "3.2")]
    assert set(output.findings[0].found) == {"missing"}
    assert output.findings[0].difference == {}


@pytest.mark.parametrize(
    ("amount", "cases", "charged"),
    [
        ("5900.00", [other(total=None), other(total="200.00")], "6100.00"),
        (MISSING, [other(total="6018.01")], "6018.01"),
        (UNCLEAR, [other(total="6018.01")], "6018.01"),
    ],
)
def test_k6_an_excess_that_is_known_fails(
    amount: object, cases: list[Any], charged: str
) -> None:
    output = total(amount, other_cases=cases)

    assert output.result == FAIL
    assert reasons(output) == [ABOVE]
    assert output.findings[0].found == {"charged": charged}


def invoice_of_the_story(number: str) -> str:
    (entry,) = [
        entry
        for entry in labelled.entries()
        if labelled.truth(entry).type == DocumentType.invoice
        and labelled.values(entry).get("number") == number
    ]
    return entry


def test_the_story() -> None:
    first = labelled.facts(invoice_of_the_story("000812"))
    second = labelled.facts(invoice_of_the_story("000819"))

    assert check_k2(first).result == PASS
    output = check_k6(first)
    assert output.result == FAIL
    assert output.findings[0].difference == {"amount": "295.00", "percent": "5.00"}
    assert check_k2(second).result == PASS
    assert check_k6(second).result == PASS
