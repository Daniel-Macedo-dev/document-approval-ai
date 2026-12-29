"""K1. Supplier."""

from app.checks import CheckOutput, Facts, SupplierFacts
from app.checks.common import Report, Values, as_cnpj, read
from app.checks.supplier import as_name
from app.statuses import DocumentType, Reason

EXPECTED: Values = {"supplier": "active"}


def check_k1(facts: Facts) -> CheckOutput:
    report = Report(facts, "POL-01")
    buyer = as_cnpj(facts.buyer_cnpj)
    if buyer is None:
        report.unknown("3.1", Reason.data_missing, "buyer_cnpj")
    identified_by = _supplier(report, buyer)
    recipient = _recipient(report, buyer)
    shown = _record(facts.supplier) if facts.supplier else None
    return report.output("2.1", [identified_by, *recipient], EXPECTED, shown)


def _supplier(report: Report, buyer: str | None) -> str:
    """Judges the supplier. Returns the field that identifies it."""
    facts, field, section = report.facts, "supplier_cnpj", "2.2"
    cnpj, problem = read(facts.reading, field, as_cnpj)
    name = None
    if cnpj and cnpj == buyer:
        report.add("2.4", Reason.buyers_own_cnpj, [field], EXPECTED, {field: cnpj})
        return field
    if problem == Reason.data_missing and facts.type == DocumentType.delivery_sheet:
        field, section = "supplier_name", "2.3"
        name, problem = read(facts.reading, field, as_name)
    if problem:
        report.unknown(section, problem, field, [field])
        return field
    if not facts.erp_answered:
        report.unknown(section, Reason.erp_unavailable, "supplier list", [field])
        return field

    # The supplier given must be the one of the document: never pass on a mismatch
    supplier = facts.supplier
    if supplier is None and cnpj:
        report.add("2.1", Reason.not_registered, [field], EXPECTED, {field: cnpj})
    elif supplier is None or not (
        as_cnpj(supplier.cnpj) == cnpj if cnpj else as_name(supplier.name) == name
    ):
        report.unknown(section, Reason.no_supplier, "supplier", [field])
    elif buyer and as_cnpj(supplier.cnpj) == buyer:
        report.add("2.4", Reason.buyers_own_cnpj, [field], EXPECTED, _record(supplier))
    elif not supplier.active:
        report.add(
            "2.1", Reason.inactive_supplier, [field], EXPECTED, _record(supplier)
        )
    return field


def _recipient(report: Report, buyer: str | None) -> list[str]:
    """Judges the recipient. Returns its field, unless the sheet shows none."""
    facts, field = report.facts, "recipient_cnpj"
    cnpj, problem = read(facts.reading, field, as_cnpj)
    if problem == Reason.data_missing and facts.type == DocumentType.delivery_sheet:
        return []
    if problem:
        report.unknown("3.1", problem, field, [field])
    elif buyer and cnpj != buyer:
        report.add(
            "3.1", Reason.other_recipient, [field], {field: buyer}, {field: str(cnpj)}
        )
    return [field]


def _record(supplier: SupplierFacts) -> Values:
    return {
        "supplier_cnpj": supplier.cnpj,
        "supplier_name": supplier.name,
        "status": "active" if supplier.active else "inactive",
    }
