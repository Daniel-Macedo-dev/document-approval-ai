"""K6. Total against the order: what is charged on it, inside the tolerance."""

from decimal import ROUND_DOWN, ROUND_HALF_UP

from app.checks import CheckOutput, Facts
from app.checks.common import (
    CENT,
    Report,
    Values,
    as_decimal,
    counted,
    money,
    read,
)
from app.checks.k4 import WAITING, ZERO, _on_order
from app.checks.order import passing_order
from app.statuses import DocumentType, Reason

SECTION = "3.2"
FIELDS = ["total"]


def check_k6(facts: Facts) -> CheckOutput:
    report = Report(facts, "POL-07")
    order = passing_order(facts)
    if order is None:  # K2 is not pass
        why = Reason.order_not_valid if facts.erp_answered else Reason.erp_unavailable
        report.unknown(SECTION, why, "order", FIELDS)
        return report.output(SECTION)
    tolerance = facts.limits.get("TOTAL_TOLERANCE_PERCENT")
    if tolerance is None:
        report.unknown(SECTION, Reason.data_missing, "TOTAL_TOLERANCE_PERCENT", FIELDS)
        return report.output(SECTION)

    total, problem = read(facts.reading, "total", as_decimal)
    others = [
        case.total
        for case in counted(facts, WAITING)
        if _on_order(case, order, DocumentType.invoice)
    ]
    # A total of zero or less adds zero
    charged = sum((max(t, ZERO) for t in (total, *others) if t is not None), ZERO)
    maximum = order.total * (1 + tolerance / 100)
    above = charged - order.total
    expected: Values = {
        "order_total": money(order.total),
        "maximum": money(maximum.quantize(CENT, ROUND_DOWN)),
    }
    found: Values = {"charged": money(charged)}
    difference: Values = {"amount": money(above)}
    if order.total:
        percent = (above * 100 / order.total).quantize(CENT, ROUND_HALF_UP)
        difference["percent"] = f"{percent:f}"

    # A total that is not known can only add, so a known excess is already a fail
    if charged > maximum:
        reason = Reason.total_above_tolerance
        report.add(SECTION, reason, FIELDS, expected, found, difference)
    else:
        if problem:
            report.unknown(SECTION, problem, "total", FIELDS)
        if None in others:
            report.unknown(SECTION, Reason.data_missing, "counted cases", FIELDS)
    return report.output(SECTION, FIELDS, expected, found, difference)
