"""K7. Duplicate, by file and by number."""

import re

from app.checks import CheckOutput, Facts, OtherCase
from app.checks.common import (
    Report,
    Values,
    as_cnpj,
    as_number,
    counted,
    money,
    printed,
    read,
)
from app.statuses import CaseStatus, DocumentType, Reason

NONE_EARLIER: Values = {"earlier_documents": 0}


def check_k7(facts: Facts) -> CheckOutput:
    report = Report(facts, "POL-06")
    reading, invoice = facts.reading, facts.type == DocumentType.invoice
    amended = facts.type == DocumentType.amendment
    # Every one counts by file; by number too, unless it was sent back
    earlier = counted(facts, frozenset(CaseStatus))
    resent = next((c for c in earlier if c.fingerprint == facts.fingerprint), None)
    if resent:
        section = "3.1" if resent.status == CaseStatus.sent_back else "2.1"
        report.add(section, Reason.same_file, (), NONE_EARLIER, _shown(resent))

    fields = ["number", "amendment_number"] if amended else ["number"]
    number, problem = read(reading, "number", as_number)
    if problem:
        report.unknown("2.2", problem, "number", ["number"])
    amendment = None
    if amended:
        amendment, problem = read(reading, "amendment_number", _amendment)
        if problem:
            report.unknown("2.2", problem, fields[1], fields[1:])
    cnpj = as_cnpj(facts.supplier.cnpj) if facts.supplier else None
    if not facts.erp_answered and (invoice or not cnpj):
        report.unknown("2.2", Reason.erp_unavailable, "erp")
    elif not cnpj:
        report.unknown("2.2", Reason.no_supplier, "supplier")

    if number and cnpj:
        twin = next(
            (
                case
                for case in earlier
                if case.status != CaseStatus.sent_back
                and case.type == facts.type
                and as_cnpj(case.supplier_cnpj or "") == cnpj
                and as_number(case.number or "") == number
                # A missing amendment number is never read as 0
                and (
                    not amended
                    or (amendment is not None and case.amendment_number == amendment)
                )
            ),
            None,
        )
        if twin:
            section = "3.2" if twin.status == CaseStatus.rejected else "2.2"
            report.add(section, Reason.same_number, fields, NONE_EARLIER, _shown(twin))
        payable = next(
            (
                p
                for p in facts.payables
                if invoice
                and as_cnpj(p.supplier_cnpj) == cnpj
                and as_number(p.invoice_number) == number
            ),
            None,
        )
        if payable:
            paid: Values = {
                "payable_id": payable.payable_id,
                "number": payable.invoice_number,
                "amount": money(payable.amount),
                "payment_date": payable.payment_date.isoformat(),
            }
            report.add("4.2", Reason.same_number, fields, NONE_EARLIER, paid)

    found: Values = {**NONE_EARLIER, "number": printed(reading, "number")}
    return report.output("2.2", fields, NONE_EARLIER, found)


def _amendment(text: str) -> int | None:
    """Digits only, with spaces around allowed."""
    digits = text.strip()
    return int(digits) if re.fullmatch(r"[0-9]+", digits) else None


def _shown(case: OtherCase) -> Values:
    return {
        "case_id": str(case.id),
        "number": case.number or "",
        "received_at": case.received_at.isoformat(),
        "status": case.status.value,
    }
