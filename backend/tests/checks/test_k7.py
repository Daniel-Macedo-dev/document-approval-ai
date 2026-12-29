"""K7. Duplicate (docs/RULES.md)."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.checks import CheckOutput, OtherCase, Payable
from app.checks.k7 import check_k7
from app.statuses import CaseStatus, CheckOutcome, DocumentType, Reason, RunStatus
from tests.checks.make import (
    MISSING,
    READ_AMENDMENT_NUMBERS,
    UNCLEAR,
    UNREAD_AMENDMENT_NUMBERS,
    VALE,
    facts,
    no_erp,
    other,
    reasons,
    sections,
)

FAIL, CANNOT, PASS = CheckOutcome.fail, CheckOutcome.cannot_check, CheckOutcome.pass_
FILE = "f" * 64  # the fingerprint of the current document
NUMBER = "000819"
AMENDMENT = DocumentType.amendment


def copy(**changes: Any) -> OtherCase:
    """An earlier case with the same file and nothing else in common."""
    return other(**{"fingerprint": FILE, "number": "1", **changes})


def twin(**changes: Any) -> OtherCase:
    """An earlier case with the same number in another file."""
    return other(**{"number": NUMBER, **changes})


def check(*cases: OtherCase, **parts: Any) -> CheckOutput:
    return check_k7(facts(other_cases=list(cases), **parts))


def payable(number: str = NUMBER, supplier: str = VALE) -> Payable:
    return Payable(
        payable_id=7,
        supplier_cnpj=supplier,
        invoice_number=number,
        order_number=None,
        amount=Decimal("5900.00"),
        payment_date=date(2026, 12, 21),
    )


def test_worked_sum_the_one_sent_back_has_another_number() -> None:
    sent_back = other(number="000812", status=CaseStatus.sent_back)
    output = check(sent_back)

    assert output.result == PASS
    assert reasons(output) == [None]
    assert output.findings[0].expected == {"earlier_documents": 0}
    assert output.findings[0].found == {"earlier_documents": 0, "number": NUMBER}


def test_turns_the_same_file_again_under_another_name() -> None:
    first = copy(number=NUMBER, status=CaseStatus.waiting_approval)
    output = check(first)

    assert output.result == FAIL
    assert reasons(output) == [Reason.same_file, Reason.same_number]
    assert output.findings[0].found["case_id"] == str(first.id)
    assert output.findings[0].found["status"] == "waiting_approval"


@pytest.mark.parametrize(
    ("status", "file_before", "file_after", "number_before", "number_after"),
    [
        ("approved", True, True, True, True),
        ("posting", True, True, True, True),
        ("posted", True, True, True, True),
        ("waiting_approval", True, False, True, False),
        ("waiting_review", True, False, True, False),
        ("received", True, False, True, False),
        ("reading", True, False, True, False),
        ("checking", True, False, True, False),
        ("rejected", True, False, True, False),
        ("sent_back", True, False, False, False),
    ],
)
def test_the_table_of_other_cases(
    status: str,
    file_before: bool,
    file_after: bool,
    number_before: bool,
    number_after: bool,
) -> None:
    for make, reason, before, after in (
        (copy, Reason.same_file, file_before, file_after),
        (twin, Reason.same_number, number_before, number_after),
    ):
        for minutes, counts in ((-1, before), (1, after)):
            found = reasons(check(make(status=status, minutes=minutes)))

            assert found == [reason if counts else None]


@pytest.mark.parametrize("status", ["received", "checking"])
@pytest.mark.parametrize("minutes", [0, 1])
def test_two_copies_sent_together_do_not_both_pass(status: str, minutes: int) -> None:
    first = facts(case_id=uuid.UUID(int=1))
    second = facts(case_id=uuid.UUID(int=2))
    second.received_at = second.received_at.replace(minute=minutes)
    seen_by_first = copy(id=second.case_id, status=status, minutes=minutes, number=None)
    seen_by_second = copy(id=first.case_id, status=status, minutes=0, number=None)

    first.other_cases = [seen_by_first]
    second.other_cases = [seen_by_second]

    assert check_k7(first).result == PASS
    assert reasons(check_k7(second)) == [Reason.same_file]


def test_a_case_never_counts_itself() -> None:
    itself = copy(id=uuid.UUID(int=2**100), number=NUMBER)

    assert check(itself).result == PASS


def test_the_rule_of_a_sent_back_file_and_of_a_rejected_number() -> None:
    assert sections(check(copy(status=CaseStatus.sent_back))) == [("POL-06", "3.1")]
    assert sections(check(twin(status=CaseStatus.rejected))) == [("POL-06", "3.2")]


@pytest.mark.parametrize("number", ["819", "000.000.819", "8-19"])
def test_numbers_are_compared_normalised(number: str) -> None:
    assert reasons(check(twin(number=number))) == [Reason.same_number]


@pytest.mark.parametrize(
    "changes",
    [
        {"supplier_cnpj": "12121212000100"},
        {"supplier_cnpj": None},
        {"type": DocumentType.delivery_sheet},
        {"number": "820"},
        {"number": None},
    ],
)
def test_another_supplier_type_or_number_is_not_a_duplicate(
    changes: dict[str, Any],
) -> None:
    assert check(twin(**changes)).result == PASS


def test_an_invoice_with_a_payable_is_a_duplicate() -> None:
    output = check(payables=[payable("819")])

    assert output.result == FAIL
    assert reasons(output) == [Reason.same_number]
    assert output.findings[0].found == {
        "payable_id": 7,
        "number": "819",
        "amount": "5900.00",
        "payment_date": "2026-12-21",
    }
    assert sections(output) == [("POL-06", "4.2")]


@pytest.mark.parametrize(
    "parts",
    [
        {"payables": [payable("820")]},
        {"payables": [payable(supplier="12121212000100")]},
        {"payables": [payable()], "type": DocumentType.delivery_sheet},
    ],
)
def test_another_payable_is_not_a_duplicate(parts: dict[str, Any]) -> None:
    assert check(**parts).result == PASS


@pytest.mark.parametrize(
    ("number", "result"), [(1, FAIL), (2, PASS), (0, PASS), (None, PASS)]
)
def test_an_amendment_is_known_by_both_numbers(
    number: int | None, result: CheckOutcome
) -> None:
    case = twin(type=AMENDMENT, amendment_number=number)

    output = check_k7(
        facts({"amendment_number": "01"}, type=AMENDMENT, other_cases=[case])
    )

    assert output.result == result


@pytest.mark.parametrize("value", ["01", " 1 "])
def test_an_amendment_number_may_have_zeros_and_spaces_around(value: str) -> None:
    case = twin(type=AMENDMENT, amendment_number=1)

    output = check_k7(
        facts({"amendment_number": value}, type=AMENDMENT, other_cases=[case])
    )

    assert reasons(output) == [Reason.same_number]


@pytest.mark.parametrize(
    ("value", "digits"),
    [("1.5", 15), ("-1", 1), ("+1", 1), ("1 5", 15), ("1a", 1), ("A-1", 1)],
)
def test_an_amendment_number_is_digits_only(value: str, digits: int) -> None:
    # A case whose number is the digits of the text, which must not be read
    case = twin(type=AMENDMENT, amendment_number=digits)

    output = check_k7(
        facts({"amendment_number": value}, type=AMENDMENT, other_cases=[case])
    )

    assert output.result == CANNOT
    assert reasons(output) == [Reason.data_unclear]


@pytest.mark.parametrize(("value", "number"), READ_AMENDMENT_NUMBERS)
def test_an_amendment_number_from_1_to_999999_is_read(value: str, number: int) -> None:
    case = twin(type=AMENDMENT, amendment_number=number)

    output = check_k7(
        facts({"amendment_number": value}, type=AMENDMENT, other_cases=[case])
    )

    assert output.result == FAIL
    assert reasons(output) == [Reason.same_number]


@pytest.mark.parametrize(("value", "loose"), UNREAD_AMENDMENT_NUMBERS)
def test_another_amendment_number_is_unclear(value: str, loose: int) -> None:
    case = twin(type=AMENDMENT, amendment_number=loose)

    output = check_k7(
        facts({"amendment_number": value}, type=AMENDMENT, other_cases=[case])
    )

    assert output.result == CANNOT
    assert reasons(output) == [Reason.data_unclear]


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        (MISSING, Reason.data_missing),
        (UNCLEAR, Reason.data_unclear),
        ("A", Reason.data_unclear),
    ],
)
def test_a_missing_amendment_number_is_never_read_as_zero(
    value: object, reason: Reason
) -> None:
    case = twin(type=AMENDMENT, amendment_number=0)

    output = check_k7(
        facts({"amendment_number": value}, type=AMENDMENT, other_cases=[case])
    )

    assert output.result == CANNOT
    assert reasons(output) == [reason]


@pytest.mark.parametrize("type", list(DocumentType))
@pytest.mark.parametrize(
    ("value", "reason"),
    [(MISSING, Reason.data_missing), (UNCLEAR, Reason.data_unclear)],
)
def test_without_the_number_it_cannot_be_checked(
    type: DocumentType, value: object, reason: Reason
) -> None:
    changes = {"number": value, "amendment_number": "1"}
    output = check_k7(facts(changes, type=type))

    assert output.result == CANNOT
    assert reasons(output) == [reason]


@pytest.mark.parametrize("type", list(DocumentType))
def test_without_a_supplier_it_cannot_be_checked(type: DocumentType) -> None:
    changes: dict[str, object] = {"amendment_number": "1"}
    output = check_k7(facts(changes, type=type, supplier=None))

    assert output.result == CANNOT
    assert reasons(output) == [Reason.no_supplier]


@pytest.mark.parametrize("type", list(DocumentType))
def test_no_erp_cannot_be_checked(type: DocumentType) -> None:
    output = check_k7(no_erp({"amendment_number": "1"}, type=type))

    assert output.result == CANNOT
    assert reasons(output) == [Reason.erp_unavailable]


def test_an_invoice_needs_the_payables() -> None:
    output = check(erp_answered=False)

    assert reasons(output) == [Reason.erp_unavailable]


def test_the_same_file_fails_without_the_erp() -> None:
    output = check_k7(no_erp(other_cases=[copy()]))

    assert output.result == FAIL
    assert Reason.same_file in reasons(output)


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (RunStatus.model_error, Reason.model_error),
        (RunStatus.reading_error, Reason.data_missing),
    ],
)
def test_a_reading_that_failed_never_passes(status: RunStatus, reason: Reason) -> None:
    output = check_k7(facts(status=status))

    assert output.result == CANNOT
    assert reasons(output) == [reason]
    assert check_k7(facts(status=status, other_cases=[copy()])).result == FAIL
