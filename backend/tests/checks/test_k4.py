"""K4. Quantity (docs/RULES.md)."""

import uuid
from decimal import Decimal
from typing import Any

import pytest

from app.checks import CheckOutput, OtherCase
from app.checks.k4 import check_k4
from app.statuses import (
    CaseStatus,
    CheckOutcome,
    DocumentType,
    Reason,
    RunStatus,
)
from tests.checks.make import (
    MISSING,
    UNCLEAR,
    facts,
    no_erp,
    order,
    other,
    reasons,
    receipt,
    sections,
)

FAIL, CANNOT, PASS = CheckOutcome.fail, CheckOutcome.cannot_check, CheckOutcome.pass_
SHEET = DocumentType.delivery_sheet


def invoice(quantity: object = "50", **parts: Any) -> CheckOutput:
    return check_k4(facts({"lines.1.quantity": quantity}, **parts))


def sheet(quantity: object = "50", **parts: Any) -> CheckOutput:
    return invoice(quantity, type=SHEET, **parts)


def lines(*quantities: str | None, item: str | None = "P-204") -> list[dict[str, Any]]:
    return [{"item": item, "quantity": quantity} for quantity in quantities]


def delivery(quantity: str | None = "50", **changes: Any) -> OtherCase:
    """An approved delivery sheet of the story."""
    values = {
        "type": SHEET,
        "status": CaseStatus.approved,
        "total": None,
        "lines": lines(quantity),
        **changes,
    }
    return other(**values)


def charged(quantity: str | None = "10", **changes: Any) -> OtherCase:
    return other(**{"lines": lines(quantity), **changes})


def ordered(quantity: str) -> Any:
    return order(lines=[{"item": "P-204", "quantity": quantity, "unit_price": "1"}])


def test_worked_sum() -> None:
    output = invoice(other_cases=[delivery()])

    assert output.result == PASS
    assert reasons(output) == [None]
    assert output.findings[0].expected == {
        "item": "P-204",
        "ordered": "50",
        "delivered": "50",
        "already_counted": "0",
        "up_to": "50",
    }
    assert output.findings[0].found == {"item": "P-204", "quantity": "50", "sum": "50"}


def test_turns_one_unit_above_fails() -> None:
    output = invoice("51", other_cases=[delivery()])

    assert output.result == FAIL
    assert reasons(output) == [Reason.quantity_above_allowed]
    assert output.findings[0].difference == {"units": "1"}
    assert output.findings[0].fields == ["lines.1.item", "lines.1.quantity"]
    assert sections(output) == [("POL-04", "2.1")]


def test_two_lines_of_one_item_are_added() -> None:
    second: dict[str, object] = {"lines.2.item": "p 204", "lines.2.quantity": "21"}
    output = check_k4(facts({"lines.1.quantity": "30", **second}))

    assert reasons(output) == [Reason.quantity_above_allowed]
    assert output.findings[0].found["sum"] == "51"


@pytest.mark.parametrize(
    ("receipts", "sheets", "result"),
    [
        (["50"], ["50"], FAIL),  # 50 delivered, not 100
        (["30", "20"], [], FAIL),
        ([], ["30", "30"], PASS),
        (["20"], ["60"], PASS),  # the larger of the two
        (["60"], ["20"], PASS),
    ],
)
def test_receipts_and_approved_sheets_are_not_added(
    receipts: list[str], sheets: list[str], result: CheckOutcome
) -> None:
    output = invoice(
        "60",
        order=ordered("100"),
        receipts=[receipt(quantity) for quantity in receipts],
        other_cases=[delivery(quantity) for quantity in sheets],
    )

    assert output.result == result


@pytest.mark.parametrize("status", [s for s in CaseStatus if s != CaseStatus.approved])
def test_only_an_approved_sheet_is_a_delivery(status: CaseStatus) -> None:
    output = invoice(receipts=[], other_cases=[delivery(status=status)])

    assert reasons(output) == [Reason.no_delivery_record]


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
def test_which_other_invoices_are_added(status: str, before: bool, after: bool) -> None:
    for minutes, counts in ((-1, before), (1, after)):
        case = charged(status=status, minutes=minutes)

        assert invoice(other_cases=[case]).result == (FAIL if counts else PASS)


def test_a_case_never_counts_itself() -> None:
    assert invoice(other_cases=[charged(id=uuid.UUID(int=2**100))]).result == PASS


@pytest.mark.parametrize(
    ("changes", "result"),
    [
        ({"order_numbers": ["PO-9", "po 4471"]}, FAIL),
        ({"order_numbers": ["PO-9"]}, PASS),
        ({"supplier_cnpj": "22333444000100"}, PASS),
        ({"supplier_cnpj": None}, PASS),
        ({"type": SHEET, "status": CaseStatus.waiting_approval}, PASS),
    ],
)
def test_a_counted_case_names_the_order_and_is_of_its_supplier(
    changes: dict[str, Any], result: CheckOutcome
) -> None:
    assert invoice(other_cases=[charged(**changes)]).result == result


@pytest.mark.parametrize("quantity", ["0", "-10"])
def test_a_counted_quantity_of_zero_or_less_adds_zero(quantity: str) -> None:
    cases = [charged("1"), charged(quantity)]

    assert reasons(invoice(other_cases=cases)) == [Reason.quantity_above_allowed]


@pytest.mark.parametrize("quantity", ["0", "-1"])
@pytest.mark.parametrize(
    "parts",
    [
        {},
        {"erp_answered": False, "order": None, "supplier": None},
        {"order": None},
        {"limits": {}},
        {"type": SHEET},
    ],
)
def test_a_quantity_of_zero_or_less_fails_whatever_else_is_missing(
    quantity: str, parts: dict[str, Any]
) -> None:
    second: dict[str, object] = {
        "lines.1.quantity": "50",
        "lines.2.item": "P-204",
        "lines.2.quantity": quantity,
    }
    output = check_k4(facts(second, **parts))

    assert output.result == FAIL
    assert Reason.quantity_not_above_zero in reasons(output)
    assert ("POL-04", "2.4") in sections(output)


@pytest.mark.parametrize(("make", "section"), [(invoice, "2.1"), (sheet, "3.3")])
def test_an_item_that_is_not_on_the_order_fails(make: Any, section: str) -> None:
    output = make(order=order(lines=[]))

    assert output.result == FAIL
    assert reasons(output) == [Reason.item_not_on_order]
    assert sections(output) == [("POL-04", section)]


def test_a_sheet_is_compared_with_the_ordered_quantity_only() -> None:
    counted = delivery("10", status=CaseStatus.waiting_review)

    assert sheet(receipts=[]).result == PASS
    assert sheet("40", receipts=[], other_cases=[counted]).result == PASS
    output = sheet("41", other_cases=[counted])
    assert reasons(output) == [Reason.quantity_above_allowed]
    assert sections(output) == [("POL-04", "3.2")]
    assert "delivered" not in output.findings[0].expected


def test_invoices_are_not_added_to_a_sheet() -> None:
    assert sheet(other_cases=[charged()]).result == PASS


@pytest.mark.parametrize("name", ["lines.1.item", "lines.1.quantity"])
@pytest.mark.parametrize(
    ("value", "reason"),
    [(MISSING, Reason.data_missing), (UNCLEAR, Reason.data_unclear)],
)
def test_an_item_or_quantity_not_known_cannot_be_checked(
    name: str, value: object, reason: Reason
) -> None:
    output = check_k4(facts({name: value}))

    assert output.result == CANNOT
    assert reasons(output) == [reason]


def test_no_lines_cannot_be_checked() -> None:
    nothing: dict[str, object] = dict.fromkeys(
        (f"lines.1.{key}" for key in ("item", "quantity", "unit_price", "line_total")),
        MISSING,
    )
    output = check_k4(facts(nothing))

    assert output.result == CANNOT
    assert reasons(output) == [Reason.data_missing]


@pytest.mark.parametrize(
    "changes",
    [
        {"order_number": MISSING},
        {"order_number": UNCLEAR},
        {"order_number.2": "PO-4472"},
        {"order_number.2": UNCLEAR},
    ],
)
def test_without_a_passing_order_it_cannot_be_checked(
    changes: dict[str, object],
) -> None:
    output = check_k4(facts({**changes, "lines.1.quantity": "99"}))

    assert output.result == CANNOT
    assert reasons(output) == [Reason.order_not_valid]


def test_no_erp_cannot_be_checked() -> None:
    output = check_k4(no_erp({"lines.1.quantity": "99"}))

    assert output.result == CANNOT
    assert reasons(output) == [Reason.erp_unavailable]


@pytest.mark.parametrize(
    "counted",
    [
        charged(None),
        charged(lines=lines("1", item=None)),
        charged(lines=[]),
        delivery(None),
        delivery(lines=lines("1", item=None)),
        delivery(lines=[]),
    ],
)
def test_a_counted_case_not_fully_known_cannot_be_checked(counted: OtherCase) -> None:
    output = invoice(other_cases=[counted])

    assert output.result == CANNOT
    assert reasons(output) == [Reason.data_unclear]


def test_a_known_sum_above_the_ordered_quantity_still_fails() -> None:
    output = invoice(other_cases=[charged(None), charged("1")])

    assert output.result == FAIL
    assert reasons(output) == [Reason.data_unclear, Reason.quantity_above_allowed]


def test_above_delivered_is_not_certain_when_a_sheet_is_not_fully_known() -> None:
    cases = [delivery("10"), delivery(None)]

    output = invoice(order=ordered("100"), receipts=[], other_cases=cases)
    assert reasons(output) == [Reason.data_unclear]

    output = invoice("101", order=ordered("100"), receipts=[], other_cases=cases)
    assert output.result == FAIL
    assert "delivered" not in output.findings[-1].expected


def test_a_sheet_with_another_item_unknown_leaves_this_delivery_certain() -> None:
    cases = [delivery(lines=lines(None, item="X-1"))]
    output = invoice("51", order=ordered("100"), other_cases=cases)

    assert Reason.quantity_above_allowed in reasons(output)


def test_no_record_of_delivery_cannot_be_checked() -> None:
    output = invoice(receipts=[])

    assert output.result == CANNOT
    assert reasons(output) == [Reason.no_delivery_record]
    assert reasons(invoice("51", receipts=[])) == [Reason.quantity_above_allowed]


def test_no_limit_cannot_be_checked() -> None:
    output = invoice(limits={})

    assert output.result == CANNOT
    assert reasons(output) == [Reason.data_missing]


def test_the_limit_comes_from_the_facts() -> None:
    assert invoice("51", limits={"QUANTITY_TOLERANCE": Decimal(1)}).result == PASS


def test_one_finding_for_each_item_that_is_not_a_pass() -> None:
    second: dict[str, object] = {"lines.2.item": "X-1", "lines.2.quantity": "1"}
    output = check_k4(facts({"lines.1.quantity": "51", **second}))

    assert reasons(output) == [
        Reason.quantity_above_allowed,
        Reason.item_not_on_order,
    ]


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (RunStatus.model_error, Reason.model_error),
        (RunStatus.reading_error, Reason.data_missing),
    ],
)
def test_a_reading_that_failed_never_passes(status: RunStatus, reason: Reason) -> None:
    output = check_k4(facts(status=status))

    assert output.result == CANNOT
    assert reasons(output) == [reason]
    assert check_k4(facts({"lines.1.quantity": "0"}, status)).result == FAIL
