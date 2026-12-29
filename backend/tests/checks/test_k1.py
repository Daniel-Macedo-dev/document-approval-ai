"""K1. Supplier (docs/RULES.md)."""

import pytest

from app.checks.k1 import check_k1
from app.statuses import CheckOutcome, DocumentType, Reason, RunStatus
from tests.checks.labelled import BUYER
from tests.checks.make import (
    INACTIVE,
    MISSING,
    SUPPLIER,
    UNCLEAR,
    VALE,
    VALE_NAME,
    facts,
    no_erp,
    reasons,
    sections,
)

SHEET = DocumentType.delivery_sheet
FAIL, CANNOT, PASS = CheckOutcome.fail, CheckOutcome.cannot_check, CheckOutcome.pass_


def test_worked_sum() -> None:
    output = check_k1(facts())

    assert output.result == PASS
    assert reasons(output) == [None]
    assert output.findings[0].found == {
        "supplier_cnpj": VALE,
        "supplier_name": VALE_NAME,
        "status": "active",
    }


def test_turns_another_last_digit_is_not_registered() -> None:
    output = check_k1(facts({"supplier_cnpj": "00000014000101"}, supplier=None))

    assert output.result == FAIL
    assert reasons(output) == [Reason.not_registered]
    assert output.findings[0].fields == ["supplier_cnpj"]
    assert sections(output) == [("POL-01", "2.1")]


def test_an_inactive_supplier_fails() -> None:
    output = check_k1(facts(supplier=INACTIVE))

    assert output.result == FAIL
    assert reasons(output) == [Reason.inactive_supplier]
    assert output.findings[0].found["status"] == "inactive"


@pytest.mark.parametrize("erp", [True, False])
def test_the_buyers_own_cnpj_fails_with_or_without_the_erp(erp: bool) -> None:
    make = facts if erp else no_erp
    output = check_k1(make({"supplier_cnpj": BUYER}, supplier=None))

    assert output.result == FAIL
    assert Reason.buyers_own_cnpj in reasons(output)
    assert ("POL-01", "2.4") in sections(output)


@pytest.mark.parametrize("erp", [True, False])
def test_another_recipient_fails_with_or_without_the_erp(erp: bool) -> None:
    make = facts if erp else no_erp
    output = check_k1(make({"recipient_cnpj": "15151515000100"}))

    assert output.result == FAIL
    assert Reason.other_recipient in reasons(output)
    assert ("POL-01", "3.1") in sections(output)


def test_a_fail_wins_over_cannot_check_and_both_are_shown() -> None:
    output = check_k1(facts({"recipient_cnpj": MISSING}, supplier=INACTIVE))

    assert output.result == FAIL
    assert reasons(output) == [Reason.inactive_supplier, Reason.data_missing]


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"supplier_cnpj": MISSING}, Reason.data_missing),
        ({"supplier_cnpj": UNCLEAR}, Reason.data_unclear),
        ({"supplier_cnpj": "0000001400010"}, Reason.data_unclear),
        ({"recipient_cnpj": MISSING}, Reason.data_missing),
        ({"recipient_cnpj": UNCLEAR}, Reason.data_unclear),
        ({"recipient_cnpj": "111"}, Reason.data_unclear),
    ],
)
@pytest.mark.parametrize(
    "type",
    [DocumentType.invoice, DocumentType.contract, DocumentType.amendment],
)
def test_a_missing_or_unclear_cnpj_cannot_be_checked(
    type: DocumentType, changes: dict[str, object], reason: Reason
) -> None:
    output = check_k1(facts(changes, type=type))

    assert output.result == CANNOT
    assert reasons(output) == [reason]
    assert output.findings[0].found == {"missing": next(iter(changes))}


def test_no_erp_cannot_be_checked() -> None:
    output = check_k1(no_erp())

    assert output.result == CANNOT
    assert reasons(output) == [Reason.erp_unavailable]


def test_no_buyer_cnpj_cannot_be_checked() -> None:
    output = check_k1(facts(buyer_cnpj=""))

    assert output.result == CANNOT
    assert reasons(output) == [Reason.data_missing]


def test_two_numbers_that_are_unusable_are_not_the_same_number() -> None:
    unusable = SUPPLIER.model_copy(update={"cnpj": ""})
    output = check_k1(
        facts(
            {"supplier_cnpj": MISSING},
            type=SHEET,
            supplier=unusable,
            buyer_cnpj="",
        )
    )

    assert output.result == CANNOT
    assert reasons(output) == [Reason.data_missing]


@pytest.mark.parametrize(
    ("changes", "fields"),
    [
        ({"recipient_cnpj": MISSING}, ["supplier_cnpj"]),
        (
            {"recipient_cnpj": MISSING, "supplier_cnpj": MISSING},
            ["supplier_name"],
        ),
        ({}, ["supplier_cnpj", "recipient_cnpj"]),
        ({"supplier_cnpj": MISSING}, ["supplier_name", "recipient_cnpj"]),
    ],
)
def test_a_pass_names_the_recipient_only_when_it_is_shown(
    changes: dict[str, object], fields: list[str]
) -> None:
    output = check_k1(facts(changes, type=SHEET))

    assert output.result == PASS
    assert output.findings[0].fields == fields


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (RunStatus.model_error, Reason.model_error),
        (RunStatus.reading_error, Reason.data_missing),
    ],
)
def test_a_reading_that_failed_never_passes(status: RunStatus, reason: Reason) -> None:
    output = check_k1(facts(status=status))

    assert output.result == CANNOT
    assert reasons(output) == [reason]
    assert check_k1(facts(status=status, supplier=INACTIVE)).result == FAIL


def test_a_supplier_that_does_not_match_the_document_never_passes() -> None:
    wrong = SUPPLIER.model_copy(update={"cnpj": "22333444000100"})
    output = check_k1(facts(supplier=wrong))

    assert output.result == CANNOT
    assert reasons(output) == [Reason.no_supplier]


@pytest.mark.parametrize("recipient", [MISSING, BUYER])
def test_a_sheet_passes_by_name_and_needs_no_recipient(recipient: object) -> None:
    changes = {
        "supplier_cnpj": MISSING,
        "supplier_name": "metalurgica  ficticia do vale ltda.",
        "recipient_cnpj": recipient,
    }
    output = check_k1(facts(changes, type=SHEET))

    assert output.result == PASS
    assert "supplier_name" in output.findings[0].fields


@pytest.mark.parametrize(
    ("changes", "supplier", "result", "reason"),
    [
        ({}, INACTIVE, FAIL, Reason.inactive_supplier),
        ({}, None, CANNOT, Reason.no_supplier),
        ({"supplier_name": "Outra Ltda."}, SUPPLIER, CANNOT, Reason.no_supplier),
        ({"supplier_name": MISSING}, None, CANNOT, Reason.data_missing),
        ({"supplier_name": UNCLEAR}, None, CANNOT, Reason.data_unclear),
        ({"supplier_cnpj": UNCLEAR}, SUPPLIER, CANNOT, Reason.data_unclear),
        ({"recipient_cnpj": UNCLEAR}, SUPPLIER, CANNOT, Reason.data_unclear),
        ({"recipient_cnpj": VALE}, SUPPLIER, FAIL, Reason.other_recipient),
    ],
)
def test_sheet_without_cnpj(
    changes: dict[str, object],
    supplier: object,
    result: CheckOutcome,
    reason: Reason,
) -> None:
    document = {"supplier_cnpj": MISSING, **changes}
    output = check_k1(facts(document, type=SHEET, supplier=supplier))

    assert output.result == result
    assert reasons(output) == [reason]
