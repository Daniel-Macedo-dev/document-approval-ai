"""K3. Arithmetic (docs/RULES.md)."""

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.checks import CheckOutput
from app.checks.k3 import check_k3
from app.statuses import CheckOutcome, Reason, RunStatus
from tests.checks.make import (
    MISSING,
    UNCLEAR,
    facts,
    no_erp,
    reasons,
    sections,
)

FAIL, CANNOT, PASS = CheckOutcome.fail, CheckOutcome.cannot_check, CheckOutcome.pass_
WORKED: dict[str, object] = {
    "lines.1.quantity": "50",
    "lines.1.unit_price": "123.90",
    "lines.1.line_total": "6195.00",
    "total": "6195.00",
}


def check(changes: dict[str, object] | None = None) -> CheckOutput:
    return check_k3(facts({**WORKED, **(changes or {})}))


def one_line(quantity: str, price: str, line_total: str) -> dict[str, object]:
    return {
        "lines.1.quantity": quantity,
        "lines.1.unit_price": price,
        "lines.1.line_total": line_total,
        "total": line_total,
    }


def test_worked_sum() -> None:
    output = check()

    assert output.result == PASS
    assert reasons(output) == [None]
    assert output.findings[0].expected == {"total": "6195.00"}
    assert output.findings[0].found == {"total": "6195.00"}
    assert output.findings[0].difference == {"amount": "0.00"}


def test_turns_one_cent_on_the_total_fails() -> None:
    output = check({"total": "6195.01"})

    assert output.result == FAIL
    assert reasons(output) == [Reason.total_differs]
    assert output.findings[0].difference == {"amount": "0.01"}
    assert sections(output) == [("POL-07", "2.2")]


@pytest.mark.parametrize(
    ("printed", "result"), [("100.00", PASS), ("100.01", PASS), ("99.99", FAIL)]
)
def test_rounding_example(printed: str, result: CheckOutcome) -> None:
    output = check(one_line("3", "33.335", printed))

    assert output.result == result
    if result == FAIL:
        assert reasons(output) == [Reason.line_total_differs]
        assert output.findings[0].expected == {"line": 1, "line_total": "100.01"}
        assert output.findings[0].difference == {"amount": "0.02"}
        assert sections(output) == [("POL-07", "2.1")]


def test_freight_charges_and_taxes_are_added_and_the_discount_taken() -> None:
    extras: dict[str, object] = {
        "freight": "10.00",
        "other_charges": "2.00",
        "taxes": "3.00",
        "discount": "5.00",
    }

    assert check({**extras, "total": "6205.00"}).result == PASS
    assert reasons(check(extras)) == [Reason.total_differs]


@pytest.mark.parametrize(
    "name",
    [
        "lines.1.unit_price",
        "lines.1.line_total",
        "freight",
        "other_charges",
        "taxes",
        "discount",
    ],
)
def test_a_negative_amount_fails(name: str) -> None:
    output = check({name: "-1.00"})

    assert output.result == FAIL
    assert Reason.negative_value in reasons(output)
    assert ("POL-07", "2.3") in sections(output)


@pytest.mark.parametrize("total", ["0.00", "-6195.00"])
def test_a_total_of_zero_or_less_fails(total: str) -> None:
    output = check({"total": total})

    assert output.result == FAIL
    assert Reason.total_not_above_zero in reasons(output)


def test_a_negative_quantity_is_left_to_k4() -> None:
    lines: dict[str, object] = {
        "lines.2.quantity": "-1",
        "lines.2.unit_price": "0.00",
        "lines.2.line_total": "0.00",
    }

    assert check(lines).result == PASS


def test_one_finding_for_each_line_that_is_not_a_pass() -> None:
    changes: dict[str, object] = {
        "lines.1.line_total": "6000.00",
        "lines.2.quantity": "1",
        "lines.2.unit_price": UNCLEAR,
        "lines.2.line_total": "195.00",
    }
    output = check(changes)

    assert output.result == FAIL
    assert reasons(output) == [Reason.line_total_differs, Reason.data_unclear]


@pytest.mark.parametrize(
    "name",
    ["lines.1.quantity", "lines.1.unit_price", "lines.1.line_total", "total"],
)
@pytest.mark.parametrize(
    ("value", "reason"),
    [
        (MISSING, Reason.data_missing),
        (UNCLEAR, Reason.data_unclear),
        ("many", Reason.data_unclear),
        ("NaN", Reason.data_unclear),
        ("1e3", Reason.data_unclear),
    ],
)
def test_a_needed_value_not_known_cannot_be_checked(
    name: str, value: object, reason: Reason
) -> None:
    output = check({name: value})

    assert output.result == CANNOT
    assert reasons(output) == [reason]
    assert output.findings[0].found == {"missing": name}


@pytest.mark.parametrize("name", ["freight", "other_charges", "taxes", "discount"])
def test_an_unclear_adjustment_cannot_be_checked(name: str) -> None:
    output = check({name: UNCLEAR})

    assert output.result == CANNOT
    assert reasons(output) == [Reason.data_unclear]


def test_no_lines_cannot_be_checked() -> None:
    nothing: dict[str, object] = dict.fromkeys(
        (f"lines.1.{key}" for key in ("item", "quantity", "unit_price", "line_total")),
        MISSING,
    )
    output = check(nothing)

    assert output.result == CANNOT
    assert reasons(output) == [Reason.data_missing]


def test_no_limit_cannot_be_checked() -> None:
    output = check_k3(facts(WORKED, limits={}))

    assert output.result == CANNOT
    assert reasons(output) == [Reason.data_missing]
    assert output.findings[0].found == {"missing": "LINE_ROUNDING_TOLERANCE"}


def test_the_limit_comes_from_the_facts() -> None:
    wider = {"LINE_ROUNDING_TOLERANCE": Decimal("0.05")}
    changes = one_line("3", "33.335", "99.99")

    assert check_k3(facts(changes, limits=wider)).result == PASS


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (RunStatus.model_error, Reason.model_error),
        (RunStatus.reading_error, Reason.data_missing),
    ],
)
def test_a_reading_that_failed_never_passes(status: RunStatus, reason: Reason) -> None:
    output = check_k3(facts(WORKED, status))

    assert output.result == CANNOT
    assert reasons(output) == [reason]
    # The lines may not all be there, so only what stands alone still fails
    assert check_k3(facts({**WORKED, "total": "1.00"}, status)).result == CANNOT
    assert check_k3(facts({**WORKED, "total": "0.00"}, status)).result == FAIL


def test_the_erp_is_not_needed() -> None:
    assert check_k3(no_erp(WORKED)).result == PASS


# Quantities in thousandths, prices in ten thousandths, money in cents: the
# expected values are calculated with integers only
THOUSANDTHS = st.integers(min_value=-(10**7), max_value=10**7)
TEN_THOUSANDTHS = st.integers(min_value=0, max_value=10**8)
CENTS = st.integers(min_value=0, max_value=10**8)


def money(cents: int) -> str:
    return str(Decimal(cents).scaleb(-2))


def rounded_half_up(quantity: int, price: int) -> int:
    """quantity x price in cents, a half going away from zero."""
    cents = (abs(quantity * price) + 50_000) // 100_000
    return cents if quantity >= 0 else -cents


@given(THOUSANDTHS, TEN_THOUSANDTHS, st.integers(min_value=-3, max_value=3))
def test_a_line_may_differ_by_one_cent_from_the_rounded_product(
    quantity: int, price: int, offset: int
) -> None:
    cents = rounded_half_up(quantity, price) + offset
    changes = one_line(
        str(Decimal(quantity).scaleb(-3)),
        str(Decimal(price).scaleb(-4)),
        money(cents),
    )
    found = reasons(check(changes))

    assert (Reason.line_total_differs in found) == (abs(offset) > 1)
    assert (Reason.negative_value in found) == (cents < 0)


@given(
    st.lists(CENTS, min_size=1, max_size=5),
    st.tuples(CENTS, CENTS, CENTS, CENTS),
    st.sampled_from([-1, 0, 1]),
)
def test_the_total_is_exactly_the_sum(
    lines: list[int], extras: tuple[int, int, int, int], offset: int
) -> None:
    freight, charges, taxes, discount = extras
    total = sum(lines) + freight + charges + taxes - discount + offset
    changes: dict[str, object] = {
        "freight": money(freight),
        "other_charges": money(charges),
        "taxes": money(taxes),
        "discount": money(discount),
        "total": money(total),
    }
    for n, cents in enumerate(lines, start=1):
        changes[f"lines.{n}.quantity"] = "1"
        changes[f"lines.{n}.unit_price"] = money(cents)
        changes[f"lines.{n}.line_total"] = money(cents)
    found = reasons(check(changes))

    assert (Reason.total_differs in found) == (offset != 0)
    assert (Reason.total_not_above_zero in found) == (total <= 0)


@given(
    st.sampled_from(["lines.1.unit_price", "freight", "taxes", "discount"]),
    st.integers(min_value=1, max_value=10**8),
)
def test_any_negative_amount_fails(name: str, cents: int) -> None:
    assert Reason.negative_value in reasons(check({name: money(-cents)}))
