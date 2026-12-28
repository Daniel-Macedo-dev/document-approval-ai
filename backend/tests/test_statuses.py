"""The shared vocabulary, without a database."""

import json
from enum import StrEnum
from typing import Any

import pytest
from pydantic import ValidationError

from app.statuses import (
    ALLOWED_MOVES,
    CHECKS,
    DECIDES,
    Action,
    CaseStatus,
    CheckOutcome,
    DocumentType,
    FieldState,
    Finding,
    Reason,
    Role,
    Rule,
    RunStatus,
)


@pytest.mark.parametrize(
    ("vocabulary", "codes"),
    [
        (
            CaseStatus,
            "received reading checking waiting_review waiting_approval approved "
            "rejected sent_back posting posted",
        ),
        (Role, "sender reviewer approver administrator"),
        (DocumentType, "invoice contract amendment delivery_sheet"),
        (CheckOutcome, "pass fail cannot_check"),
        (FieldState, "found missing unclear"),
        (Action, "approve reject send_back pass_to_approver"),
        (Rule, "K1 K2 K3 K4 K5 K6 K7 K8"),
        (RunStatus, "running done model_error reading_error"),
        (
            Reason,
            # K1
            "not_registered inactive_supplier buyers_own_cnpj other_recipient "
            # K2
            "order_not_found order_closed order_cancelled other_supplier "
            "more_than_one_order "
            # K3
            "line_total_differs total_differs negative_value total_not_above_zero "
            # K4
            "quantity_above_allowed item_not_on_order quantity_not_above_zero "
            # K5
            "price_above_contract contract_not_valid_on_date "
            # K6
            "total_above_tolerance "
            # K7
            "same_file same_number "
            # K8
            "due_too_early end_before_start price_not_above_zero negative_term "
            # cannot_check
            "data_missing data_unclear erp_unavailable model_error order_not_valid "
            "no_supplier no_delivery_record no_contract_price contracts_disagree "
            "more_than_one_due_date pages_not_read too_many_items "
            "no_approved_contract",
        ),
    ],
)
def test_codes_are_those_of_the_glossary(vocabulary: type[StrEnum], codes: str) -> None:
    assert [member.value for member in vocabulary] == codes.split()


FINDING: dict[str, Any] = {
    "reason": "total_above_tolerance",
    "expected": {"order_total": "5900.00", "maximum": "6018.00"},
    "found": {"charged": "6195.00"},
    "difference": {"amount": "295.00", "percent": "5.00"},
    "fields": ["total"],
    "passage_id": "00000000-0000-0000-0000-000000000001",
}


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"reason": None, "difference": {}},
        {"expected": {"days": 30}},
        {"contract_term_id": "00000000-0000-0000-0000-000000000002"},
    ],
    ids=["a fail", "a pass", "a count", "with a contract price"],
)
def test_a_finding_is_accepted(changes: dict[str, Any]) -> None:
    Finding.model_validate_json(json.dumps(FINDING | changes))


@pytest.mark.parametrize(
    "changes",
    [
        {"reason": "too_expensive"},
        {"found": {"charged": 6195.0}},
        {"found": {"charged": {"amount": "6195.00"}}},
        {"sentence": "The total is too high"},
    ],
    ids=["unknown reason", "money as a float", "a nested value", "a stored sentence"],
)
def test_a_bad_finding_is_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Finding.model_validate_json(json.dumps(FINDING | changes))


def test_the_allowed_moves_are_exactly_these() -> None:
    moves = {
        (old.value, new.value) for old, ends in ALLOWED_MOVES.items() for new in ends
    }

    assert moves == {
        ("received", "reading"),
        ("reading", "checking"),
        ("reading", "waiting_review"),
        ("checking", "waiting_approval"),
        ("checking", "waiting_review"),
        ("waiting_review", "waiting_approval"),
        ("waiting_review", "rejected"),
        ("waiting_review", "sent_back"),
        ("waiting_approval", "approved"),
        ("waiting_approval", "rejected"),
        ("waiting_approval", "sent_back"),
        ("waiting_approval", "waiting_review"),
        ("approved", "posting"),
        ("posting", "posted"),
    }
    assert set(ALLOWED_MOVES) == set(CaseStatus)


@pytest.mark.parametrize("end", ["rejected", "sent_back", "posted"])
def test_an_end_status_has_no_way_out(end: str) -> None:
    assert not ALLOWED_MOVES[CaseStatus(end)]


def test_only_the_reviewer_and_the_approver_decide_each_in_one_status() -> None:
    assert DECIDES == {
        Role.reviewer: (
            CaseStatus.waiting_review,
            {Action.reject, Action.send_back, Action.pass_to_approver},
        ),
        Role.approver: (
            CaseStatus.waiting_approval,
            {Action.approve, Action.reject, Action.send_back},
        ),
    }


@pytest.mark.parametrize(
    ("document_type", "rules"),
    [
        ("invoice", "K1 K2 K3 K4 K5 K6 K7 K8"),
        ("contract", "K1 K7 K8"),
        ("amendment", "K1 K7 K8"),
        ("delivery_sheet", "K1 K2 K4 K7 K8"),
    ],
)
def test_checks_of_each_document_type(document_type: str, rules: str) -> None:
    assert list(CHECKS[DocumentType(document_type)]) == rules.split()
