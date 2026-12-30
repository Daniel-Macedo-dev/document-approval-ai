"""K2. Order: the order named in the document is open and is the supplier's."""

from app.checks import CheckOutput, Facts, Order
from app.checks.common import Report, Values, as_cnpj, as_number, printed, read
from app.checks.order import passing_order
from app.statuses import Reason

SECTION = "2.2"
FIELDS = ("order_number", "order_number.2")


def check_k2(facts: Facts) -> CheckOutput:
    report = Report(facts, "POL-02")
    expected: Values = {"order": "open"}
    if facts.supplier:
        expected["supplier_cnpj"] = facts.supplier.cnpj
    found: Values = {
        name.replace(".", "_"): value
        for name in FIELDS
        if (value := printed(facts.reading, name))
    }
    # The order was looked up by order_number: never judge with another one
    number, _ = read(facts.reading, "order_number", as_number)
    order = facts.order
    if order and number != as_number(order.number):
        order = None
    if order and facts.erp_answered:
        found |= {"supplier_cnpj": order.supplier, "status": order.status}
    if passing_order(facts) is None:
        _explain(report, order, expected, found)
    return report.output(SECTION, ["order_number"], expected, found)


def _explain(
    report: Report, order: Order | None, expected: Values, found: Values
) -> None:
    """Why K2 is not pass."""
    facts = report.facts
    reads = {name: read(facts.reading, name, as_number) for name in FIELDS}

    def fail(reason: Reason, fields: tuple[str, ...] = FIELDS[:1]) -> None:
        report.add(SECTION, reason, fields, expected, found)

    def unknown(reason: Reason, data: str) -> None:
        report.unknown(SECTION, reason, data, ["order_number"])

    # Two numbers are known also when the reading failed or the ERP is off
    if len({number for number, _ in reads.values() if number}) > 1:
        report.add("2.1", Reason.more_than_one_order, FIELDS, expected, found)
        return
    unclear = [name for name, (_, why) in reads.items() if why == Reason.data_unclear]
    if unclear:
        report.unknown(SECTION, Reason.data_unclear, "order_number", unclear)
    number = reads["order_number"][0]
    if not number and not unclear:
        unknown(Reason.data_missing, "order_number")
    if not facts.erp_answered:
        unknown(Reason.erp_unavailable, "order")
    elif not number:  # the ERP was not asked for any order
        return
    elif facts.order is None:
        fail(Reason.order_not_found)
    elif order is None:  # what was looked up is not the order read
        unknown(Reason.data_missing, "order")
    elif order.status != "open":
        fail(Reason(f"order_{order.status}"))
    elif facts.supplier is None:
        unknown(Reason.no_supplier, "supplier")
    elif not (cnpj := as_cnpj(order.supplier)) or cnpj != as_cnpj(facts.supplier.cnpj):
        fail(Reason.other_supplier)
