"""K5. Contract price: is each unit price at or below the one in force?"""

import uuid
from datetime import date

from app.checks import CheckOutput, Facts
from app.checks.common import (
    Report,
    Values,
    as_date,
    as_decimal,
    as_number,
    line_numbers,
    money,
    percent,
    read,
)
from app.checks.contracts import contracts_in_force
from app.statuses import Reason

PRICE = "2.1"
NO_PRICE = "2.3"
VALIDITY = "3.2"
# What a pass shows: fields, expected, found, difference and contract term
Shown = tuple[list[str], Values, Values, Values, uuid.UUID]


def check_k5(facts: Facts) -> CheckOutput:
    report = Report(facts, "POL-03")
    if "UNIT_PRICE_TOLERANCE" not in facts.limits:
        report.unknown(PRICE, Reason.data_missing, "UNIT_PRICE_TOLERANCE")
    supplier = facts.supplier if facts.erp_answered else None
    if supplier is None:
        why = Reason.no_supplier if facts.erp_answered else Reason.erp_unavailable
        report.unknown(PRICE, why, "supplier")
    day, problem = read(facts.reading, "issue_date", as_date)
    if problem:
        report.unknown(VALIDITY, problem, "issue_date", ["issue_date"])
    numbers = line_numbers(facts.reading)
    if not numbers:
        report.unknown(PRICE, Reason.data_missing, "lines")

    cnpj = supplier.cnpj if supplier else None
    lines = [_line(report, number, cnpj, day) for number in numbers]
    # A pass shows its first line
    first = next((shown for shown in lines if shown), None)
    return report.output(PRICE, *first) if first else report.output(PRICE)


def _line(
    report: Report, number: int, cnpj: str | None, day: date | None
) -> Shown | None:
    """Judges one line. Returns what to show when it is a pass."""
    facts = report.facts
    item_field, price_field = f"lines.{number}.item", f"lines.{number}.unit_price"
    item, no_item = read(facts.reading, item_field, as_number)
    price, no_price = read(facts.reading, price_field, as_decimal)
    for name, problem in ((item_field, no_item), (price_field, no_price)):
        if problem:
            report.unknown(PRICE, problem, name, [name])
    if cnpj is None or day is None or item is None:
        return None

    contracts = contracts_in_force(facts.contract_terms, cnpj, day, item)
    priced = [contract for contract in contracts if contract.prices]
    accepted = [contract for contract in priced if contract.valid_on(day)]
    found: Values = {} if price is None else {"unit_price": money(price)}
    if priced and not accepted:
        expected: Values = {}
        if len(priced) == 1:  # of several, none is shown
            expected = {
                "contract": priced[0].number,
                "valid_from": priced[0].start.isoformat(),
                "valid_until": str(priced[0].end),
            }
        report.add(
            VALIDITY,
            Reason.contract_not_valid_on_date,
            ["issue_date", item_field],
            expected,
            {"issue_date": day.isoformat(), **found},
        )
        return None
    if price is None:
        return None

    terms = [term for contract in accepted for term in contract.prices]
    if not terms:
        reason = Reason.no_contract_price
        report.unknown(NO_PRICE, reason, "contract price", [item_field])
        return None
    fields = [item_field, price_field]
    if len({term.max_price for term in terms}) > 1:
        reason = Reason.contracts_disagree
        report.unknown(PRICE, reason, "one contract price", fields)
        return None
    tolerance = facts.limits.get("UNIT_PRICE_TOLERANCE")
    if tolerance is None:
        return None

    term = terms[0]  # of the contract that is shown
    assert term.max_price is not None  # a term that prices an item
    above = price - term.max_price
    expected = {"unit_price": money(term.max_price), "contract": accepted[0].number}
    if term.clause is not None:
        expected["clause"] = term.clause
    if term.page is not None:
        expected["page"] = term.page
    difference: Values = {
        "amount": money(above),
        "percent": percent(above, term.max_price),
    }
    if above > tolerance:
        reason = Reason.price_above_contract
        report.add(PRICE, reason, fields, expected, found, difference, term.id)
        return None
    return fields, expected, found, difference, term.id
