"""When K2 is pass (docs/RULES.md), which K4 needs."""

from typing import Any

import pytest

from app.checks.order import passing_order
from app.statuses import RunStatus
from tests.checks.make import INACTIVE, MISSING, UNCLEAR, facts, no_erp, order


def test_worked_sum() -> None:
    assert passing_order(facts()) == order()


@pytest.mark.parametrize(
    "changes",
    [
        {"order_number": "po 4471"},
        {"order_number.2": "PO4471"},
    ],
)
def test_the_same_number_written_twice_is_one_order(
    changes: dict[str, object],
) -> None:
    assert passing_order(facts(changes)) == order()


def test_an_inactive_supplier_is_still_the_supplier_of_the_case() -> None:
    assert passing_order(facts(supplier=INACTIVE)) == order()


def test_turns_an_order_that_does_not_exist() -> None:
    assert passing_order(facts({"order_number": "PO-4472"}, order=None)) is None
    assert passing_order(facts({"order_number": "PO-4472"})) is None


@pytest.mark.parametrize(
    "changes",
    [
        {"order_number": MISSING},
        {"order_number": UNCLEAR},
        {"order_number": "--"},
        {"order_number.2": "PO-4472"},
        {"order_number.2": UNCLEAR},
    ],
)
def test_it_needs_exactly_one_clear_number(changes: dict[str, object]) -> None:
    assert passing_order(facts(changes)) is None


@pytest.mark.parametrize(
    "parts",
    [
        {"order": order(status="closed")},
        {"order": order(status="cancelled")},
        {"order": order(supplier="22333444000100")},
        {"supplier": None},
    ],
)
def test_the_order_is_open_and_of_the_supplier(parts: dict[str, Any]) -> None:
    assert passing_order(facts(**parts)) is None


def test_it_needs_the_erp_and_a_reading() -> None:
    assert passing_order(no_erp()) is None
    assert passing_order(facts(status=RunStatus.model_error)) is None
