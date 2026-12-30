"""Gathers the Facts of a case, for every check and every type of document."""

import uuid

from sqlmodel import Session, col, select

from app import checks
from app.checks.common import (
    as_amendment_number,
    as_cnpj,
    as_decimal,
    as_number,
    counted,
    line_numbers,
    printed,
    read,
)
from app.checks.k4 import WAITING, _on_order
from app.checks.supplier import as_name, supplier_of_case
from app.core.config import settings
from app.flow import erp, layout
from app.flow.store import as_reading, stored_reading
from app.models import (
    ContractTerm,
    Document,
    ExtractedField,
    PolicyLimit,
    PolicyPassage,
    WorkCase,
)
from app.policies import _in_force
from app.reading import Reading
from app.statuses import CaseStatus, DocumentType, Reason


async def _supplier(
    reading: Reading, type: DocumentType
) -> checks.SupplierFacts | None:
    """The supplier of the case (RULES.md, Part 2)."""
    cnpj, problem = read(reading, "supplier_cnpj", as_cnpj)
    name, _ = read(reading, "supplier_name", as_name)  # only spaces is no name
    query: dict[str, str] = {}
    if cnpj:
        if cnpj != as_cnpj(settings.BUYER_CNPJ):  # it never identifies a supplier
            query = {"cnpj": cnpj}
    elif type == DocumentType.delivery_sheet and problem == Reason.data_missing:
        # As printed: the ERP normalises it itself
        query = {"name": printed(reading, "supplier_name")} if name else {}
    found = await erp.call("get_supplier", **query) if query else None
    known = [checks.SupplierFacts.model_validate(found)] if found else []
    return supplier_of_case(reading, type, known, settings.BUYER_CNPJ)


async def _order(reading: Reading) -> tuple[checks.Order | None, list[checks.Receipt]]:
    """The order of the field order_number, and what was received for it."""
    if read(reading, "order_number", as_number)[0] is None:
        return None, []
    number = printed(reading, "order_number")
    found = await erp.call("get_order", order_number=number)
    if not found:
        return None, []
    order = checks.Order.model_validate(
        found | {"number": number, "supplier": found["supplier_cnpj"]}
    )
    receipts = await erp.call("get_receipts", order_number=number)
    return order, [checks.Receipt.model_validate(r) for r in receipts]


async def _payables(reading: Reading, supplier: str) -> list[checks.Payable]:
    if read(reading, "number", as_number)[0] is None:
        return []
    found = await erp.call(
        "list_payables",
        supplier_cnpj=supplier,
        invoice_number=printed(reading, "number"),
    )
    return [checks.Payable.model_validate(p) for p in found]


def _lines(reading: Reading) -> list[checks.OtherLine]:
    return [
        checks.OtherLine(
            item=read(reading, f"lines.{n}.item", str)[0],
            quantity=read(reading, f"lines.{n}.quantity", as_decimal)[0],
        )
        for n in line_numbers(reading)
    ]


def _other_case(
    case: WorkCase,
    document: Document,
    reading: Reading,
    known: list[checks.SupplierFacts],
) -> checks.OtherCase:
    """`known` holds the supplier of the case whose facts are being gathered."""
    # Not copied yet, or not identified: what the page shows
    cnpj = case.supplier_cnpj or read(reading, "supplier_cnpj", as_cnpj)[0]
    if not cnpj:  # a delivery sheet may show the name alone
        named = supplier_of_case(reading, document.type, known, settings.BUYER_CNPJ)
        cnpj = named.cnpj if named else None
    numbers = (
        read(reading, name, str)[0] for name in ("order_number", "order_number.2")
    )
    return checks.OtherCase(
        id=case.id,
        type=document.type,
        status=case.status,
        received_at=document.received_at,
        fingerprint=document.fingerprint,
        supplier_cnpj=cnpj,
        number=document.number,
        amendment_number=read(reading, "amendment_number", as_amendment_number)[0],
        order_numbers=[number for number in numbers if number],
        total=read(reading, "total", as_decimal)[0],
        lines=_lines(reading),
    )


async def _count_confirmed_sheets(
    session: Session, cases: list[checks.OtherCase], order: str | None
) -> None:
    """A delivery sheet has lines only as read with its confirmed columns, never
    the stored ones. Only the files of the sheets of this order are opened.
    """
    sheets = [c for c in cases if c.type == DocumentType.delivery_sheet]
    for sheet in sheets:
        sheet.lines = []
    named = [c for c in sheets if order and order in map(as_number, c.order_numbers)]
    known = layout.layouts(session, {c.supplier_cnpj or "" for c in named})
    for sheet in named:
        cnpj = sheet.supplier_cnpj or ""
        if found := await layout.confirmed_reading(known, sheet.fingerprint, cnpj):
            sheet.lines = _lines(found)


def _other_cases(
    session: Session, case: WorkCase, supplier: checks.SupplierFacts | None
) -> list[checks.OtherCase]:
    # One query for all of them, so a case and its fields are of the same moment
    rows = session.exec(
        select(WorkCase, Document, ExtractedField)
        .join(Document, col(Document.id) == col(WorkCase.document_id))
        .outerjoin(
            ExtractedField,
            col(ExtractedField.run_id) == col(WorkCase.current_run_id),
        )
        .where(WorkCase.id != case.id)
    )
    others: dict[uuid.UUID, tuple[WorkCase, Document, list[ExtractedField]]] = {}
    for other, document, field in rows:
        fields = others.setdefault(other.id, (other, document, []))[2]
        if field:  # None for a case that was not read
            fields.append(field)
    known = [supplier] if supplier else []
    return [
        _other_case(other, document, as_reading(document, None, fields), known)
        for other, document, fields in others.values()
    ]


def left_out_of_sum(session: Session, case: WorkCase) -> bool:
    """Whether the sum of K6 leaves out an invoice of the order, this one or an
    earlier one that counts, because its total cannot be read.
    """
    if not (case.order_number and case.supplier_cnpj):
        return False
    if case.total is None:  # the one of this invoice
        return True
    document = session.get_one(Document, case.document_id)
    # Only what counted() and _on_order() look at
    order = checks.Order.model_construct(
        number=case.order_number, supplier=case.supplier_cnpj
    )
    facts = checks.Facts.model_construct(
        case_id=case.id,
        received_at=document.received_at,
        other_cases=_other_cases(session, case, None),
    )
    return any(
        other.total is None and _on_order(other, order, DocumentType.invoice)
        for other in counted(facts, WAITING)
    )


def _contract_terms(session: Session, supplier: str) -> list[checks.ContractTerm]:
    terms = session.exec(
        select(ContractTerm)
        .join(WorkCase, col(WorkCase.id) == col(ContractTerm.case_id))
        .where(
            ContractTerm.supplier_cnpj == supplier,
            WorkCase.status == CaseStatus.approved,
        )
    )
    return [
        checks.ContractTerm.model_validate(term, from_attributes=True) for term in terms
    ]


async def _sheet_reading(
    session: Session, stored: Reading, fingerprint: str, supplier: str
) -> tuple[Reading, bool]:
    """The reading of a delivery sheet that is checked, and whether its columns are
    confirmed. Unconfirmed, it has no line, so no quantity reaches a check.
    """
    above = [f for f in stored.fields if not f.name.startswith("lines.")]
    known = layout.layouts(session, [supplier])
    found = await layout.confirmed_reading(known, fingerprint, supplier)
    if found is None:
        return stored.model_copy(update={"fields": above}), False
    header = layout.header_of(fingerprint)
    above = above or (header.fields if header else [])
    return found.model_copy(update={"fields": above + found.fields}), True


def _passages(session: Session) -> dict[tuple[str, str], uuid.UUID]:
    """The passages of the policy versions in force."""
    codes = {policy.id: policy.code for policy in _in_force(session)}
    rows = session.exec(
        select(PolicyPassage.policy_id, PolicyPassage.section, PolicyPassage.id).where(
            col(PolicyPassage.policy_id).in_(codes)
        )
    )
    return {(codes[policy], section): passage for policy, section, passage in rows}


async def gather(session: Session, case: WorkCase) -> checks.Facts:
    document = session.get_one(Document, case.document_id)
    reading = stored_reading(session, case, document)
    answered = True
    supplier: checks.SupplierFacts | None = None
    order: checks.Order | None = None
    receipts: list[checks.Receipt] = []
    payables: list[checks.Payable] = []
    try:
        supplier = await _supplier(reading, document.type)
        order, receipts = await _order(reading)
        if supplier and document.type == DocumentType.invoice:
            payables = await _payables(reading, supplier.cnpj)
    except erp.ErpUnavailable:
        # A partial answer must never look like "not found"
        answered, supplier, order, receipts, payables = False, None, None, [], []
    cnpj = supplier.cnpj if supplier else ""
    confirmed = False
    if document.type == DocumentType.delivery_sheet:
        reading, confirmed = await _sheet_reading(
            session, reading, document.fingerprint, cnpj
        )
    others = _other_cases(session, case, supplier)
    await _count_confirmed_sheets(
        session, others, read(reading, "order_number", as_number)[0]
    )
    return checks.Facts(
        case_id=case.id,
        type=document.type,
        received_at=document.received_at,
        fingerprint=document.fingerprint,
        buyer_cnpj=settings.BUYER_CNPJ,
        reading=reading,
        columns_confirmed=confirmed,
        erp_answered=answered,
        supplier=supplier,
        order=order,
        receipts=receipts,
        payables=payables,
        other_cases=others,
        contract_terms=_contract_terms(session, cnpj),
        # One row for each code: the value in force
        limits={x.code: x.value for x in session.exec(select(PolicyLimit))},
        passages=_passages(session),
    )
