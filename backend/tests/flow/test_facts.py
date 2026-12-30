"""The facts gathered from a stored case."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import event
from sqlmodel import Session, select

from app.checks import BUILT, Order, OtherCase, OtherLine, Receipt, SupplierFacts
from app.checks.common import line_numbers
from app.core.db import engine
from app.flow.store import record_checks, run_checks
from app.models import (
    CheckResult,
    ContractTerm,
    Document,
    Policy,
    PolicyLimit,
    PolicyPassage,
    SheetLayout,
    WorkCase,
)
from app.reading import Reading
from app.reading.sheet import read_header
from app.statuses import (
    CHECKS,
    CaseStatus,
    CheckOutcome,
    DocumentType,
    Reason,
    Rule,
)
from tests.checks.labelled import BUYER, LIMIT_VALUES, PASSAGES
from tests.checks.make import MISSING, UNCLEAR, VALE, VALE_NAME, reading
from tests.flow.conftest import ErpCalls
from tests.flow.make import (
    TITLES,
    add_layout,
    gathered,
    sheet_file,
    stored_case,
    workbook,
)
from tests.utils.erp import erp_database

OTHER = "77888999000100"  # another supplier of the reference data
SUPPLIER = SupplierFacts(cnpj=VALE, name=VALE_NAME, active=True)
ORDER = Order.model_validate(
    {
        "number": "PO-4471",
        "supplier": VALE,
        "status": "open",
        "total": "5900.00",
        "lines": [{"item": "P-204", "quantity": "50", "unit_price": "118"}],
    }
)
RECEIPTS = [Receipt(item="P-204", quantity=Decimal(50))]
# A case that asks the ERP nothing
SILENT: dict[str, object] = {"supplier_cnpj": MISSING, "order_number": MISSING}
CELLS = {"lines.1.item": "A2", "lines.1.quantity": "C2"}


def sheet(cells: dict[str, str]) -> Reading:
    """A delivery sheet of the story, which shows no CNPJ of the supplier."""
    read = reading(
        {
            "number": "ENT-0457",
            "supplier_cnpj": MISSING,
            "total": MISSING,
            "lines.1.unit_price": MISSING,
            "lines.1.line_total": MISSING,
        }
    )
    read.fields = [
        field.model_copy(update={"cell": cells.get(field.name)})
        for field in read.fields
    ]
    return read


def contract(number: str = "CT-031", **changes: object) -> Reading:
    return reading(
        {
            "number": number,
            "order_number": MISSING,
            "total": MISSING,
            "lines.1.quantity": MISSING,
            "lines.1.line_total": MISSING,
            **changes,
        }
    )


def insert_payable(number: str, supplier: str = VALE) -> None:
    with erp_database() as erp:
        erp.execute(
            "INSERT INTO erp.payable"
            " (write_key, supplier_cnpj, invoice_number, amount, payment_date)"
            " VALUES (%s, %s, %s, '5900.00', '2026-12-21')",
            (f"{supplier}:{number}", supplier, number),
        )


def add_term(
    session: Session, case: WorkCase, supplier: str = VALE, **more: object
) -> uuid.UUID:
    term = ContractTerm(
        case_id=case.id,
        supplier_cnpj=supplier,
        contract_number="CT-031",
        amendment_number=0,
        item="P-204",
        max_price=Decimal("118.00"),
        valid_from=date(2026, 1, 1),
        **more,
    )
    session.add(term)
    session.commit()
    return term.id


@pytest.mark.usefixtures("erp")
def test_the_facts_of_a_stored_invoice_are_complete(
    session: Session, sender: uuid.UUID
) -> None:
    earlier = stored_case(
        session, sender, reading({"number": "000812"}), status=CaseStatus.sent_back
    )
    agreed = stored_case(
        session,
        sender,
        contract(),
        type=DocumentType.contract,
        status=CaseStatus.approved,
    )
    term = add_term(session, agreed)
    insert_payable("819")
    insert_payable("820")  # another number
    insert_payable("819", OTHER)  # another supplier
    case = stored_case(session, sender, reading(), status=CaseStatus.checking)

    facts = gathered(session, case)

    document = session.get_one(Document, case.document_id)
    assert facts.case_id == case.id
    assert facts.type == DocumentType.invoice
    assert facts.received_at == document.received_at
    assert facts.fingerprint == document.fingerprint
    assert facts.buyer_cnpj == BUYER
    assert {f.name: f for f in facts.reading.fields} == {
        f.name: f for f in reading().fields
    }
    assert facts.columns_confirmed is False
    assert facts.erp_answered is True
    assert facts.supplier == SUPPLIER
    assert facts.order == ORDER
    assert facts.receipts == RECEIPTS
    assert [(p.supplier_cnpj, p.invoice_number) for p in facts.payables] == [
        (VALE, "819")
    ]
    assert {other.id for other in facts.other_cases} == {earlier.id, agreed.id}
    assert [t.id for t in facts.contract_terms] == [term]
    assert facts.limits == LIMIT_VALUES
    assert set(facts.passages) == set(PASSAGES)
    assert set(run_checks(facts)) == set(CHECKS[facts.type]) & set(BUILT)


@pytest.mark.usefixtures("erp", "files")
def test_the_facts_of_a_stored_delivery_sheet_are_complete(
    session: Session, sender: uuid.UUID, calls: ErpCalls
) -> None:
    content = sheet_file()
    add_layout(session, sender, VALE, content)
    insert_payable("ENT-0457")  # payables are for invoices only
    type = DocumentType.delivery_sheet
    case = stored_case(session, sender, sheet(CELLS), type, content=content)

    facts = gathered(session, case)

    lines = [f for f in facts.reading.fields if f.name.startswith("lines.")]
    assert [(f.name, f.value, f.cell) for f in lines] == [
        ("lines.1.item", "P-204", "A2"),
        ("lines.1.description", "Flange usinada", "B2"),
        ("lines.1.quantity", "50", "C2"),
    ]

    assert calls.made[0] == ("get_supplier", {"name": VALE_NAME})
    assert calls.tools == ["get_supplier", "get_order", "get_receipts"]
    assert facts.type == DocumentType.delivery_sheet
    assert facts.columns_confirmed is True
    assert facts.erp_answered is True
    assert facts.supplier == SUPPLIER
    assert facts.order == ORDER
    assert facts.receipts == RECEIPTS
    assert facts.payables == []
    assert set(run_checks(facts)) == set(CHECKS[facts.type]) & set(BUILT)


@pytest.mark.parametrize("type", [DocumentType.contract, DocumentType.amendment])
@pytest.mark.usefixtures("erp")
def test_the_facts_of_a_stored_contract_or_amendment_are_complete(
    session: Session, sender: uuid.UUID, calls: ErpCalls, type: DocumentType
) -> None:
    agreed = stored_case(
        session,
        sender,
        contract(),
        type=DocumentType.contract,
        status=CaseStatus.approved,
    )
    term = add_term(session, agreed)
    insert_payable("CT-031")
    case = stored_case(session, sender, contract(amendment_number="1"), type=type)

    facts = gathered(session, case)

    assert calls.tools == ["get_supplier"]
    assert facts.type == type
    assert facts.erp_answered is True
    assert facts.supplier == SUPPLIER
    assert (facts.order, facts.receipts, facts.payables) == (None, [], [])
    assert [other.id for other in facts.other_cases] == [agreed.id]
    assert [t.id for t in facts.contract_terms] == [term]
    assert set(run_checks(facts)) == set(CHECKS[type]) & set(BUILT)


@pytest.mark.parametrize(
    ("type", "supplier_cnpj"),
    [
        (DocumentType.invoice, BUYER),
        (DocumentType.invoice, MISSING),
        (DocumentType.delivery_sheet, UNCLEAR),
        (DocumentType.delivery_sheet, BUYER),
    ],
)
def test_the_erp_is_not_asked_for_a_supplier_that_cannot_be_identified(
    session: Session,
    sender: uuid.UUID,
    calls: ErpCalls,
    type: DocumentType,
    supplier_cnpj: object,
) -> None:
    read = reading({"supplier_cnpj": supplier_cnpj, "order_number": MISSING})
    case = stored_case(session, sender, read, type=type)

    facts = gathered(session, case)

    assert calls.made == []
    assert (facts.supplier, facts.erp_answered) == (None, True)


@pytest.mark.parametrize("name", ["   ", "\t\u00a0"])
def test_a_supplier_name_of_only_spaces_asks_the_erp_nothing(
    session: Session, sender: uuid.UUID, calls: ErpCalls, name: str
) -> None:
    read = reading(
        {"supplier_cnpj": MISSING, "order_number": MISSING, "supplier_name": name}
    )
    case = stored_case(session, sender, read, type=DocumentType.delivery_sheet)

    facts = gathered(session, case)

    assert calls.made == []
    assert (facts.supplier, facts.erp_answered) == (None, True)


def priced_invoice(
    session: Session, sender: uuid.UUID, price: str
) -> tuple[WorkCase, uuid.UUID]:
    """An invoice at `price`, and the term of a complete approved contract."""
    agreed = stored_case(
        session,
        sender,
        contract(),
        type=DocumentType.contract,
        status=CaseStatus.approved,
    )
    term = add_term(
        session,
        agreed,
        valid_until=date(2026, 12, 31),
        payment_term_days=30,
        clause="4.1",
        page=2,
    )
    read = reading({"issue_date": "2026-06-10", "lines.1.unit_price": price})
    return stored_case(session, sender, read, status=CaseStatus.checking), term


@pytest.mark.parametrize(
    ("price", "result", "reason"),
    [
        ("118.00", CheckOutcome.pass_, None),
        ("118.01", CheckOutcome.fail, Reason.price_above_contract),
    ],
)
@pytest.mark.usefixtures("erp")
def test_k5_compares_the_price_with_the_gathered_contract(
    session: Session,
    sender: uuid.UUID,
    price: str,
    result: CheckOutcome,
    reason: Reason | None,
) -> None:
    case, term = priced_invoice(session, sender, price)

    k5 = run_checks(gathered(session, case))[Rule.K5]

    finding = k5.findings[0]
    assert (k5.result, finding.reason, finding.contract_term_id) == (
        result,
        reason,
        term,
    )
    assert finding.expected == {
        "unit_price": "118.00",
        "contract": "CT-031",
        "clause": "4.1",
        "page": 2,
    }


@pytest.mark.usefixtures("erp")
def test_a_stored_finding_keeps_its_contract_term(
    session: Session, sender: uuid.UUID
) -> None:
    case, term = priced_invoice(session, sender, "118.00")
    facts = gathered(session, case)

    record_checks(session, case, facts, run_checks(facts))
    session.commit()

    with Session(engine) as fresh:
        stored = select(CheckResult).where(
            CheckResult.run_id == case.current_run_id, CheckResult.rule == Rule.K5
        )
        assert fresh.exec(stored).one().findings[0]["contract_term_id"] == str(term)


@pytest.mark.parametrize("order_number", [MISSING, UNCLEAR])
@pytest.mark.usefixtures("erp")
def test_without_order_number_the_second_one_is_not_looked_up(
    session: Session, sender: uuid.UUID, calls: ErpCalls, order_number: object
) -> None:
    read = reading({"order_number": order_number, "order_number.2": "PO-4471"})
    case = stored_case(session, sender, read)

    facts = gathered(session, case)

    assert calls.tools == ["get_supplier", "list_payables"]
    assert (facts.order, facts.receipts, facts.erp_answered) == (None, [], True)


@pytest.mark.usefixtures("erp")
def test_the_order_is_the_one_of_order_number(
    session: Session, sender: uuid.UUID
) -> None:
    read = reading({"order_number": "PO-4502", "order_number.2": "PO-4471"})
    case = stored_case(session, sender, read)

    facts = gathered(session, case)

    assert facts.order is not None
    assert (facts.order.number, facts.order.supplier) == ("PO-4502", OTHER)


@pytest.mark.usefixtures("erp")
def test_an_order_that_the_erp_does_not_have_is_an_answer(
    session: Session, sender: uuid.UUID, calls: ErpCalls
) -> None:
    case = stored_case(session, sender, reading({"order_number": "PO-0000"}))

    facts = gathered(session, case)

    assert calls.tools == ["get_supplier", "get_order", "list_payables"]
    assert (facts.order, facts.receipts, facts.erp_answered) == (None, [], True)


@pytest.mark.parametrize("number", [MISSING, UNCLEAR])
@pytest.mark.usefixtures("erp")
def test_without_the_invoice_number_no_payable_is_looked_up(
    session: Session, sender: uuid.UUID, calls: ErpCalls, number: object
) -> None:
    case = stored_case(session, sender, reading({"number": number}))

    facts = gathered(session, case)

    assert calls.tools == ["get_supplier", "get_order", "get_receipts"]
    assert (facts.payables, facts.erp_answered) == ([], True)


@pytest.mark.parametrize("failing", [1, 2, 3, 4])
@pytest.mark.usefixtures("erp")
def test_an_erp_that_fails_at_any_call_gives_no_partial_answer(
    session: Session, sender: uuid.UUID, calls: ErpCalls, failing: int
) -> None:
    insert_payable("819")
    case = stored_case(session, sender, reading())
    calls.fails_at = failing

    facts = gathered(session, case)

    tools = ["get_supplier", "get_order", "get_receipts", "list_payables"]
    assert calls.tools == tools[:failing]
    assert facts.erp_answered is False
    assert facts.supplier is None
    assert facts.order is None
    assert facts.receipts == []
    assert facts.payables == []


def test_the_other_cases_carry_their_type_number_and_amendment(
    session: Session, sender: uuid.UUID
) -> None:
    amendment = stored_case(
        session,
        sender,
        contract(amendment_number="02"),
        type=DocumentType.amendment,
        status=CaseStatus.approved,
        supplier_cnpj=OTHER,  # the copied one wins over the one read
    )
    unclear = stored_case(
        session,
        sender,
        reading(
            {
                "number": UNCLEAR,
                "amendment_number": UNCLEAR,
                "order_number.2": "PO-4502",
                "total": UNCLEAR,
                "lines.1.item": UNCLEAR,
                "lines.1.quantity": MISSING,
            }
        ),
        status=CaseStatus.waiting_review,
    )
    posted = stored_case(session, sender, reading(), status=CaseStatus.posted)
    unread = stored_case(session, sender, None)
    case = stored_case(session, sender, reading(SILENT))

    facts = gathered(session, case)

    def expected(other: WorkCase, **values: object) -> OtherCase:
        document = session.get_one(Document, other.document_id)
        return OtherCase.model_validate(
            {
                "id": other.id,
                "type": document.type,
                "status": other.status,
                "received_at": document.received_at,
                "fingerprint": document.fingerprint,
                "supplier_cnpj": VALE,
                "number": None,
                "amendment_number": None,
                "order_numbers": [],
                "total": None,
                "lines": [],
                **values,
            }
        )

    assert {other.id: other for other in facts.other_cases} == {
        amendment.id: expected(
            amendment,
            supplier_cnpj=OTHER,
            number="CT-031",
            amendment_number=2,
            lines=[OtherLine(item="P-204", quantity=None)],
        ),
        unclear.id: expected(
            unclear,
            order_numbers=["PO-4471", "PO-4502"],
            lines=[OtherLine(item=None, quantity=None)],
        ),
        posted.id: expected(
            posted,
            number="000819",
            order_numbers=["PO-4471"],
            total=Decimal("5900.00"),
            lines=[OtherLine(item="P-204", quantity=Decimal(50))],
        ),
        unread.id: expected(unread, supplier_cnpj=None),
    }


def numbered_sheet(number: str, quantity: str, supplier_cnpj: object) -> Reading:
    return reading(
        {
            "number": number,
            "supplier_cnpj": supplier_cnpj,
            "total": MISSING,
            "lines.1.quantity": quantity,
            "lines.1.unit_price": MISSING,
            "lines.1.line_total": MISSING,
        }
    )


# A sheet that shows no CNPJ identifies its supplier by the name alone
BY_CNPJ_OR_NAME = pytest.mark.parametrize(
    "supplier_cnpj", [VALE, MISSING], ids=["with-cnpj", "name-only"]
)


@BY_CNPJ_OR_NAME
@pytest.mark.parametrize(
    ("rule", "number", "quantity"),
    [(Rule.K4, "ENT-2", "30"), (Rule.K7, "ENT-1", "10")],  # 30 + 30 is above 50
)
@pytest.mark.usefixtures("erp", "files")
def test_a_sheet_checked_with_the_erp_off_still_counts(
    session: Session,
    sender: uuid.UUID,
    calls: ErpCalls,
    supplier_cnpj: object,
    rule: Rule,
    number: str,
    quantity: str,
) -> None:
    content = sheet_file(int(quantity))
    add_layout(session, sender, VALE, content)
    first = stored_case(
        session,
        sender,
        numbered_sheet("ENT-1", quantity, supplier_cnpj),
        type=DocumentType.delivery_sheet,
        status=CaseStatus.checking,
        content=content,
    )
    calls.fails_at = 1
    unanswered = gathered(session, first)
    record_checks(session, first, unanswered, run_checks(unanswered))
    session.commit()
    assert first.status == CaseStatus.waiting_review
    calls.fails_at = None
    second = stored_case(
        session,
        sender,
        numbered_sheet(number, quantity, supplier_cnpj),
        type=DocumentType.delivery_sheet,
        content=content,
    )

    outputs = run_checks(gathered(session, second))

    assert outputs[rule].result == CheckOutcome.fail


@BY_CNPJ_OR_NAME
@pytest.mark.usefixtures("erp")
def test_a_sheet_still_in_checking_is_already_a_duplicate(
    session: Session, sender: uuid.UUID, supplier_cnpj: object
) -> None:
    read = numbered_sheet("ENT-1", "10", supplier_cnpj)
    stored_case(
        session,
        sender,
        read,
        type=DocumentType.delivery_sheet,
        status=CaseStatus.checking,
    )
    second = stored_case(session, sender, read, type=DocumentType.delivery_sheet)

    outputs = run_checks(gathered(session, second))

    assert outputs[Rule.K7].result == CheckOutcome.fail


def test_the_other_cases_are_not_queried_one_by_one(
    session: Session, sender: uuid.UUID
) -> None:
    case = stored_case(session, sender, reading(SILENT))

    def queries() -> int:
        seen: list[object] = []

        def record(*arguments: object) -> None:
            seen.append(arguments[2])

        with Session(engine) as fresh:
            loaded = fresh.get_one(WorkCase, case.id)
            event.listen(engine, "before_cursor_execute", record)
            try:
                gathered(fresh, loaded)
            finally:
                event.remove(engine, "before_cursor_execute", record)
        return len(seen)

    stored_case(session, sender, reading())
    with_one = queries()
    stored_case(session, sender, reading())
    stored_case(session, sender, reading())

    assert queries() == with_one


@pytest.mark.usefixtures("erp")
def test_only_the_terms_of_approved_cases_of_the_supplier_are_given(
    session: Session, sender: uuid.UUID
) -> None:
    def term_of(status: CaseStatus, supplier: str = VALE) -> uuid.UUID:
        agreed = stored_case(
            session, sender, contract(), type=DocumentType.contract, status=status
        )
        return add_term(session, agreed, supplier)

    approved = term_of(CaseStatus.approved)
    term_of(CaseStatus.approved, OTHER)
    term_of(CaseStatus.waiting_approval)
    term_of(CaseStatus.waiting_review)
    term_of(CaseStatus.rejected)
    term_of(CaseStatus.sent_back)
    case = stored_case(session, sender, reading())

    facts = gathered(session, case)

    assert [term.id for term in facts.contract_terms] == [approved]


@pytest.mark.parametrize(
    ("titles", "layout_of", "known"),
    [
        (TITLES, VALE, True),
        # Another title over the same letters
        (["Código", "Descrição", "Quantidade entregue"], VALE, False),
        (["Descrição", "Código", "Qtde entregue"], VALE, False),
        ([*TITLES, "Lote"], VALE, False),
        (TITLES, OTHER, False),
        (TITLES, None, False),
    ],
)
@pytest.mark.usefixtures("erp", "files")
def test_a_sheet_layout_is_known_by_the_supplier_and_the_column_titles(
    session: Session,
    sender: uuid.UUID,
    titles: list[str],
    layout_of: str | None,
    known: bool,
) -> None:
    if layout_of:
        add_layout(session, sender, layout_of, sheet_file())
    type, content = DocumentType.delivery_sheet, sheet_file(titles=titles)
    case = stored_case(session, sender, sheet(CELLS), type, content=content)

    facts = gathered(session, case)

    assert facts.columns_confirmed is known
    assert bool(line_numbers(facts.reading)) is known


@pytest.mark.usefixtures("erp", "files")
def test_a_header_with_no_fingerprint_matches_no_layout(
    session: Session, sender: uuid.UUID
) -> None:
    content = workbook(
        ["Código", "Descrição", "Quantidade"],
        [None, None, "Pedida", "2026"],
        ["P-204", "Flange usinada", 100, 60],
        merged=["A1:A2", "B1:B2", "C1:D1"],
    )
    assert read_header(content).header_fingerprint == ""
    columns = {"item": "A", "description": "B", "quantity": "D", "header_rows": [1, 2]}
    session.add(
        SheetLayout(
            supplier_cnpj=VALE,
            header_fingerprint="",
            columns=columns,
            confirmed_by=sender,
        )
    )
    session.commit()
    type = DocumentType.delivery_sheet
    case = stored_case(session, sender, sheet(CELLS), type, content=content)

    facts = gathered(session, case)

    assert facts.columns_confirmed is False
    assert line_numbers(facts.reading) == []


def test_passages_and_limits_are_those_of_the_version_in_force(
    session: Session, sender: uuid.UUID
) -> None:
    case = stored_case(session, sender, reading(SILENT))
    # Nothing below is committed, so the other tests keep the first versions
    new: dict[str, uuid.UUID] = {}
    for version in ("10.0", "2.0"):
        policy = Policy(code="POL-04", version=version, title="Recebimento")
        session.add(policy)
        session.flush()
        passage = PolicyPassage(policy_id=policy.id, section="2.1", text=version)
        session.add(passage)
        session.flush()
        new[version] = passage.id
    limit = session.get_one(PolicyLimit, "QUANTITY_TOLERANCE")
    limit.value, limit.passage_id = Decimal(1), new["10.0"]
    session.flush()

    facts = gathered(session, case)

    assert facts.passages[("POL-04", "2.1")] == new["10.0"]
    assert ("POL-04", "3.2") not in facts.passages  # only in the replaced version
    assert facts.passages.keys() >= {("POL-02", "2.2"), ("POL-07", "3.2")}
    assert facts.limits["QUANTITY_TOLERANCE"] == 1
