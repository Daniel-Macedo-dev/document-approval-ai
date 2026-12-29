"""The truth file: one JSON per document with what a correct reading gives."""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.statuses import CHECKS, DocumentType
from app.truth import FIELD_NAMES, TruthFile

SCHEMA = Path(__file__).parents[2] / "docs" / "truth.schema.json"

PARTIES = "number supplier_name supplier_cnpj recipient_cnpj "
CONTRACT = PARTIES + "valid_from valid_until payment_term_days"
CONTRACT_LINE = "item description unit_price clause"
NAMES = {
    "invoice": (
        PARTIES + "issue_date due_date order_number freight other_charges taxes "
        "discount total",
        "item description quantity unit_price line_total",
    ),
    "contract": (CONTRACT, CONTRACT_LINE),
    "amendment": (CONTRACT + " amendment_number", CONTRACT_LINE),
    "delivery_sheet": (
        PARTIES + "order_number delivered_on",
        "item description quantity",
    ),
}
FIELD = {"value": "1.00", "page": 1, "original_text": "1,00"}
COLUMNS = {"item": "A", "description": "B", "quantity": "D", "header_rows": [1, 2]}


def example(**changes: Any) -> dict[str, Any]:
    truth: dict[str, Any] = {
        "type": "contract",
        "fields": {
            "number": {
                "value": "CT031",
                "page": 1,
                "original_text": "CT-031",
            }
        },
        "planted_faults": [],
        "expected_checks": {"K1": "pass", "K7": "pass", "K8": "pass"},
        "expected_route": "waiting_approval",
    }
    return truth | changes


def truth_of(document_type: str, **changes: Any) -> str:
    """A consistent truth file of a type, as JSON."""
    checks = dict.fromkeys(CHECKS[DocumentType(document_type)], "pass")
    truth = example(type=document_type, fields={}, expected_checks=checks)
    return json.dumps(truth | changes)


def test_the_committed_schema_is_that_of_the_model() -> None:
    assert json.loads(SCHEMA.read_text(encoding="utf-8")) == (
        TruthFile.model_json_schema()
    )


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {
            "expected_checks": {"K1": "pass", "K7": "fail", "K8": "pass"},
            "expected_route": "waiting_review",
            "planted_faults": ["duplicate"],
        },
        {
            "expected_checks": {"K1": "cannot_check", "K7": "pass", "K8": "pass"},
            "expected_route": "waiting_review",
        },
    ],
    ids=["consistent", "one fail", "one cannot_check"],
)
def test_a_good_truth_file_is_accepted(changes: dict[str, Any]) -> None:
    TruthFile.model_validate_json(json.dumps(example(**changes)))


@pytest.mark.parametrize(
    "changes",
    [
        {"expected_checks": {"K1": "pass", "K7": "pass"}},
        {"expected_checks": {"K1": "pass", "K2": "pass", "K7": "pass", "K8": "pass"}},
        {"expected_checks": {"K1": "pass", "K7": "maybe", "K8": "pass"}},
        {"expected_checks": {"K1": "pass", "K7": "fail", "K8": "pass"}},
        {"expected_route": "waiting_review"},
        {"expected_route": "approved"},
        {"type": "receipt"},
        {"comment": "extra key"},
        {"fields": {"number": FIELD | {"page": 0}}},
        {"fields": {"number": FIELD | {"value": 1.0}}},
        {"fields": {"number": FIELD | {"box": []}}},
    ],
    ids=[
        "a check is absent",
        "a check that does not apply",
        "unknown outcome",
        "approval route with a fail",
        "review route with every pass",
        "a route that is not one",
        "unknown type",
        "extra key",
        "page zero",
        "value that is not text",
        "extra key in a field",
    ],
)
def test_a_bad_truth_file_is_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        TruthFile.model_validate_json(json.dumps(example(**changes)))


@pytest.mark.parametrize("document_type", NAMES)
def test_the_field_names_of_each_type_are_these(document_type: str) -> None:
    header, lines = FIELD_NAMES[DocumentType(document_type)]

    assert [list(header), list(lines)] == [
        names.split() for names in NAMES[document_type]
    ]


@pytest.mark.parametrize("document_type", NAMES)
def test_every_field_name_of_a_type_is_accepted(document_type: str) -> None:
    header, lines = (names.split() for names in NAMES[document_type])
    names = header + [f"lines.{n}.{name}" for n in (1, 12) for name in lines]
    names += [f"{name}.2" for name in ("order_number", "due_date") if name in header]

    TruthFile.model_validate_json(
        truth_of(document_type, fields=dict.fromkeys(names, FIELD))
    )


@pytest.mark.parametrize(
    ("document_type", "name"),
    [
        ("invoice", "contract_number"),
        ("invoice", "item"),
        ("invoice", "total.2"),
        ("invoice", "order_number.3"),
        ("invoice", "lines.0.item"),
        ("invoice", "lines.01.item"),
        ("invoice", "lines.1.clause"),
        ("invoice", "lines.1.total"),
        ("contract", "total"),
        ("contract", "amendment_number"),
        ("contract", "order_number.2"),
        ("amendment", "due_date.2"),
        ("delivery_sheet", "due_date.2"),
    ],
)
def test_an_unknown_field_name_is_refused(document_type: str, name: str) -> None:
    with pytest.raises(ValidationError, match="not a field"):
        TruthFile.model_validate_json(truth_of(document_type, fields={name: FIELD}))


def test_a_sheet_says_its_cells_and_columns() -> None:
    fields = {"lines.1.quantity": FIELD | {"cell": "D7"}}

    TruthFile.model_validate_json(
        truth_of("delivery_sheet", fields=fields, columns=COLUMNS)
    )


@pytest.mark.parametrize("column", ["item", "description", "quantity"])
def test_a_sheet_may_lack_a_column(column: str) -> None:
    TruthFile.model_validate_json(
        truth_of("delivery_sheet", columns=COLUMNS | {column: None})
    )


@pytest.mark.parametrize(
    "changes",
    [{"columns": COLUMNS}, {"fields": {"number": FIELD | {"cell": "D7"}}}],
    ids=["columns", "cell"],
)
@pytest.mark.parametrize("document_type", ["invoice", "contract", "amendment"])
def test_only_a_sheet_has_cells_and_columns(
    document_type: str, changes: dict[str, Any]
) -> None:
    with pytest.raises(ValidationError, match="only a delivery_sheet"):
        TruthFile.model_validate_json(truth_of(document_type, **changes))


@pytest.mark.parametrize(
    "changes",
    [
        {"columns": {"item": "A", "description": "B", "quantity": "D"}},
        {"columns": COLUMNS | {"price": "E"}},
        {"columns": COLUMNS | {"item": "1"}},
        {"columns": COLUMNS | {"header_rows": []}},
        {"columns": COLUMNS | {"header_rows": [0]}},
        {"columns": COLUMNS | dict.fromkeys(["item", "description", "quantity"])},
        {"fields": {"number": FIELD | {"cell": "7D"}}},
    ],
    ids=[
        "no header rows",
        "a fourth column",
        "a column that is not a letter",
        "no header row",
        "row zero",
        "no column at all",
        "a cell that is not one",
    ],
)
def test_a_bad_sheet_position_is_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        TruthFile.model_validate_json(truth_of("delivery_sheet", **changes))
