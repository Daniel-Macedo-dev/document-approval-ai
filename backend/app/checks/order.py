"""The rule of K2 "pass", which K4 (and K6) need."""

from app.checks import Facts, Order
from app.checks.common import as_cnpj, as_number, read
from app.statuses import Reason, RunStatus


def passing_order(facts: Facts) -> Order | None:
    """The order of the document when K2 is pass, else None.

    Exactly one order number, found in the ERP, open, of the supplier of the case.
    """
    order, supplier = facts.order, facts.supplier
    if facts.reading.status != RunStatus.done or not facts.erp_answered:
        return None
    if order is None or supplier is None or order.status != "open":
        return None
    reads = [
        read(facts.reading, name, as_number)
        for name in ("order_number", "order_number.2")
    ]
    if any(problem == Reason.data_unclear for _, problem in reads):
        return None
    if {number for number, _ in reads if number} != {as_number(order.number)}:
        return None
    cnpj = as_cnpj(order.supplier)
    return order if cnpj and cnpj == as_cnpj(supplier.cnpj) else None
