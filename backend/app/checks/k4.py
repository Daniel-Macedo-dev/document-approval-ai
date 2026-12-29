"""K4. Quantity, against what was ordered and, on an invoice, delivered."""

from collections.abc import Iterable
from decimal import Decimal

from app.checks import CheckOutput, Facts, Order, OtherCase
from app.checks.common import (
    Report,
    Values,
    as_cnpj,
    as_decimal,
    as_number,
    counted,
    line_numbers,
    printed,
    read,
    units,
)
from app.checks.order import passing_order
from app.statuses import CaseStatus, DocumentType, Reason

WAITING = frozenset({CaseStatus.waiting_approval, CaseStatus.waiting_review})
ZERO = Decimal(0)


def check_k4(facts: Facts) -> CheckOutput:
    report = Report(facts, "POL-04")
    reading = facts.reading
    invoice = facts.type == DocumentType.invoice
    section = "2.1" if invoice else "3.2"
    # The lines of this document by item: line number and quantity
    items: dict[str, list[tuple[int, Decimal | None]]] = {}
    unread: list[tuple[str, Reason]] = []
    numbers = line_numbers(reading)
    for n in numbers:
        item, no_item = read(reading, f"lines.{n}.item", as_number)
        quantity, no_quantity = read(reading, f"lines.{n}.quantity", as_decimal)
        if quantity is not None and quantity <= 0:  # line by line, before adding
            report.add(
                "2.4",
                Reason.quantity_not_above_zero,
                [f"lines.{n}.quantity"],
                found={"line": n, "quantity": units(quantity)},
            )
        for name, problem in (("item", no_item), ("quantity", no_quantity)):
            if problem:
                unread.append((f"lines.{n}.{name}", problem))
        if item is not None:
            items.setdefault(item, []).append((n, quantity))
    if not numbers:
        report.unknown(section, Reason.data_missing, "lines")

    order = passing_order(facts)
    if order is None:  # K2 is not pass: nothing else can be judged
        why = Reason.order_not_valid if facts.erp_answered else Reason.erp_unavailable
        report.unknown(section, why, "order", ["order_number"])
        return report.output(section)

    for name, problem in unread:
        report.unknown(section, problem, name, [name])
    tolerance = facts.limits.get("QUANTITY_TOLERANCE")
    if tolerance is None:
        report.unknown(section, Reason.data_missing, "QUANTITY_TOLERANCE")
    earlier = [c for c in counted(facts, WAITING) if _on_order(c, order, facts.type)]
    sheets = [
        case
        for case in counted(facts, ())
        if invoice
        and case.status == CaseStatus.approved
        and _on_order(case, order, DocumentType.delivery_sheet)
    ]
    if any(_may_hide(case) for case in [*earlier, *sheets]):
        report.unknown(section, Reason.data_unclear, "counted cases")

    passed: tuple[Values, Values] = ({}, {})
    for key, own in items.items():
        item = printed(reading, f"lines.{own[0][0]}.item")
        fields = [f"lines.{n}.{k}" for n, _ in own for k in ("item", "quantity")]
        this = _added(quantity for _, quantity in own if quantity is not None)
        lines = [ln.quantity for ln in order.lines if as_number(ln.item) == key]
        if not lines:
            report.add(
                section if invoice else "3.3",
                Reason.item_not_on_order,
                fields,
                {"item": item, "ordered": "0"},
                {"item": item},
            )
            continue
        ordered = sum(lines, ZERO)
        already = _added(_quantities(earlier, key))
        total = this + already
        expected: Values = {
            "item": item,
            "ordered": units(ordered),
            "already_counted": units(already),
        }
        bound, recorded, hidden = ordered, True, False
        if invoice:
            received = [r.quantity for r in facts.receipts if as_number(r.item) == key]
            approved = _quantities(sheets, key)
            recorded = bool(received or approved)
            # With a quantity unknown on a sheet, more may have been delivered
            hidden = any(_may_hide(case, key) for case in sheets)
            if recorded and not hidden:
                delivered = max(sum(received, ZERO), _added(approved))
                bound = min(ordered, delivered)
                expected["delivered"] = units(delivered)
        expected["up_to"] = units(bound)
        found: Values = {"item": item, "quantity": units(this), "sum": units(total)}
        passed = expected, found
        if tolerance is not None and total > bound + tolerance:
            difference: Values = {"units": units(total - bound)}
            reason = Reason.quantity_above_allowed
            report.add(section, reason, fields, expected, found, difference)
        elif not recorded and not hidden:
            data = f"delivery of {item}"
            report.unknown(section, Reason.no_delivery_record, data, fields)

    if len(items) != 1:  # the numbers of different items are not shown together
        summary: Values = {"items": len(items)}
        passed = summary, summary
    return report.output(section, [f"lines.{n}.quantity" for n in numbers], *passed)


def _on_order(case: OtherCase, order: Order, type: DocumentType) -> bool:
    """A case of this type that names the order, of the order's supplier."""
    return (
        case.type == type
        and as_cnpj(case.supplier_cnpj or "") == as_cnpj(order.supplier)
        and as_number(order.number) in map(as_number, case.order_numbers)
    )


def _may_hide(case: OtherCase, item: str | None = None) -> bool:
    """Could the case hold a quantity that is not known (of this item)?"""
    return not case.lines or any(
        (key is None or line.quantity is None) and (item is None or key in (None, item))
        for line in case.lines
        for key in [as_number(line.item or "")]
    )


def _quantities(cases: list[OtherCase], item: str) -> list[Decimal]:
    return [
        line.quantity
        for case in cases
        for line in case.lines
        if line.quantity is not None and as_number(line.item or "") == item
    ]


def _added(quantities: Iterable[Decimal]) -> Decimal:
    """A quantity of zero or less adds zero."""
    return sum((max(quantity, ZERO) for quantity in quantities), ZERO)
