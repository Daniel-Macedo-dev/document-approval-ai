"""Where the checks of the product send a document, from its saved reading.

The only thing taken from the truth file of the document itself to send it is its
type. The cases before it come from their truth files, and the ERP answers from
data/reference. To name the checks that stop a wrong value, the value of that one
field is also taken from it. A document is named as in arrival.json,
`<folder>/<name>`.
"""

import asyncio
import importlib
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

from app.checks import CheckOutput, ContractTerm, Facts
from app.checks.supplier import as_name
from app.core.config import settings
from app.flow import erp
from app.flow.facts import _order, _payables, _supplier
from app.flow.store import run_checks
from app.reading import Reading
from app.schemas.cases import ReadField
from app.statuses import (
    CHECKS,
    CheckOutcome,
    DocumentType,
    FieldState,
    Rule,
    RunStatus,
)

# The labelled documents of the tests. Imported by name, so that the type check of
# this folder does not follow into the tests
sys.path.insert(0, str(Path(__file__).parents[1] / "backend"))
labelled = importlib.import_module("tests.checks.labelled")
dataset = importlib.import_module("tests.data.dataset")


def _number(text: str) -> str:
    """As the ERP server compares numbers."""
    return "".join(char for char in text if char.isalnum()).upper().lstrip("0")


def _posted(entry: str, cnpj: str, number: str) -> list[dict[str, Any]]:
    """The payables of this supplier and number, from the invoices posted before."""
    payables: list[dict[str, Any]] = []
    for position, row in enumerate(dataset.load("reference/arrival.json")):
        other = row["document"]
        if other == entry:
            break
        posted = row["status_when_next_arrives"] == "posted"
        if not (posted and other.startswith("invoices/")):
            continue
        theirs = labelled.values(other)
        if theirs.get("supplier_cnpj") != cnpj:
            continue
        if _number(theirs.get("number", "")) != _number(number):
            continue
        due = date.fromisoformat(theirs["due_date"])
        due += timedelta(days={5: 2, 6: 1}.get(due.weekday(), 0))  # paid on Monday
        payables.append(
            {
                "payable_id": position + 1,
                "supplier_cnpj": cnpj,
                "invoice_number": theirs["number"],
                "order_number": theirs.get("order_number"),
                "amount": theirs["total"],
                "payment_date": due,
            }
        )
    return payables


def _erp(entry: str, tool: str, asked: dict[str, str]) -> Any:
    """What the ERP server would answer about a document."""
    if tool == "get_supplier":  # by name only for a sheet that shows no CNPJ
        suppliers = dataset.reference("suppliers")
        if "cnpj" in asked:
            found = [row for row in suppliers if row["cnpj"] == asked["cnpj"]]
        else:
            name = as_name(asked["name"])
            found = [row for row in suppliers if as_name(row["name"]) == name]
        if len(found) != 1:
            return None
        return found[0] | {"active": found[0]["status"] == "active"}
    if tool == "list_payables":
        return _posted(entry, asked["supplier_cnpj"], asked["invoice_number"])
    wanted = _number(asked["order_number"])
    if tool == "get_receipts":
        receipts = dataset.reference("receipts")
        return [row for row in receipts if _number(row["order_number"]) == wanted]
    if tool != "get_order":
        raise LookupError(tool)
    orders = dataset.reference("purchase_orders")
    found = [row for row in orders if _number(row["number"]) == wanted]
    if len(found) != 1:
        return None
    return found[0] | {"lines": labelled.lines_of("order_lines", found[0]["number"])}


def facts(entry: str, reading: Reading, columns_confirmed: bool = True) -> Facts:
    """The facts of the case, as app.flow.facts.gather gathers them."""
    # Kept from these: the type, the file, the earlier cases, the limits and the
    # passages. All that the product takes from the reading is replaced below
    base: Facts = labelled.facts(entry)
    if base.type == DocumentType.delivery_sheet and not columns_confirmed:
        # No line of an unconfirmed sheet reaches a check
        above = [f for f in reading.fields if not f.name.startswith("lines.")]
        reading = reading.model_copy(update={"fields": above})

    async def answer(tool: str, /, **asked: Any) -> Any:
        return _erp(entry, tool, asked)

    async def gather() -> Facts:
        supplier = await _supplier(reading, base.type)
        order, receipts = await _order(reading)
        payables = []
        if supplier and base.type == DocumentType.invoice:
            payables = await _payables(reading, supplier.cnpj)
        cnpj = supplier.cnpj if supplier else ""
        terms = [
            ContractTerm(
                id=labelled.case_id(str(row)), case_id=labelled.case_id(str(row)), **row
            )
            for row in dataset.reference("contract_terms")
            if row["supplier_cnpj"] == cnpj
        ]
        return base.model_copy(
            update={
                "buyer_cnpj": settings.BUYER_CNPJ,
                "reading": reading,
                "columns_confirmed": columns_confirmed,
                "supplier": supplier,
                "order": order,
                "receipts": receipts,
                "payables": payables,
                "contract_terms": terms,
            }
        )

    with patch.object(erp, "call", answer):
        return asyncio.run(gather())


def run(
    entry: str, reading: Reading, columns_confirmed: bool = True
) -> dict[Rule, CheckOutput]:
    return run_checks(facts(entry, reading, columns_confirmed))


def held(
    kind: DocumentType, reading: Reading, outputs: dict[Rule, CheckOutput]
) -> list[str]:
    """Why a person gets it, by the rule of record_checks; empty when consistent."""
    if reading.status != RunStatus.done:
        return [str(reading.status)]
    return [
        str(rule)
        for rule in CHECKS[kind]
        if rule not in outputs or outputs[rule].result != CheckOutcome.pass_
    ]


def _objections(output: CheckOutput) -> Counter[str]:
    return Counter(str(f.reason) for f in output.findings if f.reason is not None)


def stopped_by(
    entry: str,
    reading: Reading,
    outputs: dict[Rule, CheckOutput],
    field: str,
    truth: tuple[str, int] | None,  # value and page; None when it has no such field
    columns_confirmed: bool = True,
) -> str:
    """The checks not passed that lose an objection when this field is corrected."""
    fields = [f for f in reading.fields if f.name != field]
    if truth:
        value, page = truth
        empty = ReadField(
            name=field,
            value=None,
            original_text=None,
            state=FieldState.missing,
            page=None,
            boxes=None,
            cell=None,
        )
        read = next((f for f in reading.fields if f.name == field), empty)
        right = {"value": value, "original_text": value, "page": page}
        fields.append(read.model_copy(update=right | {"state": FieldState.found}))
    changed = reading.model_copy(update={"fields": fields})
    corrected = run(entry, changed, columns_confirmed)
    stops = [
        str(rule)
        for rule, output in outputs.items()
        if output.result != CheckOutcome.pass_
        and _objections(output) - _objections(corrected[rule])
    ]
    return ", ".join(stops) or "none"
