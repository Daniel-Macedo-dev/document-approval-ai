"""K3. Arithmetic, from the invoice alone."""

from decimal import ROUND_HALF_UP, Decimal

from app.checks import CheckOutput, Facts
from app.checks.common import (
    CENT,
    Report,
    Values,
    as_decimal,
    line_numbers,
    money,
    read,
)
from app.statuses import Reason, RunStatus

# Added to the lines to give the invoice total, with their signs
ADJUSTMENTS = (("freight", 1), ("other_charges", 1), ("taxes", 1), ("discount", -1))


def check_k3(facts: Facts) -> CheckOutput:
    report = Report(facts, "POL-07")
    reading = facts.reading
    tolerance = facts.limits.get("LINE_ROUNDING_TOLERANCE")
    if tolerance is None:
        report.unknown("2.1", Reason.data_missing, "LINE_ROUNDING_TOLERANCE")
    numbers = line_numbers(reading)
    if not numbers:
        report.unknown("2.1", Reason.data_missing, "lines")

    line_totals: list[Decimal] = []
    for n in numbers:
        names = [f"lines.{n}.{k}" for k in ("quantity", "unit_price", "line_total")]
        quantity, price, total = [_value(report, "2.1", name) for name in names]
        _not_negative(report, names[1], price)
        _not_negative(report, names[2], total)
        if total is not None:
            line_totals.append(total)
        if quantity is None or price is None or total is None or tolerance is None:
            continue
        product = (quantity * price).quantize(CENT, ROUND_HALF_UP)
        if abs(total - product) > tolerance:
            report.add(
                "2.1",
                Reason.line_total_differs,
                names,
                {"line": n, "line_total": money(product)},
                {"line_total": money(total)},
                {"amount": money(abs(total - product))},
            )

    added: Decimal | None = Decimal(0)
    for name, sign in ADJUSTMENTS:
        value, problem = read(reading, name, as_decimal)
        if problem == Reason.data_unclear:  # one that is not shown counts as zero
            report.unknown("2.2", problem, name, [name])
            added = None
        elif value is not None:
            _not_negative(report, name, value)
            if added is not None:
                added += sign * value

    total = _value(report, "2.2", "total")
    if total is not None and total <= 0:
        report.add(
            "2.3", Reason.total_not_above_zero, ["total"], found={"total": money(total)}
        )

    expected: Values = {}
    found: Values = {}
    # The sum is only known when every line was read and has its total
    every_line = numbers and len(line_totals) == len(numbers)
    if reading.status == RunStatus.done and every_line:
        if added is not None and total is not None:
            due = sum(line_totals, added)
            expected = {"total": money(due)}
            found = {"total": money(total)}
            if total != due:
                difference: Values = {"amount": money(abs(total - due))}
                report.add(
                    "2.2",
                    Reason.total_differs,
                    ["total"],
                    expected,
                    found,
                    difference,
                )
    return report.output("2.2", ["total"], expected, found, {"amount": "0.00"})


def _value(report: Report, section: str, name: str) -> Decimal | None:
    """The amount of a needed field, saying why when there is none."""
    value, problem = read(report.facts.reading, name, as_decimal)
    if problem:
        report.unknown(section, problem, name, [name])
    return value


def _not_negative(report: Report, name: str, value: Decimal | None) -> None:
    if value is not None and value < 0:
        report.add("2.3", Reason.negative_value, [name], found={name: money(value)})
