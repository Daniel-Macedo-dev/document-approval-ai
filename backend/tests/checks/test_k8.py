"""K8, due date and complete reading (docs/RULES.md)."""

from collections.abc import Callable, Sequence
from datetime import date, timedelta
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.checks import BUILT, CheckOutput, ContractTerm, Facts
from app.statuses import CheckOutcome, DocumentType, Finding, Reason, Rule, RunStatus
from tests.checks import make
from tests.checks.labelled import LIMIT_VALUES, PASSAGES
from tests.checks.make import (
    MISSING,
    OTHER,
    READ_AMENDMENT_NUMBERS,
    UNCLEAR,
    UNREAD_AMENDMENT_NUMBERS,
    change,
    term,
)

CT031 = term()


def k8(given_facts: Facts) -> CheckOutput:
    return BUILT[Rule.K8](given_facts)


def outcome(given_facts: Facts) -> tuple[CheckOutcome, list[Reason | None]]:
    output = k8(given_facts)
    if output.result == CheckOutcome.cannot_check:
        for finding in output.findings:
            assert "missing" in finding.found
            assert finding.difference == {}
    assert "None" not in output.model_dump_json()
    return output.result, make.reasons(output)


PASS = (CheckOutcome.pass_, [None])
EARLY = (CheckOutcome.fail, [Reason.due_too_early])


def cannot(*reasons: Reason) -> tuple[CheckOutcome, list[Reason]]:
    return CheckOutcome.cannot_check, list(reasons)


def fails(*reasons: Reason) -> tuple[CheckOutcome, list[Reason]]:
    return CheckOutcome.fail, list(reasons)


def document(
    type: DocumentType,
    fields: dict[str, object],
    *,
    terms: Sequence[ContractTerm] = (CT031,),
    status: RunStatus = RunStatus.done,
    pages: tuple[int, int] = (1, 1),
    **parts: Any,
) -> Facts:
    """A document with exactly these fields."""
    reading = make.reading_of(fields, status, pages)
    return make.facts(
        type=type, reading=reading, contract_terms=list(terms), order=None, **parts
    )


def lines(*items: str) -> dict[str, object]:
    return {f"lines.{n}.item": item for n, item in enumerate(items, 1)}


def invoice_fields(
    *items: str, issued: object = "2026-11-17", due: object = "2026-12-17"
) -> dict[str, object]:
    return {"issue_date": issued, "due_date": due, **lines(*items)}


def invoice(
    due: object = "2026-12-17",
    *,
    issued: object = "2026-11-17",
    changes: dict[str, object] | None = None,
    **parts: Any,
) -> Facts:
    """The invoice of the story, with one line of P-204."""
    fields = {**invoice_fields("P-204", issued=issued, due=due), **(changes or {})}
    return document(DocumentType.invoice, fields, **parts)


def without_limit(code: str) -> dict[str, Any]:
    return {name: value for name, value in LIMIT_VALUES.items() if name != code}


def test_worked_sum() -> None:
    output = k8(invoice())

    assert output.result == CheckOutcome.pass_
    assert output.findings == [
        Finding(
            reason=None,
            expected={"due_date": "2026-12-17", "pages": 1},
            found={"due_date": "2026-12-17", "pages_read": 1},
            fields=["issue_date", "due_date"],
            passage_id=PASSAGES["POL-05", "2.2"],
        )
    ]


def test_turn_one_day_early() -> None:
    output = k8(invoice("2026-12-16"))

    assert output.result == CheckOutcome.fail
    assert output.findings == [
        Finding(
            reason=Reason.due_too_early,
            expected={"due_date": "2026-12-17", "pages": 1},
            found={"due_date": "2026-12-16", "pages_read": 1},
            difference={"days": 1},
            fields=["issue_date", "due_date"],
            passage_id=PASSAGES["POL-05", "2.2"],
        )
    ]


def test_a_later_due_date_passes() -> None:
    assert outcome(invoice("2027-03-01")) == PASS


@pytest.mark.parametrize(
    ("due", "expected"), [("2027-01-15", EARLY), ("2027-01-16", PASS)]
)
def test_an_amendment_may_change_only_the_term(due: str, expected: object) -> None:
    amendment = change(1, "2026-06-01", days=60)

    assert outcome(invoice(due, terms=[CT031, amendment])) == expected


@pytest.mark.parametrize("due", ["2026-11-18", "2027-06-01"])
def test_two_contracts_with_different_terms(due: str) -> None:
    second = term("CT-040", days=45)

    given_facts = invoice(due, terms=[CT031, second])

    assert outcome(given_facts) == cannot(Reason.contracts_disagree)


def test_two_items_with_different_terms() -> None:
    second = term("CT-040", item="X-1", days=45)
    fields = invoice_fields("P-204", "X-1")

    given_facts = document(DocumentType.invoice, fields, terms=[CT031, second])

    assert outcome(given_facts) == cannot(Reason.contracts_disagree)


def test_contracts_with_different_prices_and_one_term_give_a_date() -> None:
    second = term("CT-040", price="90.00")

    assert outcome(invoice("2026-12-16", terms=[CT031, second])) == EARLY


@pytest.mark.parametrize(
    ("due", "expected"), [("2026-12-17", PASS), ("2026-12-16", EARLY)]
)
def test_an_amendment_after_the_issue_date_keeps_the_term(
    due: str, expected: object
) -> None:
    later = change(1, "2026-11-18", days=60)

    assert outcome(invoice(due, terms=[CT031, later])) == expected


@pytest.mark.parametrize(
    ("due", "expected"), [("2026-11-27", PASS), ("2026-11-26", EARLY)]
)
def test_an_amendment_may_shorten_the_term(due: str, expected: object) -> None:
    shorter = change(1, "2026-06-01", days=10)

    assert outcome(invoice(due, terms=[CT031, shorter])) == expected


@pytest.mark.parametrize(
    "terms",
    [
        [],
        [term(end="2026-06-30")],
        [term(end=None)],
        [term(supplier=OTHER)],
        [change(1, "2026-01-01", item="P-204", price="1.00", days=1)],
    ],
    ids=["none", "expired", "no end", "other supplier", "unapproved"],
)
def test_no_accepted_contract(terms: list[ContractTerm]) -> None:
    given_facts = invoice("2026-11-18", terms=terms)

    assert outcome(given_facts) == cannot(Reason.no_contract_price)


def test_a_contract_without_an_end_is_not_accepted_beside_a_valid_one() -> None:
    endless = term("CT-040", end=None, days=90)

    assert outcome(invoice(terms=[CT031, endless])) == PASS


@pytest.mark.parametrize(
    ("due", "expected"), [("2026-12-17", PASS), ("2026-12-16", EARLY)]
)
def test_a_contract_price_of_zero_does_not_stop_the_date(
    due: str, expected: object
) -> None:
    assert outcome(invoice(due, terms=[term(price="0.00")])) == expected


@pytest.mark.parametrize(
    "terms",
    [[term(days=None)], [CT031, term("CT-040", days=None)]],
    ids=["only", "beside a known one"],
)
def test_a_contract_without_a_term(terms: list[ContractTerm]) -> None:
    assert outcome(invoice(terms=terms)) == cannot(Reason.data_missing)


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("issue_date", MISSING, Reason.data_missing),
        ("issue_date", UNCLEAR, Reason.data_unclear),
        ("issue_date", "17/11/2026", Reason.data_unclear),
        ("issue_date", "20261117", Reason.data_unclear),
        ("due_date", MISSING, Reason.data_missing),
        ("due_date", UNCLEAR, Reason.data_unclear),
        ("due_date", "2026-W51-4", Reason.data_unclear),
        ("due_date", "2026-02-30", Reason.data_unclear),
        ("lines.1.item", MISSING, Reason.data_missing),
        ("lines.1.item", UNCLEAR, Reason.data_unclear),
        ("lines.1.item", "--", Reason.data_unclear),
    ],
)
def test_an_invoice_field_without_data(
    field: str, value: object, reason: Reason
) -> None:
    # A second field keeps the line when its item is missing
    given_facts = invoice(changes={"lines.1.unit_price": "118.00", field: value})

    assert outcome(given_facts) == cannot(reason)
    assert k8(given_facts).findings[0].fields == [field]


def test_a_date_after_the_last_possible_one_is_unclear() -> None:
    endless = term(end="9999-12-31")

    given_facts = invoice("9999-12-31", issued="9999-12-31", terms=[endless])

    assert outcome(given_facts) == cannot(Reason.data_unclear)


@pytest.mark.parametrize(
    ("second", "reason"),
    [
        ("2027-01-15", Reason.more_than_one_due_date),
        (UNCLEAR, Reason.data_unclear),
        ("15/01/2027", Reason.data_unclear),
    ],
)
def test_a_second_due_date(second: object, reason: Reason) -> None:
    given_facts = invoice("2026-11-18", changes={"due_date.2": second})

    assert outcome(given_facts) == cannot(reason)


@pytest.mark.parametrize(
    ("erp_answered", "reason"),
    [(True, Reason.no_supplier), (False, Reason.erp_unavailable)],
)
def test_an_invoice_without_a_supplier(erp_answered: bool, reason: Reason) -> None:
    given_facts = invoice(supplier=None, erp_answered=erp_answered)

    assert outcome(given_facts) == cannot(reason)


def test_without_the_erp_no_date_is_compared() -> None:
    given_facts = invoice("2026-12-16", erp_answered=False)

    assert outcome(given_facts) == cannot(Reason.erp_unavailable)


def test_an_invoice_without_lines() -> None:
    given_facts = document(DocumentType.invoice, invoice_fields())

    assert outcome(given_facts) == cannot(Reason.data_missing)


@pytest.mark.parametrize("code", ["MAX_ITEMS_PER_DOCUMENT", "DUE_DATE_EARLY_TOLERANCE"])
def test_an_invoice_without_a_limit(code: str) -> None:
    given_facts = invoice(limits=without_limit(code))

    assert outcome(given_facts) == cannot(Reason.data_missing)
    assert k8(given_facts).findings[0].found == {"missing": code}


def test_the_tolerance_of_the_limits_is_used() -> None:
    limits = {**LIMIT_VALUES, "DUE_DATE_EARLY_TOLERANCE": 1}

    assert outcome(invoice("2026-12-16", limits=limits)) == PASS
    assert outcome(invoice("2026-12-15", limits=limits)) == EARLY


def test_a_page_not_read() -> None:
    given_facts = invoice(pages=(2, 1))

    assert outcome(given_facts) == cannot(Reason.pages_not_read)
    finding = k8(given_facts).findings[0]
    assert finding.expected == {"pages": 2}
    assert finding.found == {"missing": "pages", "pages_read": 1}
    assert finding.passage_id == PASSAGES["POL-05", "3.1"]


@pytest.mark.parametrize(
    "type",
    [DocumentType.invoice, DocumentType.delivery_sheet],
    ids=str,
)
def test_no_page_at_all(type: DocumentType) -> None:
    given_facts = document(type, invoice_fields("P-204"), pages=(0, 0))

    assert outcome(given_facts) == cannot(Reason.data_missing)


def test_an_early_date_stays_a_fail_with_a_page_not_read() -> None:
    given_facts = invoice("2026-12-16", pages=(2, 1))

    assert outcome(given_facts) == fails(Reason.pages_not_read, Reason.due_too_early)


@pytest.mark.parametrize(
    ("count", "expected"), [(40, PASS), (41, cannot(Reason.too_many_items))]
)
@pytest.mark.parametrize(
    "type", [DocumentType.invoice, DocumentType.delivery_sheet], ids=str
)
def test_up_to_40_lines_are_read(
    type: DocumentType, count: int, expected: object
) -> None:
    fields = invoice_fields(*["P-204"] * count)

    assert outcome(document(type, fields)) == expected


@pytest.mark.parametrize(("limit", "count"), [(2, 3), (41, 42)])
def test_the_limit_of_items_comes_from_the_limits(limit: int, count: int) -> None:
    limits = {**LIMIT_VALUES, "MAX_ITEMS_PER_DOCUMENT": limit}

    def sheet(items: int) -> Facts:
        fields = invoice_fields(*["P-204"] * items)
        return document(DocumentType.delivery_sheet, fields, limits=limits)

    assert outcome(sheet(limit)) == PASS
    assert outcome(sheet(count)) == cannot(Reason.too_many_items)
    assert k8(sheet(count)).findings[0].expected == {"max_items": limit}


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (RunStatus.model_error, Reason.model_error),
        (RunStatus.reading_error, Reason.data_missing),
    ],
)
def test_a_reading_that_is_not_done(status: RunStatus, reason: Reason) -> None:
    assert outcome(invoice(status=status)) == cannot(reason)
    assert outcome(invoice("2026-12-16", status=status)) == EARLY


@pytest.mark.parametrize(
    ("pages", "expected"),
    [((2, 2), PASS), ((2, 1), cannot(Reason.pages_not_read))],
)
def test_a_delivery_sheet_needs_only_the_reading(
    pages: tuple[int, int], expected: object
) -> None:
    given_facts = document(
        DocumentType.delivery_sheet, {}, supplier=None, erp_answered=False, pages=pages
    )

    assert outcome(given_facts) == expected


CONTRACT: dict[str, object] = {
    "number": "CT-031",
    "valid_from": "2026-01-01",
    "valid_until": "2026-12-31",
    "payment_term_days": "30",
    "lines.1.item": "P-204",
    "lines.1.unit_price": "118.00",
}


def contract(changes: dict[str, object] | None = None, **parts: Any) -> Facts:
    fields = {**CONTRACT, **(changes or {})}
    return document(DocumentType.contract, fields, terms=(), supplier=None, **parts)


def test_a_complete_contract() -> None:
    assert outcome(contract()) == PASS
    assert k8(contract()).findings[0].passage_id == PASSAGES["POL-05", "3.1"]


@pytest.mark.parametrize("field", list(CONTRACT))
@pytest.mark.parametrize(
    ("value", "reason"),
    [(MISSING, Reason.data_missing), (UNCLEAR, Reason.data_unclear)],
    ids=["missing", "unclear"],
)
def test_a_contract_field_without_data(
    field: str, value: object, reason: Reason
) -> None:
    given_facts = contract({field: value})

    assert outcome(given_facts) == cannot(reason)
    assert k8(given_facts).findings[0].fields == [field]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("number", "--"),
        ("valid_from", "01/01/2026"),
        ("valid_until", "20261231"),
        ("payment_term_days", "30 dias"),
        ("payment_term_days", "30.5"),
        ("payment_term_days", "9" * 5000),
        ("lines.1.item", "--"),
        ("lines.1.unit_price", "118,00"),
    ],
)
def test_a_contract_value_that_does_not_parse(field: str, value: str) -> None:
    assert outcome(contract({field: value})) == cannot(Reason.data_unclear)


def test_a_contract_without_lines() -> None:
    given_facts = contract({"lines.1.item": MISSING, "lines.1.unit_price": MISSING})

    assert outcome(given_facts) == cannot(Reason.data_missing)


def test_a_contract_without_the_limit_of_items() -> None:
    given_facts = contract(limits=without_limit("MAX_ITEMS_PER_DOCUMENT"))

    assert outcome(given_facts) == cannot(Reason.data_missing)


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("lines.1.unit_price", "0", Reason.price_not_above_zero),
        ("lines.1.unit_price", "0.00", Reason.price_not_above_zero),
        ("lines.1.unit_price", "-1.00", Reason.price_not_above_zero),
        ("payment_term_days", "-1", Reason.negative_term),
        ("valid_until", "2025-12-31", Reason.end_before_start),
    ],
)
def test_an_impossible_contract_value(field: str, value: str, reason: Reason) -> None:
    given_facts = contract({field: value})

    assert outcome(given_facts) == fails(reason)
    assert k8(given_facts).findings[0].passage_id == PASSAGES["POL-03", "3.3"]


@pytest.mark.parametrize(
    ("field", "value"),
    [("payment_term_days", "0"), ("valid_until", "2026-01-01")],
)
def test_the_limits_of_a_possible_contract(field: str, value: str) -> None:
    assert outcome(contract({field: value})) == PASS


def test_the_price_of_a_second_line_is_checked() -> None:
    given_facts = contract({"lines.2.item": "X-1", "lines.2.unit_price": "0.00"})

    assert outcome(given_facts) == fails(Reason.price_not_above_zero)
    assert k8(given_facts).findings[0].fields == ["lines.2.unit_price"]


def test_a_bad_value_wins_over_a_missing_field() -> None:
    given_facts = contract({"number": MISSING, "payment_term_days": "-1"})

    assert outcome(given_facts) == fails(Reason.data_missing, Reason.negative_term)


AMENDMENT: dict[str, object] = {
    "number": "CT-031",
    "amendment_number": "1",
    "valid_from": "2026-06-01",
}
NEW_PRICE: dict[str, object] = {
    "lines.1.item": "P-204",
    "lines.1.unit_price": "120.00",
}


def amendment(changes: dict[str, object], **parts: Any) -> Facts:
    return document(DocumentType.amendment, {**AMENDMENT, **changes}, **parts)


@pytest.mark.parametrize(
    "changes",
    [NEW_PRICE, {"valid_until": "2027-12-31"}, {"payment_term_days": "45"}],
    ids=["price", "end", "term"],
)
def test_a_complete_amendment(changes: dict[str, object]) -> None:
    given_facts = amendment(changes)

    assert outcome(given_facts) == PASS
    finding = k8(given_facts).findings[0]
    assert finding.expected == {"pages": 1, "contract": "CT-031"}


@pytest.mark.parametrize("field", list(AMENDMENT))
def test_an_amendment_field_missing(field: str) -> None:
    given_facts = amendment({**NEW_PRICE, field: MISSING})

    assert outcome(given_facts) == cannot(Reason.data_missing)


@pytest.mark.parametrize("value", ["first", "1.0", "-1"])
def test_an_amendment_number_that_does_not_parse(value: str) -> None:
    given_facts = amendment({**NEW_PRICE, "amendment_number": value})

    assert outcome(given_facts) == cannot(Reason.data_unclear)


@pytest.mark.parametrize(("value", "number"), READ_AMENDMENT_NUMBERS)
def test_an_amendment_number_from_1_to_999999(value: str, number: int) -> None:  # noqa: ARG001
    given_facts = amendment({**NEW_PRICE, "amendment_number": value})

    assert outcome(given_facts) == PASS


@pytest.mark.parametrize(("value", "loose"), UNREAD_AMENDMENT_NUMBERS)
def test_another_amendment_number_is_unclear(value: str, loose: int) -> None:  # noqa: ARG001
    given_facts = amendment({**NEW_PRICE, "amendment_number": value})

    assert outcome(given_facts) == cannot(Reason.data_unclear)
    assert k8(given_facts).findings[0].fields == ["amendment_number"]


def test_an_amendment_that_changes_nothing() -> None:
    assert outcome(amendment({})) == cannot(Reason.data_missing)


@pytest.mark.parametrize("field", ["lines.1.item", "lines.1.unit_price"])
def test_an_amendment_line_needs_item_and_price(field: str) -> None:
    changes = {**NEW_PRICE, "valid_until": "2027-12-31", field: MISSING}

    assert outcome(amendment(changes)) == cannot(Reason.data_missing)


@pytest.mark.parametrize("field", ["valid_until", "payment_term_days"])
def test_an_unclear_end_or_term_of_an_amendment(field: str) -> None:
    # After the contract ended: an unclear end must not be taken as "no new end"
    changes = {**NEW_PRICE, "valid_from": "2027-02-01", "valid_until": "2027-12-31"}

    given_facts = amendment({**changes, field: UNCLEAR})

    assert outcome(given_facts) == cannot(Reason.data_unclear)


def test_an_end_that_does_not_parse_is_not_taken_as_no_new_end() -> None:
    changes = {**NEW_PRICE, "valid_from": "2027-02-01", "valid_until": "31/12/2027"}

    assert outcome(amendment(changes)) == cannot(Reason.data_unclear)


@pytest.mark.parametrize(
    "terms",
    [
        [],
        [term("CT-040")],
        [term(supplier=OTHER)],
        [change(1, "2026-01-01", end="2026-12-31")],
    ],
    ids=["none", "other number", "other supplier", "unapproved"],
)
def test_an_amendment_without_an_approved_contract(terms: list[ContractTerm]) -> None:
    given_facts = amendment(NEW_PRICE, terms=terms)

    assert outcome(given_facts) == cannot(Reason.no_approved_contract)
    assert k8(given_facts).findings[0].passage_id == PASSAGES["POL-03", "4.3"]


@pytest.mark.parametrize(
    ("erp_answered", "reason"),
    [(True, Reason.no_supplier), (False, Reason.erp_unavailable)],
)
def test_an_amendment_without_a_supplier(erp_answered: bool, reason: Reason) -> None:
    given_facts = amendment(NEW_PRICE, supplier=None, erp_answered=erp_answered)

    assert outcome(given_facts) == cannot(reason)


def test_an_amendment_whose_new_end_is_before_its_start() -> None:
    given_facts = amendment({"valid_until": "2026-05-31"})

    assert outcome(given_facts) == fails(Reason.end_before_start)


def test_an_amendment_that_starts_after_the_contract_ended() -> None:
    given_facts = amendment({**NEW_PRICE, "valid_from": "2027-01-01"})

    assert outcome(given_facts) == fails(Reason.end_before_start)
    finding = k8(given_facts).findings[0]
    assert finding.found == {"valid_until": "2026-12-31"}
    assert finding.fields == ["valid_from"]


def test_an_unclear_term_does_not_hide_a_start_after_the_approved_end() -> None:
    changes = {**NEW_PRICE, "valid_from": "2027-01-01", "payment_term_days": UNCLEAR}

    given_facts = amendment(changes)

    assert outcome(given_facts) == fails(Reason.data_unclear, Reason.end_before_start)


def test_the_end_in_force_comes_from_an_earlier_approved_amendment() -> None:
    extension = change(1, "2026-12-01", end="2027-12-31")
    changes = {**NEW_PRICE, "amendment_number": "2", "valid_from": "2027-01-01"}

    assert outcome(amendment(changes, terms=[CT031, extension])) == PASS


def test_the_end_in_force_is_the_one_on_the_start_of_the_amendment() -> None:
    later = change(1, "2027-02-01", end="2027-12-31")
    changes = {**NEW_PRICE, "amendment_number": "2", "valid_from": "2027-01-01"}

    given_facts = amendment(changes, terms=[CT031, later])

    assert outcome(given_facts) == fails(Reason.end_before_start)


def test_an_approved_contract_without_an_end_gives_no_end() -> None:
    given_facts = amendment(NEW_PRICE, terms=[term(end=None)])

    assert outcome(given_facts) == cannot(Reason.data_missing)
    assert k8(given_facts).findings[0].found == {"missing": "valid_until"}


def test_the_approved_end_is_not_used_when_the_reading_is_not_done() -> None:
    # The new end may be what the model failed to read
    given_facts = amendment(
        {**NEW_PRICE, "valid_from": "2027-01-01"}, status=RunStatus.model_error
    )

    assert outcome(given_facts) == cannot(Reason.model_error)


@pytest.mark.parametrize(
    ("pages", "reason"),
    [((2, 1), Reason.pages_not_read), ((0, 0), Reason.data_missing)],
    ids=["one page unread", "no page"],
)
def test_the_approved_end_is_not_used_when_not_all_pages_are_read(
    pages: tuple[int, int], reason: Reason
) -> None:
    # The new end may be on the page that was not read
    given_facts = amendment({**NEW_PRICE, "valid_from": "2027-01-01"}, pages=pages)

    assert outcome(given_facts) == cannot(reason)


def test_a_stated_end_before_the_start_fails_with_a_page_unread() -> None:
    given_facts = amendment({"valid_until": "2026-05-31"}, pages=(2, 1))

    assert outcome(given_facts) == fails(Reason.pages_not_read, Reason.end_before_start)


def priced_lines(count: int) -> dict[str, object]:
    return {
        f"lines.{n}.{name}": value
        for n in range(1, count + 1)
        for name, value in (("item", "P-204"), ("unit_price", "120.00"))
    }


@pytest.mark.parametrize(
    ("count", "expected"),
    [(40, fails(Reason.end_before_start)), (41, cannot(Reason.too_many_items))],
)
def test_the_approved_end_is_used_only_up_to_the_limit_of_items(
    count: int, expected: object
) -> None:
    # The new end may be in the part that is over the limit
    changes = {**priced_lines(count), "valid_from": "2027-01-01"}

    assert outcome(amendment(changes)) == expected


def test_a_stated_end_before_the_start_fails_with_too_many_items() -> None:
    given_facts = amendment({**priced_lines(41), "valid_until": "2026-05-31"})

    expected = fails(Reason.too_many_items, Reason.end_before_start)
    assert outcome(given_facts) == expected


def test_too_many_items_do_not_ask_for_the_end_of_the_contract() -> None:
    given_facts = amendment(priced_lines(41), terms=[term(end=None)])

    assert outcome(given_facts) == cannot(Reason.too_many_items)


NOT_ABOVE_ZERO = fails(Reason.price_not_above_zero)
NOT_HELD = cannot(Reason.data_unclear)


@pytest.mark.parametrize(
    ("value", "expected", "shown"),
    [
        ("0.00009", NOT_HELD, "0.00009"),
        ("0", NOT_ABOVE_ZERO, "0.00"),
        ("-1", NOT_ABOVE_ZERO, "-1.00"),
        ("0.12345", NOT_HELD, "0.12345"),
        ("9999999999.9999", PASS, None),
        ("10000000000", NOT_HELD, "10000000000"),
        ("118.000000", PASS, None),
        ("118.00", PASS, None),
    ],
)
@pytest.mark.parametrize(
    "build",
    [contract, lambda changes: amendment({**NEW_PRICE, **changes})],
    ids=["contract", "amendment"],
)
def test_a_price_passes_only_when_the_table_holds_it(
    build: Callable[[dict[str, object]], Facts],
    value: str,
    expected: object,
    shown: str | None,
) -> None:
    given_facts = build({"lines.1.unit_price": value})
    for field in given_facts.reading.fields:
        if field.name == "lines.1.unit_price":
            field.page = 3

    assert outcome(given_facts) == expected
    if shown is not None:
        finding = k8(given_facts).findings[0]
        assert finding.fields == ["lines.1.unit_price"]
        assert finding.found["unit_price"] == shown
        assert finding.found["page"] == 3
        assert finding.passage_id == PASSAGES["POL-03", "3.3"]


days = st.integers(min_value=-400, max_value=400)


@given(
    issued=st.dates(min_value=date(2026, 1, 1), max_value=date(2026, 12, 31)),
    term_days=st.integers(min_value=0, max_value=365),
    offset=days,
)
def test_the_due_date_counts_calendar_days(
    issued: date, term_days: int, offset: int
) -> None:
    due = issued + timedelta(days=term_days + offset)

    given_facts = invoice(
        due.isoformat(), issued=issued.isoformat(), terms=[term(days=term_days)]
    )

    assert outcome(given_facts) == (EARLY if offset < 0 else PASS)
