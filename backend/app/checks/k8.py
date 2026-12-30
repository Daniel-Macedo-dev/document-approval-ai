"""K8: was all read, is the due date allowed, can a contract be applied?"""

import re
from datetime import date, timedelta

from app.checks import CheckOutput, Facts, SupplierFacts
from app.checks.common import (
    Report,
    Values,
    as_amendment_number,
    as_date,
    as_decimal,
    as_number,
    fits_price_column,
    line_numbers,
    money,
    printed,
    read,
)
from app.checks.contracts import Contract, contracts_in_force
from app.statuses import DocumentType, Reason, RunStatus

# Sections of POL-05
DATE = "2.2"
READING = "3.1"
# Sections of POL-03
VALUES = "3.3"
AMENDMENT = "4.3"
CHANGES = ("valid_until", "payment_term_days")  # of an amendment, besides prices
# What a pass shows: fields, expected and found
Shown = tuple[list[str], Values, Values]


def check_k8(facts: Facts) -> CheckOutput:
    report = Report(facts, "POL-05")
    _reading(report)
    section = READING
    shown: Shown | None = None
    if facts.type == DocumentType.invoice:
        section, shown = DATE, _due_date(report)
    elif facts.type == DocumentType.delivery_sheet:
        pages: Values = {"pages": facts.reading.pages_received}
        shown = [], pages, {"pages_read": facts.reading.pages_read}
    else:
        shown = _contract(report)
    return report.output(section, *shown) if shown else report.output(section)


def _reading(report: Report) -> None:
    """All pages read, and no more items than the limit."""
    facts = report.facts
    received, done = facts.reading.pages_received, facts.reading.pages_read
    if received < 1:
        report.unknown(READING, Reason.data_missing, "pages")
    elif done != received:
        report.add(
            READING,
            Reason.pages_not_read,
            expected={"pages": received},
            found={"missing": "pages", "pages_read": done},
        )
    limit = facts.limits.get("MAX_ITEMS_PER_DOCUMENT")
    items = len(line_numbers(facts.reading))
    if limit is None:
        report.unknown(READING, Reason.data_missing, "MAX_ITEMS_PER_DOCUMENT")
    elif items > limit:
        report.add(
            READING,
            Reason.too_many_items,
            expected={"max_items": int(limit)},
            found={"missing": "complete reading", "items": items},
        )


def _due_date(report: Report) -> Shown | None:
    """The due date against the contract's. Returns what to show on a pass."""
    facts = report.facts
    before = len(report.findings)
    issued, no_issued = read(facts.reading, "issue_date", as_date)
    due, no_due = read(facts.reading, "due_date", as_date)
    for name, problem in (("issue_date", no_issued), ("due_date", no_due)):
        if problem:
            report.unknown(DATE, problem, name, [name])
    second, no_second = read(facts.reading, "due_date.2", as_date)
    both = ["due_date", "due_date.2"]
    if second:
        reason = Reason.more_than_one_due_date
        report.unknown(DATE, reason, "one due date", both)
    elif no_second == Reason.data_unclear:
        report.unknown(DATE, no_second, "due_date.2", both)
    term = _term(report, issued)
    tolerance = facts.limits.get("DUE_DATE_EARLY_TOLERANCE")
    if tolerance is None:
        report.unknown(DATE, Reason.data_missing, "DUE_DATE_EARLY_TOLERANCE")

    if len(report.findings) > before:
        return None
    assert issued and due and term is not None and tolerance is not None
    try:
        contract_due = issued + timedelta(days=term)
    except OverflowError:  # past the last date there is
        report.unknown(DATE, Reason.data_unclear, "contract due date", ["issue_date"])
        return None
    early = (contract_due - due).days
    fields = ["issue_date", "due_date"]
    pages = facts.reading.pages_received
    expected: Values = {"due_date": contract_due.isoformat(), "pages": pages}
    found: Values = {
        "due_date": due.isoformat(),
        "pages_read": facts.reading.pages_read,
    }
    if early > tolerance:
        reason = Reason.due_too_early
        report.add(DATE, reason, fields, expected, found, {"days": early})
        return None
    return fields, expected, found


def _term(report: Report, issued: date | None) -> int | None:
    """The one payment term of the contracts K5 accepts for the items."""
    facts = report.facts
    supplier = _supplier(report, DATE)
    numbers = line_numbers(facts.reading)
    if not numbers:
        report.unknown(DATE, Reason.data_missing, "lines")

    terms: set[int | None] = set()
    for number in numbers:
        name = f"lines.{number}.item"
        item, problem = read(facts.reading, name, as_number)
        if problem:
            report.unknown(DATE, problem, name, [name])
        elif supplier and issued:
            contracts = contracts_in_force(
                facts.contract_terms, supplier.cnpj, issued, item
            )
            accepted = [c for c in contracts if c.prices and c.valid_on(issued)]
            if not accepted:
                reason = Reason.no_contract_price
                report.unknown(DATE, reason, "accepted contract", [name])
            terms.update(contract.payment_term_days for contract in accepted)
    if None in terms:
        report.unknown(DATE, Reason.data_missing, "payment_term_days")
    if len(terms - {None}) > 1:
        report.unknown(DATE, Reason.contracts_disagree, "one payment term")
    return terms.pop() if len(terms) == 1 else None


def _supplier(
    report: Report, section: str, policy: str | None = None
) -> SupplierFacts | None:
    """The supplier of the case, or a finding that says why there is none."""
    facts = report.facts
    if facts.erp_answered and facts.supplier:
        return facts.supplier
    why = Reason.no_supplier if facts.erp_answered else Reason.erp_unavailable
    report.unknown(section, why, "supplier", policy=policy)
    return None


def _whole(text: str, sign: str = "") -> int | None:
    """At most 6 digits: a longer number of days is not real."""
    return int(text) if re.fullmatch(sign + r"[0-9]{1,6}", text.strip()) else None


def _days(text: str) -> int | None:
    return _whole(text, sign="-?")


def _contract(report: Report) -> Shown:
    """Fields and values of a contract or an amendment."""
    facts, reading = report.facts, report.facts.reading
    amendment = facts.type == DocumentType.amendment
    number, no_number = read(reading, "number", as_number)
    start, no_start = read(reading, "valid_from", as_date)
    end, no_end = read(reading, "valid_until", as_date)
    term, no_term = read(reading, "payment_term_days", _days)
    header = [("number", no_number), ("valid_from", no_start)]
    if amendment:
        _, problem = read(reading, "amendment_number", as_amendment_number)
        header.append(("amendment_number", problem))
    for name, problem in [*header, *zip(CHANGES, (no_end, no_term), strict=True)]:
        # An amendment states an end or a term only when it changes it
        unchanged = amendment and name in CHANGES and problem == Reason.data_missing
        if problem and not unchanged:
            report.unknown(READING, problem, name, [name])

    numbers = line_numbers(reading)
    for n in numbers:
        _line(report, n)
    if not numbers:
        if not amendment:
            report.unknown(READING, Reason.data_missing, "lines")
        elif no_end == no_term == Reason.data_missing:
            report.unknown(READING, Reason.data_missing, "a change", CHANGES)
    if term is not None and term < 0:
        report.add(
            VALUES,
            Reason.negative_term,
            ["payment_term_days"],
            found={"payment_term_days": term},
            policy="POL-03",
        )

    last = end
    if amendment:
        approved = _approved(report, number, start)
        # A new end that was not read is not the same as no new end
        cut = any(f.reason == Reason.too_many_items for f in report.findings)
        all_read = 0 < reading.pages_received == reading.pages_read and not cut
        unchanged = no_end == Reason.data_missing and reading.status == RunStatus.done
        if all_read and unchanged and approved and start:
            last = approved.end
            if last is None:
                reason = Reason.data_missing
                report.unknown(VALUES, reason, "valid_until", policy="POL-03")
    if start and last and last < start:
        report.add(
            VALUES,
            Reason.end_before_start,
            ["valid_from"] if no_end else ["valid_from", "valid_until"],
            {"valid_from": start.isoformat()},
            {"valid_until": last.isoformat()},
            policy="POL-03",
        )

    expected: Values = {"pages": reading.pages_received}
    if amendment:
        expected["contract"] = printed(reading, "number")
    found: Values = {"pages_read": reading.pages_read, "items": len(numbers)}
    if start:
        found["valid_from"] = start.isoformat()
    if end:
        found["valid_until"] = end.isoformat()
    if term is not None:
        found["payment_term_days"] = term
    fields = [name for name in ("valid_from", *CHANGES) if name in found]
    return fields, expected, found


def _line(report: Report, number: int) -> None:
    """An item code, and a unit price above zero that the price table holds exactly.

    A price that the table cannot hold is a cannot_check, so no approval changes it.
    """
    reading = report.facts.reading
    item_field, price_field = f"lines.{number}.item", f"lines.{number}.unit_price"
    _, no_item = read(reading, item_field, as_number)
    price, no_price = read(reading, price_field, as_decimal)
    for name, problem in ((item_field, no_item), (price_field, no_price)):
        if problem:
            report.unknown(READING, problem, name, [name])
    if price is None or (price > 0 and fits_price_column(price)):
        return
    page = next(f.page for f in reading.fields if f.name == price_field)
    where: Values = {} if page is None else {"page": page}
    if price <= 0:
        reason = Reason.price_not_above_zero
        found: Values = {"unit_price": money(price), **where}
    else:
        reason = Reason.data_unclear
        value = printed(reading, price_field)
        found = {"missing": price_field, "unit_price": value, **where}
    report.add(VALUES, reason, [price_field], found=found, policy="POL-03")


def _approved(
    report: Report, number: str | None, start: date | None
) -> Contract | None:
    """The approved contract that an amendment changes, as in force on its start."""
    facts = report.facts
    supplier = _supplier(report, AMENDMENT, policy="POL-03")
    if supplier is None or number is None:
        return None
    # Without a start, the originals are still listed
    contracts = contracts_in_force(
        facts.contract_terms, supplier.cnpj, start or date.min
    )
    approved = next((c for c in contracts if as_number(c.number) == number), None)
    if approved is None:
        report.add(
            AMENDMENT,
            Reason.no_approved_contract,
            ["number"],
            expected={"contract": printed(facts.reading, "number")},
            found={"missing": "approved contract"},
            policy="POL-03",
        )
    return approved
