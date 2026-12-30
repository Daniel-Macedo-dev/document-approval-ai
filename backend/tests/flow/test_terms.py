"""What an approval leaves behind: price rules and delivered quantities, once.

Two invoices of one number leaving only one payable is proved by
test_two_cases_of_one_number_approved_at_once_give_one_approval in test_approve.py.
"""

from functools import partial
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core.config import settings
from app.core.db import engine
from app.flow import tasks
from app.reading import Reading
from app.statuses import DocumentType, Role
from tests.checks import labelled, make
from tests.flow import test_approve as approval
from tests.flow.conftest import ErpCalls
from tests.flow.make import add_layout, stored_case
from tests.flow.story import (
    Person,
    Readings,
    denials,
    payables,
    reading_of,
    recover,
    run_jobs,
    sql,
    store_contracts,
)
from tests.flow.test_approve import (
    VALE,
    failed,
    pass_on,
    refused,
    waiting,
    while_they_wait,
)
from tests.flow.test_decide import ENDED, PAUSED, graph_of, jobs_of
from tests.utils.erp import erp_database

# The same queue, database and people as the tests of an approval
libraries, clean = approval.libraries, approval.clean
ana, carla = approval.ana, approval.carla

CONTRACT = DocumentType.contract
AMENDMENT = DocumentType.amendment
SHEET = DocumentType.delivery_sheet
# The one row of contracts/ct-01 (CT-031), as in data/reference/contract_terms.json,
# after the id of its case
CT_031 = (
    VALE,
    "CT-031",
    0,
    "P-204",
    "118.0000",
    "2026-01-01",
    "2026-12-31",
    30,
    "4.1",
    2,
)
NEW_PRICE = {"lines__1__item": "P-204", "lines__1__unit_price": "110.00"}


@pytest.fixture
def readings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Readings:
    """With no contract stored: what is approved here is all there is."""
    read = Readings()
    monkeypatch.setattr("app.reading.read_document", read.read)
    monkeypatch.setattr(settings, "FILES_DIR", tmp_path)
    return read


def rows() -> list[tuple[Any, ...]]:
    """Every stored contract term."""
    return sql(
        "SELECT case_id::text, supplier_cnpj, contract_number, amendment_number,"
        " item, max_price::text, valid_from::text, valid_until::text,"
        " payment_term_days, clause, page FROM contract_term"
        " ORDER BY amendment_number, item"
    )


def decisions() -> list[tuple[Any, ...]]:
    return sql("SELECT case_id::text, action FROM decision ORDER BY decided_at")


def amendment_of(**changes: str) -> Reading:
    """An amendment of CT-031 that states only what is given here."""
    fields: dict[str, object] = {
        "number": "CT-031",
        "amendment_number": "1",
        "supplier_cnpj": VALE,
        "recipient_cnpj": settings.BUYER_CNPJ,
        "valid_from": "2026-06-01",
    }
    fields |= {name.replace("__", "."): value for name, value in changes.items()}
    return make.reading_of(fields)


def sent(
    sender: Person, readings: Readings, reading: Reading, type: DocumentType
) -> str:
    case_id = readings.send(sender, reading, type)
    run_jobs()
    return case_id


def waiting_document(
    sender: Person, readings: Readings, reading: Reading, type: DocumentType = CONTRACT
) -> str:
    case_id = sent(sender, readings, reading, type)
    case = sender.case(case_id)
    assert (case["status"], failed(case)) == ("waiting_approval", {})
    return case_id


def waiting_sheet(sender: Person) -> str:
    """Stored here, as the reader gives no supplier of a sheet yet. Its columns are
    confirmed, and the real worker takes it on.
    """
    entry = "delivery_sheets/ent-01"
    reading = labelled.reading(entry)
    content = labelled.file_of(entry).read_bytes()
    with Session(engine) as session:
        add_layout(session, sender.id, VALE, content)
        case = stored_case(session, sender.id, reading, SHEET, content=content)
        case_id = case.id
    tasks.queue_case(case_id)
    run_jobs()
    assert sender.case(str(case_id))["status"] == "waiting_approval"
    return str(case_id)


def waiting_for(type: DocumentType, sender: Person, readings: Readings) -> str:
    if type == SHEET:
        return waiting_sheet(sender)
    return waiting_document(sender, readings, reading_of("contracts/ct-01"))


def approve(person: Person, case_id: str) -> None:
    answer = person.approve(case_id)
    assert answer.status_code == 200, answer.text
    assert answer.json()["status"] == "approved"
    run_jobs()


def approved_contract(sender: Person, approver: Person, readings: Readings) -> str:
    case_id = waiting_for(CONTRACT, sender, readings)
    approve(approver, case_id)
    return case_id


def finding(case: dict[str, Any], rule: str) -> dict[str, Any]:
    (check,) = [check for check in case["checks"] if check["rule"] == rule]
    (only,) = check["findings"]
    return dict(only)


@pytest.mark.usefixtures("erp")
def test_an_approved_contract_prices_the_next_invoice(
    readings: Readings, ana: Person, carla: Person
) -> None:
    contract = waiting_for(CONTRACT, ana, readings)
    assert rows() == []  # nothing before the approval

    approve(carla, contract)

    assert rows() == [(contract, *CT_031)]
    invoice = waiting(ana, readings, reading_of("inv-12"))
    k5 = finding(carla.case(invoice), "K5")
    assert k5["expected"] == {
        "unit_price": "118.00",
        "contract": "CT-031",
        "clause": "4.1",
        "page": 2,
    }
    assert k5["contract"] == {
        "case_id": contract,
        "number": "CT-031",
        "amendment_number": 0,
        "clause": "4.1",
        "page": 2,
    }


@pytest.mark.usefixtures("erp")
def test_each_line_gives_its_price_as_written(
    readings: Readings, ana: Person, carla: Person
) -> None:
    # A second line with all the places the column keeps, and with no clause
    reading = reading_of(
        "contracts/ct-01", lines__2__item="X-9", lines__2__unit_price="0.1234"
    )
    contract = waiting_document(ana, readings, reading)

    approve(carla, contract)

    validity = ("2026-01-01", "2026-12-31", 30)
    assert rows() == [
        (contract, *CT_031),
        (contract, VALE, "CT-031", 0, "X-9", "0.1234", *validity, None, 1),
    ]


@pytest.mark.parametrize(
    ("changes", "row"),
    [
        (
            {"valid_until": "2027-12-31"},
            (None, None, "2026-06-01", "2027-12-31", None, None, None),
        ),
        (
            {"payment_term_days": "45"},
            (None, None, "2026-06-01", None, 45, None, None),
        ),
        (NEW_PRICE, ("P-204", "110.0000", "2026-06-01", None, None, None, 1)),
    ],
    ids=["end", "term", "price"],
)
@pytest.mark.usefixtures("erp")
def test_an_amendment_changes_only_what_it_says(
    changes: dict[str, str],
    row: tuple[Any, ...],
    readings: Readings,
    ana: Person,
    carla: Person,
) -> None:
    contract = approved_contract(ana, carla, readings)
    amendment = waiting_document(ana, readings, amendment_of(**changes), AMENDMENT)

    approve(carla, amendment)

    assert rows() == [(contract, *CT_031), (amendment, VALE, "CT-031", 1, *row)]


@pytest.mark.usefixtures("erp")
def test_an_approved_amendment_sets_the_term_of_the_next_invoice(
    readings: Readings, ana: Person, carla: Person
) -> None:
    approved_contract(ana, carla, readings)
    longer = amendment_of(payment_term_days="45")
    approve(carla, waiting_document(ana, readings, longer, AMENDMENT))

    invoice = sent(ana, readings, reading_of("inv-12"), DocumentType.invoice)

    k8 = finding(carla.case(invoice), "K8")
    assert k8["reason"] == "due_too_early"
    assert k8["expected"]["due_date"] == "2027-01-04"  # 20/11/2026 and 45 days


@pytest.mark.usefixtures("erp")
def test_a_rejected_contract_gives_no_price(
    readings: Readings, ana: Person, carla: Person
) -> None:
    contract = waiting_for(CONTRACT, ana, readings)

    answer = carla.approve(contract, action="reject")

    assert answer.status_code == 200, answer.text
    assert answer.json()["status"] == "rejected"
    run_jobs()
    assert decisions() == [(contract, "reject")]
    assert rows() == []


@pytest.mark.parametrize("type", [CONTRACT, SHEET])
@pytest.mark.usefixtures("erp")
def test_an_approval_sent_again_is_one_decision(
    type: DocumentType, readings: Readings, ana: Person, carla: Person
) -> None:
    case_id = waiting_for(type, ana, readings)
    seen = carla.case(case_id)["seen_fingerprint"]
    assert carla.approve(case_id, seen).status_code == 200

    # A double click, or an answer that was lost
    assert refused(carla.approve(case_id, seen)) == "wrong_status"

    run_jobs()
    assert refused(carla.approve(case_id, seen)) == "wrong_status"
    assert decisions() == [(case_id, "approve")]
    assert denials(case_id) == ["wrong_status", "wrong_status"]
    assert rows() == ([(case_id, *CT_031)] if type == CONTRACT else [])


@pytest.mark.usefixtures("erp")
def test_of_two_approvers_at_the_same_moment_one_writes_the_prices(
    client: TestClient, readings: Readings, ana: Person, carla: Person
) -> None:
    contract = waiting_for(CONTRACT, ana, readings)
    other = Person(client, Role.approver, level=2)
    seen = carla.case(contract)["seen_fingerprint"]

    answers = while_they_wait(
        *(partial(person.approve, contract, seen) for person in (carla, other))
    )

    assert sorted(answer.status_code for answer in answers) == [200, 403]
    (lost,) = [answer for answer in answers if answer.status_code == 403]
    assert lost.json()["code"] == "wrong_status"
    assert decisions() == [(contract, "approve")]
    assert rows() == [(contract, *CT_031)]


@pytest.mark.usefixtures("erp")
def test_of_two_contracts_of_one_number_approved_at_once_one_gives_prices(
    client: TestClient, readings: Readings, ana: Person, carla: Person
) -> None:
    first = waiting_for(CONTRACT, ana, readings)
    # The same number written in another way
    again = reading_of("contracts/ct-01", number="ct.031")
    second = sent(ana, readings, again, CONTRACT)
    assert failed(ana.case(second)) == {"K7": "same_number"}
    pass_on(second)
    other = Person(client, Role.approver, level=2)
    clicks = [(carla, first), (other, second)]
    seen = [person.case(case)["seen_fingerprint"] for person, case in clicks]

    answers = while_they_wait(
        *(
            partial(person.approve, case, fingerprint)
            for (person, case), fingerprint in zip(clicks, seen, strict=True)
        )
    )

    assert sorted(answer.status_code for answer in answers) == [200, 403]
    ((winner, won),) = [
        (case, answer.json())
        for (_, case), answer in zip(clicks, answers, strict=True)
        if answer.status_code == 200
    ]
    (lost,) = [answer for answer in answers if answer.status_code == 403]
    assert lost.json()["code"] == "not_allowed"
    assert won["status"] == "approved"
    assert decisions() == [(winner, "approve")]
    assert [row[0] for row in rows()] == [winner]


@pytest.mark.parametrize("type", [CONTRACT, AMENDMENT, SHEET])
@pytest.mark.usefixtures("erp")
def test_an_approval_whose_job_was_lost_is_taken_to_the_end_once(
    type: DocumentType, readings: Readings, ana: Person, carla: Person
) -> None:
    """The server can die between the decision and its job."""
    written: list[tuple[Any, ...]] = []
    if type == AMENDMENT:
        written = [(approved_contract(ana, carla, readings), *CT_031)]
        lower = amendment_of(**NEW_PRICE)
        case_id = waiting_document(ana, readings, lower, AMENDMENT)
    else:
        case_id = waiting_for(type, ana, readings)
    assert graph_of(case_id) == PAUSED
    assert carla.approve(case_id).status_code == 200
    if type == CONTRACT:
        written = [(case_id, *CT_031)]
    elif type == AMENDMENT:
        price = ("P-204", "110.0000", "2026-06-01", None, None, None, 1)
        written.append((case_id, VALE, "CT-031", 1, *price))
    assert rows() == written  # with the decision, before any job
    sql("DELETE FROM procrastinate_jobs")

    recover()

    assert jobs_of(case_id) == ["todo"]
    run_jobs()
    assert graph_of(case_id) == ENDED
    recover()
    assert jobs_of(case_id) == []  # not queued again
    assert carla.case(case_id)["status"] == "approved"
    assert rows() == written


@pytest.mark.parametrize("type", [CONTRACT, SHEET])
def test_an_approved_document_ends_approved_with_no_erp_write(
    type: DocumentType,
    erp: object,  # noqa: ARG001
    readings: Readings,
    ana: Person,
    carla: Person,
    calls: ErpCalls,
) -> None:
    case_id = waiting_for(type, ana, readings)

    approve(carla, case_id)

    assert graph_of(case_id) == ENDED
    recover()
    assert jobs_of(case_id) == []
    assert carla.case(case_id)["status"] == "approved"
    assert "create_payable" not in calls.tools
    assert payables() == []


def price_on_the_page() -> None:
    sql(
        "UPDATE extracted_field SET value = '120.00' WHERE field = 'lines.1.unit_price'"
    )


def supplier_made_inactive() -> None:
    with erp_database() as database:
        database.execute(
            "UPDATE erp.supplier SET active = false WHERE cnpj = %s", (VALE,)
        )


@pytest.mark.parametrize("change", [price_on_the_page, supplier_made_inactive])
@pytest.mark.usefixtures("erp")
def test_an_old_page_gives_no_price(
    change: Any, readings: Readings, ana: Person, carla: Person
) -> None:
    contract = waiting_for(CONTRACT, ana, readings)
    seen = carla.case(contract)["seen_fingerprint"]
    change()

    assert refused(carla.approve(contract, seen)) == "data_changed"

    assert denials(contract) == ["data_changed"]
    assert decisions() == []
    assert rows() == []


@pytest.mark.usefixtures("erp")
def test_a_waiting_invoice_gets_the_new_price_before_it_is_approved(
    readings: Readings, ana: Person, carla: Person
) -> None:
    contract = approved_contract(ana, carla, readings)
    invoice = waiting(ana, readings, reading_of("inv-12"))
    seen = carla.case(invoice)["seen_fingerprint"]
    lower = waiting_document(ana, readings, amendment_of(**NEW_PRICE), AMENDMENT)
    approve(carla, lower)

    assert refused(carla.approve(invoice, seen)) == "data_changed"

    case = carla.case(invoice)
    assert case["status"] == "waiting_review"
    k5 = finding(case, "K5")
    assert k5["reason"] == "price_above_contract"
    assert k5["expected"]["unit_price"] == "110.00"
    assert k5["contract"]["case_id"] == lower
    assert k5["contract"]["amendment_number"] == 1
    assert decisions() == [(contract, "approve"), (lower, "approve")]
    run_jobs()
    assert payables() == []


@pytest.mark.usefixtures("erp")
def test_an_approved_sheet_counts_as_delivered_once(
    readings: Readings, ana: Person, carla: Person
) -> None:
    store_contracts(ana.id)
    with erp_database() as database:  # only the sheet says that anything came
        database.execute("DELETE FROM erp.receipt")
    sheet = waiting_sheet(ana)
    approve(carla, sheet)

    assert refused(carla.approve(sheet)) == "wrong_status"

    invoice = waiting(ana, readings, reading_of("inv-12"))
    assert finding(carla.case(invoice), "K4")["expected"] == {
        "item": "P-204",
        "ordered": "50",
        "already_counted": "0",
        "delivered": "50",
        "up_to": "50",
    }
    assert decisions() == [(sheet, "approve")]


def without(name: str) -> Reading:
    reading = reading_of("contracts/ct-01")
    reading.fields = [field for field in reading.fields if field.name != name]
    return reading


@pytest.mark.parametrize(
    ("type", "reading", "why"),
    [
        (
            CONTRACT,
            reading_of("contracts/ct-01", lines__1__unit_price="0.00"),
            {"K8": "price_not_above_zero"},
        ),
        # The price table would keep it as zero
        (
            CONTRACT,
            reading_of("contracts/ct-01", lines__1__unit_price="0.00009"),
            {"K8": "data_unclear"},
        ),
        (CONTRACT, without("payment_term_days"), {"K8": "data_missing"}),
        # No contract was approved for it to change
        (AMENDMENT, amendment_of(**NEW_PRICE), {"K8": "no_approved_contract"}),
        (
            CONTRACT,
            reading_of("contracts/ct-01", supplier_cnpj="99999999000199"),
            {"K1": "not_registered", "K7": "no_supplier"},
        ),
    ],
    ids=[
        "price of zero",
        "price the table cannot hold",
        "no term",
        "no contract to amend",
        "unknown supplier",
    ],
)
@pytest.mark.usefixtures("erp")
def test_what_the_rules_do_not_let_through_gives_no_price(
    type: DocumentType,
    reading: Reading,
    why: dict[str, str],
    readings: Readings,
    ana: Person,
    carla: Person,
) -> None:
    case_id = sent(ana, readings, reading, type)
    assert failed(ana.case(case_id)) == why
    pass_on(case_id)

    assert refused(carla.approve(case_id)) == "not_allowed"

    assert decisions() == []
    assert rows() == []


@pytest.mark.usefixtures("erp")
def test_a_contract_of_an_inactive_supplier_gives_no_price(
    readings: Readings, ana: Person, carla: Person
) -> None:
    supplier_made_inactive()
    case_id = sent(ana, readings, reading_of("contracts/ct-01"), CONTRACT)
    assert failed(ana.case(case_id)) == {"K1": "inactive_supplier"}
    pass_on(case_id)

    assert refused(carla.approve(case_id)) == "not_allowed"

    assert decisions() == []
    assert rows() == []
