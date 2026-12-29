"""K5, contract price (docs/RULES.md)."""

from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.checks import BUILT, CheckOutput, ContractTerm, Facts
from app.checks.contracts import Contract, contracts_in_force
from app.statuses import (
    CaseStatus,
    CheckOutcome,
    DocumentType,
    Finding,
    Reason,
    Rule,
    RunStatus,
)
from tests.checks import make
from tests.checks.labelled import LIMIT_VALUES, PASSAGES
from tests.checks.make import (
    MISSING,
    OTHER,
    UNCLEAR,
    VALE,
    change,
    other,
    term,
)

CT031 = term()


def k5(given_facts: Facts) -> CheckOutput:
    return BUILT[Rule.K5](given_facts)


def invoice(
    price: object = "118.00",
    *,
    terms: Sequence[ContractTerm] = (CT031,),
    issued: object = "2026-11-17",
    changes: dict[str, object] | None = None,
    **parts: Any,
) -> Facts:
    """The invoice of the story, with one line of P-204."""
    fields = {"issue_date": issued, "lines.1.unit_price": price, **(changes or {})}
    return make.facts(fields, contract_terms=list(terms), **parts)


def outcome(given_facts: Facts) -> tuple[CheckOutcome, list[Reason | None]]:
    output = k5(given_facts)
    if output.result == CheckOutcome.cannot_check:
        for finding in output.findings:
            assert set(finding.found) == {"missing"}
            assert finding.difference == {}
    return output.result, make.reasons(output)


PASS = (CheckOutcome.pass_, [None])
ABOVE = (CheckOutcome.fail, [Reason.price_above_contract])
INVALID = (CheckOutcome.fail, [Reason.contract_not_valid_on_date])


def cannot(*reasons: Reason) -> tuple[CheckOutcome, list[Reason]]:
    return CheckOutcome.cannot_check, list(reasons)


def test_worked_sum() -> None:
    output = k5(invoice("123.90"))

    assert output.result == CheckOutcome.fail
    assert output.findings == [
        Finding(
            reason=Reason.price_above_contract,
            expected={
                "unit_price": "118.00",
                "contract": "CT-031",
                "clause": "4.1",
                "page": 2,
            },
            found={"unit_price": "123.90"},
            difference={"amount": "5.90", "percent": "5.00"},
            fields=["lines.1.item", "lines.1.unit_price"],
            passage_id=PASSAGES["POL-03", "2.1"],
            contract_term_id=CT031.id,
        )
    ]


@pytest.mark.parametrize(
    ("price", "result", "amount"),
    [
        ("118.00", CheckOutcome.pass_, "0.00"),
        ("118.01", CheckOutcome.fail, "0.01"),
        ("117.99", CheckOutcome.pass_, "-0.01"),
        ("118.0001", CheckOutcome.fail, "0.0001"),
    ],
)
def test_turns(price: str, result: CheckOutcome, amount: str) -> None:
    output = k5(invoice(price))

    assert output.result == result
    assert output.findings[0].difference["amount"] == amount
    assert output.findings[0].contract_term_id == CT031.id


def test_a_tiny_amount_below_is_not_a_negative_percent() -> None:
    finding = k5(invoice("117.9999")).findings[0]

    assert finding.difference == {"amount": "-0.0001", "percent": "0.00"}


@pytest.mark.parametrize(
    ("issued", "expected"),
    [
        ("2025-12-31", INVALID),
        ("2026-01-01", PASS),
        ("2026-12-31", PASS),
        ("2027-01-01", INVALID),
    ],
)
def test_the_first_and_last_day_are_valid(issued: str, expected: object) -> None:
    assert outcome(invoice(issued=issued)) == expected


@given(day=st.dates(date(2025, 1, 1), date(2027, 12, 31)))
def test_exactly_the_days_of_the_validity_are_valid(day: date) -> None:
    inside = date(2026, 1, 1) <= day <= date(2026, 12, 31)

    assert outcome(invoice(issued=day.isoformat())) == (PASS if inside else INVALID)


def test_a_contract_not_valid_on_the_date_is_shown() -> None:
    finding = k5(invoice(issued="2027-01-01")).findings[0]

    assert finding.expected == {
        "contract": "CT-031",
        "valid_from": "2026-01-01",
        "valid_until": "2026-12-31",
    }
    assert finding.found == {"issue_date": "2027-01-01", "unit_price": "118.00"}
    assert finding.passage_id == PASSAGES["POL-03", "3.2"]
    assert finding.contract_term_id is None


@pytest.mark.parametrize(
    ("issued", "expected"), [("2026-11-16", ABOVE), ("2026-11-17", PASS)]
)
def test_an_amendment_counts_from_its_start_day(issued: str, expected: object) -> None:
    amendment = change(1, "2026-11-17", item="P-204", price="130.00")

    given_facts = invoice("130.00", terms=[CT031, amendment], issued=issued)

    assert outcome(given_facts) == expected


@pytest.mark.parametrize("reverse", [False, True])
def test_of_two_amendments_with_one_start_the_higher_wins(reverse: bool) -> None:
    first = change(1, "2026-06-01", item="P-204", price="130.00")
    second = change(2, "2026-06-01", item="P-204", price="120.00")
    terms = [CT031, first, second]
    if reverse:
        terms.reverse()

    output = k5(invoice("125.00", terms=terms))

    assert output.result == CheckOutcome.fail
    assert output.findings[0].contract_term_id == second.id


def test_an_amendment_may_change_only_the_end() -> None:
    original = term(end="2026-06-30")
    extension = change(1, "2026-06-01", end="2026-12-31")

    assert outcome(invoice(terms=[original])) == INVALID
    assert outcome(invoice(terms=[original, extension])) == PASS


def one_contract(terms: Sequence[ContractTerm], day: date) -> Contract:
    (contract,) = contracts_in_force(terms, VALE, day, "P-204")
    return contract


@pytest.mark.parametrize(
    ("day", "days"), [(date(2026, 5, 31), 30), (date(2026, 6, 1), 45)]
)
def test_an_amendment_may_change_only_the_payment_term(day: date, days: int) -> None:
    amendment = change(1, "2026-06-01", days=45)

    contract = one_contract([CT031, amendment], day)

    assert contract.payment_term_days == days
    assert contract.end == date(2026, 12, 31)
    assert contract.prices == [CT031]


def test_an_amendment_without_a_new_end_keeps_the_end_in_force() -> None:
    extension = change(1, "2026-03-01", end="2027-06-30")
    price = change(2, "2026-06-01", item="P-204", price="120.00")

    contract = one_contract([CT031, extension, price], date(2026, 6, 1))

    assert contract.end == date(2027, 6, 30)
    assert contract.payment_term_days == 30
    assert contract.prices == [price]


def test_an_item_that_only_a_later_amendment_prices_has_no_price() -> None:
    original = term(item="X-1")
    amendment = change(1, "2026-11-01", item="P-204", price="118.00")
    terms = [original, amendment]

    early = invoice(terms=terms, issued="2026-10-31")
    on_start = invoice(terms=terms, issued="2026-11-01")

    assert outcome(early) == cannot(Reason.no_contract_price)
    assert k5(early).findings[0].found == {"missing": "contract price"}
    assert k5(early).findings[0].passage_id == PASSAGES["POL-03", "2.3"]
    assert outcome(on_start) == PASS


@pytest.mark.parametrize("price", ["100.00", "115.00", "200.00"])
def test_two_contracts_with_different_prices(price: str) -> None:
    second = term("CT-040", price="110.00")

    given_facts = invoice(price, terms=[CT031, second])

    assert outcome(given_facts) == cannot(Reason.contracts_disagree)


def test_two_contracts_with_the_same_price() -> None:
    later = term("CT-040", price="118.0000", start="2026-02-01", clause="7.1")

    passing = k5(invoice("118.00", terms=[CT031, later]))
    failing = k5(invoice("118.01", terms=[CT031, later]))

    assert passing.result == CheckOutcome.pass_
    assert failing.result == CheckOutcome.fail
    for output in (passing, failing):
        (finding,) = output.findings
        assert finding.expected["contract"] == "CT-040"
        assert finding.expected["clause"] == "7.1"
        assert finding.contract_term_id == later.id


@pytest.mark.parametrize("price", ["100.00", "118.00", "200.00"])
@pytest.mark.parametrize(
    "terms",
    [
        [CT031, term(price="110.00", clause="4.2")],
        [
            CT031,
            change(1, "2026-06-01", item="P-204", price="120.00"),
            change(1, "2026-06-01", item="P-204", price="110.00"),
        ],
    ],
    ids=["one contract", "one amendment"],
)
def test_an_item_priced_twice_with_different_prices(
    terms: list[ContractTerm], price: str
) -> None:
    given_facts = invoice(price, terms=terms)

    assert outcome(given_facts) == cannot(Reason.contracts_disagree)


@pytest.mark.parametrize(
    "terms",
    [
        [CT031, term(clause="4.2")],
        [
            term(price="90.00"),
            change(1, "2026-06-01", item="P-204", price="118.00"),
            change(1, "2026-06-01", item="P-204", price="118.0000"),
        ],
    ],
    ids=["one contract", "one amendment"],
)
def test_an_item_priced_twice_at_the_same_price(terms: list[ContractTerm]) -> None:
    assert outcome(invoice("118.00", terms=terms)) == PASS
    assert outcome(invoice("118.01", terms=terms)) == ABOVE


def test_no_contract_is_shown_when_several_are_not_valid() -> None:
    first = term(end="2026-06-30")
    second = term("CT-040", price="110.00", end="2026-06-30")

    given_facts = invoice(terms=[first, second])

    assert outcome(given_facts) == INVALID
    assert k5(given_facts).findings[0].expected == {}


@pytest.mark.parametrize(
    ("first", "second", "shown"),
    [
        (term("CT-9"), term("CT-10"), "CT-10"),  # the higher number
        (term("CT-10"), term("CT-9", start="2026-02-01"), "CT-9"),  # later start
        (term("CT-1-0"), term("CT-9"), "CT-1-0"),  # its digits are one number
        (term("AB-9"), term("CT-9"), "CT-9"),  # same start, same digits
        (term("ct 09"), term("AB-9"), "ct 09"),  # the normalised text
    ],
)
def test_the_contract_shown_when_prices_agree(
    first: ContractTerm, second: ContractTerm, shown: str
) -> None:
    for terms in ([first, second], [second, first]):
        output = k5(invoice(terms=terms))

        assert output.result == CheckOutcome.pass_
        assert output.findings[0].expected["contract"] == shown


SEVERAL = [
    CT031,
    term("AB-31", clause="4.9"),
    term("CT-040", price="130.00", start="2026-02-01", end="2026-10-31"),
    change(1, "2026-06-01", item="P-204", price="118.00"),
    change(2, "2026-06-01", end="2027-01-31"),
]


@given(terms=st.permutations(SEVERAL), issued=st.sampled_from(["05-01", "11-17"]))
def test_the_order_of_the_terms_changes_nothing(
    terms: list[ContractTerm], issued: str
) -> None:
    day = f"2026-{issued}"

    assert k5(invoice(terms=terms, issued=day)) == k5(
        invoice(terms=SEVERAL, issued=day)
    )


@pytest.mark.parametrize("amendment", [0, 1], ids=["contract", "amendment"])
@pytest.mark.parametrize(
    ("first", "second"),
    [
        ((2, "4.1"), (3, "4.1")),
        ((2, "4.1"), (2, "4.2")),
        ((2, "4.2"), (3, "4.1")),  # the page counts before the clause
        ((2, "4.1"), (None, "4.1")),
        ((2, "4.1"), (2, None)),
    ],
)
def test_of_a_repeated_item_the_first_page_and_clause_are_shown(
    amendment: int, first: tuple[int | None, str], second: tuple[int | None, str | None]
) -> None:
    shown = term(amendment=amendment, page=first[0], clause=first[1])
    hidden = term(amendment=amendment, page=second[0], clause=second[1])
    base = [CT031] if amendment else []

    outputs = [
        k5(invoice(terms=[*base, *pair])) for pair in ([shown, hidden], [hidden, shown])
    ]

    assert outputs[0] == outputs[1]
    assert outputs[0].findings[0].contract_term_id == shown.id


def test_of_a_repeated_item_on_one_page_and_clause_one_term_is_shown() -> None:
    first, second = term(), term()

    assert k5(invoice(terms=[first, second])) == k5(invoice(terms=[second, first]))


def test_the_latest_start_counts_not_the_higher_number() -> None:
    terms = [
        term("CT-9", item="P-1", price="10.00", start="2026-03-01", end="2026-09-30"),
        change(2, "2026-05-01", number="CT-9", item="P-1", price="11.00"),
        change(1, "2026-08-01", number="CT-9", item="P-1", price="12.00"),
    ]

    given_facts = invoice(
        "12.00", terms=terms, issued="2026-09-01", changes={"lines.1.item": "P-1"}
    )

    assert outcome(given_facts) == PASS
    assert k5(given_facts).findings[0].expected["unit_price"] == "12.00"


def test_an_amendment_may_bring_the_end_forward() -> None:
    shorter = change(1, "2026-06-01", end="2026-08-31")

    assert outcome(invoice(terms=[CT031, shorter])) == INVALID


@pytest.mark.parametrize(("price", "expected"), [("118.50", PASS), ("118.51", ABOVE)])
def test_the_tolerance_of_the_limits_is_used(price: str, expected: object) -> None:
    limits = {**LIMIT_VALUES, "UNIT_PRICE_TOLERANCE": Decimal("0.50")}

    assert outcome(invoice(price, limits=limits)) == expected


def test_numbers_are_compared_normalised() -> None:
    original = term("CT-031", item="p 0204", end="2026-06-30")
    extension = change(1, "2026-06-01", number="ct031", end="2026-12-31")

    given_facts = invoice(
        terms=[original, extension], changes={"lines.1.item": "P0204"}
    )

    assert outcome(given_facts) == PASS


def test_an_unapproved_contract_is_never_used() -> None:
    # A contract that still waits gives no terms: only its case is there
    waiting = other(
        type=DocumentType.contract,
        status=CaseStatus.waiting_approval,
        number="CT-031",
    )
    # Nor do the terms of an amendment whose original is not approved
    amendment = change(1, "2026-01-01", item="P-204", price="500.00", end="2026-12-31")

    for terms in ([], [amendment]):
        given_facts = invoice(terms=terms, other_cases=[waiting])

        assert outcome(given_facts) == cannot(Reason.no_contract_price)


def test_the_contract_of_another_supplier_is_never_used() -> None:
    theirs = term(supplier=OTHER, price="500.00")

    assert outcome(invoice(terms=[theirs])) == cannot(Reason.no_contract_price)
    assert outcome(invoice("118.01", terms=[CT031, theirs])) == ABOVE


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("issue_date", MISSING, Reason.data_missing),
        ("issue_date", UNCLEAR, Reason.data_unclear),
        ("issue_date", "17/11/2026", Reason.data_unclear),
        ("issue_date", "20261117", Reason.data_unclear),
        ("issue_date", "2026-W47-2", Reason.data_unclear),
        ("issue_date", "2026-02-30", Reason.data_unclear),
        ("lines.1.item", MISSING, Reason.data_missing),
        ("lines.1.item", UNCLEAR, Reason.data_unclear),
        ("lines.1.item", "--", Reason.data_unclear),
        ("lines.1.unit_price", MISSING, Reason.data_missing),
        ("lines.1.unit_price", UNCLEAR, Reason.data_unclear),
        ("lines.1.unit_price", "118,00", Reason.data_unclear),
    ],
)
def test_a_field_without_data(field: str, value: object, reason: Reason) -> None:
    given_facts = invoice(changes={field: value})

    assert outcome(given_facts) == cannot(reason)
    finding = k5(given_facts).findings[0]
    assert finding.fields == [field]
    assert finding.found == {"missing": field}


@pytest.mark.parametrize(
    ("erp_answered", "reason"),
    [(True, Reason.no_supplier), (False, Reason.erp_unavailable)],
)
def test_no_supplier(erp_answered: bool, reason: Reason) -> None:
    given_facts = invoice(supplier=None, erp_answered=erp_answered)

    assert outcome(given_facts) == cannot(reason)


def test_without_the_erp_nothing_is_compared() -> None:
    given_facts = invoice("123.90", erp_answered=False)

    assert outcome(given_facts) == cannot(Reason.erp_unavailable)


def test_no_lines() -> None:
    nothing = {
        f"lines.1.{name}": MISSING
        for name in ("item", "quantity", "unit_price", "line_total")
    }
    given_facts = invoice(MISSING, changes=nothing)

    assert outcome(given_facts) == cannot(Reason.data_missing)


def test_no_contract() -> None:
    assert outcome(invoice(terms=[])) == cannot(Reason.no_contract_price)


def test_no_tolerance() -> None:
    limits = {k: v for k, v in LIMIT_VALUES.items() if k != "UNIT_PRICE_TOLERANCE"}

    given_facts = invoice("123.90", limits=limits)

    assert outcome(given_facts) == cannot(Reason.data_missing)


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (RunStatus.model_error, Reason.model_error),
        (RunStatus.reading_error, Reason.data_missing),
    ],
)
def test_a_reading_that_is_not_done(status: RunStatus, reason: Reason) -> None:
    assert outcome(invoice(status=status)) == cannot(reason)
    assert outcome(invoice("123.90", status=status)) == ABOVE


def second_line(item: str, price: str) -> dict[str, object]:
    return {"lines.2.item": item, "lines.2.unit_price": price}


def test_one_finding_when_every_line_passes() -> None:
    given_facts = invoice(changes=second_line("P-204", "100.00"))

    assert outcome(given_facts) == PASS


def test_fail_wins_and_each_line_that_is_not_a_pass_is_listed() -> None:
    changes = {**second_line("P-204", "120.00"), "lines.3.item": "X-9"}
    given_facts = invoice(changes={**changes, "lines.3.unit_price": "1.00"})

    assert outcome(given_facts) == (
        CheckOutcome.fail,
        [Reason.price_above_contract, Reason.no_contract_price],
    )


def test_a_fail_known_without_the_price_stays_a_fail() -> None:
    given_facts = invoice(MISSING, issued="2027-01-01")

    assert outcome(given_facts) == (
        CheckOutcome.fail,
        [Reason.data_missing, Reason.contract_not_valid_on_date],
    )


prices = st.decimals(min_value="0.0001", max_value="99999", places=4)


@given(contract=prices, charged=prices)
def test_any_price_above_the_contract_fails(
    contract: Decimal, charged: Decimal
) -> None:
    given_facts = invoice(str(charged), terms=[term(price=str(contract))])

    assert outcome(given_facts) == (ABOVE if charged > contract else PASS)


@given(first=prices, second=prices, charged=prices, later=st.integers(0, 300))
def test_two_contracts_never_let_the_shown_one_change_the_result(
    first: Decimal, second: Decimal, charged: Decimal, later: int
) -> None:
    start = (date(2026, 1, 1) + timedelta(days=later)).isoformat()
    terms = [term(price=str(first)), term("CT-040", price=str(second), start=start)]

    result, why = outcome(invoice(str(charged), terms=terms))

    if first != second:
        assert (result, why) == cannot(Reason.contracts_disagree)
    else:
        assert (result, why) == (ABOVE if charged > first else PASS)
