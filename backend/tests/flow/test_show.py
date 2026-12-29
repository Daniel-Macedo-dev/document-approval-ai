"""The queue and one case: who sees them, and what each person may do."""

import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Session, col, select

from app import crud
from app.checks import Payable
from app.checks.common import as_decimal, read
from app.checks.k7 import check_k7
from app.core.config import settings
from app.core.db import engine
from app.decisions.rules import refusal
from app.flow.store import save_checks
from app.models import (
    CheckResult,
    ContractTerm,
    Document,
    Policy,
    PolicyPassage,
    User,
    UserCreate,
    WorkCase,
)
from app.schemas.errors import RefusalCode
from app.statuses import Action, CaseStatus, CheckOutcome, DocumentType, Role, Rule
from tests.checks.make import (
    MISSING,
    OTHER,
    UNCLEAR,
    VALE,
    VALE_NAME,
    facts,
    other,
    reading_of,
)
from tests.flow.make import stored_case
from tests.utils.erp import ErpServer, empty_erp, erp_database
from tests.utils.user import user_authentication_headers
from tests.utils.utils import random_email, random_lower_string

API = settings.API_V1_STR
WAITING = (CaseStatus.waiting_review, CaseStatus.waiting_approval)
REVIEWER_ACTIONS = ["reject", "send_back", "pass_to_approver"]
APPROVER_ACTIONS = ["approve", "reject", "send_back"]
NO_APPROVE = ["reject", "send_back"]
INVOICE: dict[str, object] = {
    "number": "000819",
    "total": "5900.00",
    "due_date": "2026-12-17",
}
CONTRACT: dict[str, object] = {"number": "CT-031"}
# A stored finding: the rule, its result, the reason and what was found
Stored = tuple[Rule, CheckOutcome, str | None, dict[str, str | int]]
K1_PASS: Stored = (Rule.K1, CheckOutcome.pass_, None, {})
K7_PASS: Stored = (Rule.K7, CheckOutcome.pass_, None, {})
K8_PASS: Stored = (Rule.K8, CheckOutcome.pass_, None, {})
INACTIVE: Stored = (Rule.K1, CheckOutcome.fail, "inactive_supplier", {})
PAYABLE: Stored = (Rule.K7, CheckOutcome.fail, "same_number", {"payable_id": 7})


class Person:
    def __init__(
        self, client: TestClient, role: Role, level: int | None = None
    ) -> None:
        email, password = random_email(), random_lower_string()
        with Session(engine) as session:
            new = UserCreate(email=email, password=password)
            user = crud.create_user(session=session, user_create=new)
            user.role, user.approval_level = role, level
            session.add(user)
            session.commit()
            self.id = user.id
        self.client = client
        self.headers = user_authentication_headers(
            client=client, email=email, password=password
        )

    def get(self, path: str, **params: Any) -> Any:
        return self.client.get(f"{API}{path}", headers=self.headers, params=params)

    def cases(self, **params: Any) -> Any:
        r = self.get("/cases", **params)
        assert r.status_code == 200, r.text
        return r.json()

    def case(self, case_id: uuid.UUID) -> Any:
        r = self.get(f"/cases/{case_id}")
        assert r.status_code == 200, r.text
        return r.json()

    def actions(self, case_id: uuid.UUID) -> list[str]:
        return self.case(case_id)["allowed_actions"]


def add_checks(session: Session, case: WorkCase, *stored: Stored) -> None:
    passage_id = session.exec(select(col(PolicyPassage.id)).limit(1)).one()
    assert case.current_run_id
    for rule, result, reason, found in stored:
        finding = {
            "reason": reason,
            "expected": {},
            "found": found,
            "difference": {},
            "fields": [],
            "passage_id": str(passage_id),
            "contract_term_id": None,
        }
        session.add(
            CheckResult(
                run_id=case.current_run_id,
                rule=rule,
                result=result,
                findings=[finding],
            )
        )
    session.commit()


def a_case(
    session: Session,
    sender: uuid.UUID,
    values: dict[str, object] = INVOICE,
    checks: tuple[Stored, ...] = (K1_PASS, K7_PASS),
    type: DocumentType = DocumentType.invoice,
    status: CaseStatus = CaseStatus.waiting_approval,
    supplier: str | None = VALE,
) -> WorkCase:
    """A case that was read and checked; `total` is also copied, as after checks."""
    reading = reading_of(values)
    case = stored_case(session, sender, reading, type, status, supplier)
    case.total = read(reading, "total", as_decimal)[0]
    add_checks(session, case, *checks)
    return case


def move(session: Session, case: WorkCase, status: CaseStatus) -> None:
    case.status = status
    session.add(case)
    session.commit()


@pytest.fixture
def people(client: TestClient) -> dict[str, Person]:
    return {
        "other_sender": Person(client, Role.sender),
        "reviewer": Person(client, Role.reviewer),
        "level_1": Person(client, Role.approver, 1),
        "level_2": Person(client, Role.approver, 2),
        "administrator": Person(client, Role.administrator),
    }


@pytest.mark.parametrize(
    ("status", "open_to"),
    [
        (CaseStatus.waiting_review, {"reviewer": REVIEWER_ACTIONS}),
        (
            CaseStatus.waiting_approval,
            {"level_1": APPROVER_ACTIONS, "level_2": APPROVER_ACTIONS},
        ),
        (CaseStatus.approved, {}),
        (CaseStatus.checking, {}),
    ],
)
def test_each_role_sees_the_case_and_its_own_actions(
    session: Session,
    client: TestClient,
    people: dict[str, Person],
    status: CaseStatus,
    open_to: dict[str, list[str]],
) -> None:
    ana = Person(client, Role.sender)
    case = a_case(session, ana.id, status=status)
    everyone = {**people, "ana": ana}
    del everyone["other_sender"]

    for name, person in everyone.items():
        assert [row["id"] for row in person.cases()["items"]] == [str(case.id)], name
        assert person.actions(case.id) == open_to.get(name, []), name


def test_a_sender_does_not_see_the_case_of_another(
    session: Session, sender: uuid.UUID, people: dict[str, Person]
) -> None:
    case = a_case(session, sender)
    other = people["other_sender"]

    assert other.cases() == {"items": [], "total": 0, "page": 1, "page_size": 25}
    for case_id in (case.id, uuid.uuid4()):
        r = other.get(f"/cases/{case_id}")
        assert r.status_code == 403
        assert r.json() == {"code": "not_found", "detail": "There is no such case."}
    assert people["reviewer"].get(f"/cases/{uuid.uuid4()}").status_code == 403


def test_an_approver_never_approves_their_own_document(
    session: Session, people: dict[str, Person]
) -> None:
    carla = people["level_1"]
    case = a_case(session, carla.id)

    assert carla.actions(case.id) == NO_APPROVE
    assert people["level_2"].actions(case.id) == APPROVER_ACTIONS


def test_the_refusal_says_why(
    session: Session, sender: uuid.UUID, people: dict[str, Person]
) -> None:
    """The route that approves answers with this code."""
    case = a_case(session, sender, INVOICE | {"total": "10000.01"})
    document = session.get_one(Document, case.document_id)

    def why(name: str) -> RefusalCode | None:
        user = session.get_one(User, people[name].id)
        return refusal(session, user, case, document, Action.approve)

    assert why("reviewer") == RefusalCode.not_allowed
    assert why("level_1") == RefusalCode.above_limit
    assert why("level_2") is None
    move(session, case, CaseStatus.waiting_review)
    assert why("level_2") == RefusalCode.wrong_status
    move(session, case, CaseStatus.waiting_approval)
    document.uploaded_by = people["level_2"].id
    assert why("level_2") == RefusalCode.own_document


def open_actions(
    session: Session, people: dict[str, Person], case: WorkCase, approver: str
) -> tuple[list[str], list[str]]:
    """What the approver may do while it waits for approval, then the reviewer."""
    move(session, case, CaseStatus.waiting_approval)
    of_approver = people[approver].actions(case.id)
    move(session, case, CaseStatus.waiting_review)
    return of_approver, people["reviewer"].actions(case.id)


@pytest.mark.parametrize(
    ("total", "approver", "approves", "passes"),
    [
        ("10000.00", "level_1", True, True),
        ("10000.01", "level_1", False, True),
        ("10000.01", "level_2", True, True),
        ("50000.00", "level_2", True, True),
        ("50000.01", "level_2", False, False),
        # The copy on the case is 10000.00: the total as read decides
        ("10000.004", "level_1", False, False),
        ("100.001", "level_2", False, False),
    ],
)
def test_the_limits_are_compared_with_the_total_as_read(
    session: Session,
    sender: uuid.UUID,
    people: dict[str, Person],
    total: str,
    approver: str,
    approves: bool,
    passes: bool,
) -> None:
    case = a_case(session, sender, INVOICE | {"total": total})

    assert open_actions(session, people, case, approver) == (
        APPROVER_ACTIONS if approves else NO_APPROVE,
        REVIEWER_ACTIONS if passes else NO_APPROVE,
    )


def test_an_approver_without_a_level_approves_no_invoice(
    session: Session, sender: uuid.UUID
) -> None:
    case = a_case(session, sender)
    document = session.get_one(Document, case.document_id)
    # Never saved: the database refuses an approver without a level
    user = User(
        email=random_email(),
        hashed_password="",
        role=Role.approver,
        approval_level=None,
    )

    approve = Action.approve
    assert refusal(session, user, case, document, approve) == RefusalCode.above_limit
    # The level is all that is missing
    user.approval_level = 1
    assert refusal(session, user, case, document, approve) is None


@pytest.mark.parametrize(
    ("changes", "checks", "supplier"),
    [
        ({}, (K1_PASS, K7_PASS), None),
        ({}, (INACTIVE, K7_PASS), VALE),
        ({}, (K1_PASS, PAYABLE), VALE),
        ({"number": MISSING}, (K1_PASS,), VALE),
        ({"number": UNCLEAR}, (K1_PASS,), VALE),
        ({"number": "--"}, (K1_PASS,), VALE),
        ({"total": MISSING}, (K1_PASS,), VALE),
        ({"total": UNCLEAR}, (K1_PASS,), VALE),
        ({"total": "5.900,00"}, (K1_PASS,), VALE),
        ({"total": "0.00"}, (K1_PASS,), VALE),
        ({"total": "-1.00"}, (K1_PASS,), VALE),
        ({"due_date": MISSING}, (K1_PASS,), VALE),
        ({"due_date": UNCLEAR}, (K1_PASS,), VALE),
        ({"due_date": "17/12/2026"}, (K1_PASS,), VALE),
        ({"due_date.2": "2026-12-17"}, (K1_PASS,), VALE),
        ({"due_date.2": "2027-01-17"}, (K1_PASS,), VALE),
        ({"due_date.2": UNCLEAR}, (K1_PASS,), VALE),
    ],
)
def test_an_invoice_that_cannot_be_approved(
    session: Session,
    sender: uuid.UUID,
    people: dict[str, Person],
    changes: dict[str, object],
    checks: tuple[Stored, ...],
    supplier: str | None,
) -> None:
    case = a_case(session, sender, INVOICE | changes, checks, supplier=supplier)

    assert open_actions(session, people, case, "level_2") == (NO_APPROVE, NO_APPROVE)


@pytest.mark.parametrize(
    ("status", "type", "supplier", "blocks"),
    [
        (CaseStatus.approved, DocumentType.invoice, VALE, True),
        (CaseStatus.posting, DocumentType.invoice, VALE, True),
        (CaseStatus.posted, DocumentType.invoice, VALE, True),
        (CaseStatus.waiting_approval, DocumentType.invoice, VALE, False),
        (CaseStatus.rejected, DocumentType.invoice, VALE, False),
        (CaseStatus.posted, DocumentType.invoice, OTHER, False),
        (CaseStatus.approved, DocumentType.contract, VALE, False),
    ],
)
def test_a_number_that_was_already_paid_cannot_be_approved_again(
    session: Session,
    sender: uuid.UUID,
    people: dict[str, Person],
    status: CaseStatus,
    type: DocumentType,
    supplier: str,
    blocks: bool,
) -> None:
    a_case(session, sender, {"number": "819"}, (), type, status, supplier)
    case = a_case(session, sender)

    assert open_actions(session, people, case, "level_1") == (
        (NO_APPROVE, NO_APPROVE) if blocks else (APPROVER_ACTIONS, REVIEWER_ACTIONS)
    )


@pytest.mark.parametrize("type", [DocumentType.contract, DocumentType.amendment])
@pytest.mark.parametrize(
    ("checks", "supplier", "blocks"),
    [
        ((K1_PASS, K8_PASS), VALE, False),
        ((K1_PASS, K8_PASS), None, True),
        ((INACTIVE, K8_PASS), VALE, True),
        ((K1_PASS,), VALE, True),
        ((K1_PASS, (Rule.K8, CheckOutcome.fail, "negative_term", {})), VALE, True),
        (
            (K1_PASS, (Rule.K8, CheckOutcome.cannot_check, "data_missing", {})),
            VALE,
            True,
        ),
    ],
)
def test_a_contract_needs_its_supplier_and_k8(
    session: Session,
    sender: uuid.UUID,
    people: dict[str, Person],
    type: DocumentType,
    checks: tuple[Stored, ...],
    supplier: str | None,
    blocks: bool,
) -> None:
    values = CONTRACT | {"amendment_number": "1"}
    case = a_case(session, sender, values, checks, type, supplier=supplier)

    # Any level approves a contract: there is no limit
    assert open_actions(session, people, case, "level_1") == (
        (NO_APPROVE, NO_APPROVE) if blocks else (APPROVER_ACTIONS, REVIEWER_ACTIONS)
    )


@pytest.mark.parametrize(
    ("type", "earlier", "changes", "blocks"),
    [
        (DocumentType.contract, DocumentType.contract, {"number": "ct 031"}, True),
        (DocumentType.contract, DocumentType.contract, {"number": "CT-032"}, False),
        (DocumentType.contract, DocumentType.amendment, {}, False),
        (DocumentType.amendment, DocumentType.amendment, {}, True),
        (
            DocumentType.amendment,
            DocumentType.amendment,
            {"amendment_number": " 1 "},
            True,
        ),
        (
            DocumentType.amendment,
            DocumentType.amendment,
            {"amendment_number": "2"},
            False,
        ),
        (DocumentType.amendment, DocumentType.contract, {}, False),
    ],
)
def test_an_approved_contract_is_the_only_one_with_its_numbers(
    session: Session,
    sender: uuid.UUID,
    people: dict[str, Person],
    type: DocumentType,
    earlier: DocumentType,
    changes: dict[str, object],
    blocks: bool,
) -> None:
    values = CONTRACT | {"amendment_number": "1"}
    a_case(session, sender, values | changes, (), earlier, CaseStatus.approved)
    case = a_case(session, sender, values, (K1_PASS, K8_PASS), type)

    assert open_actions(session, people, case, "level_1") == (
        (NO_APPROVE, NO_APPROVE) if blocks else (APPROVER_ACTIONS, REVIEWER_ACTIONS)
    )


def test_a_delivery_sheet_has_no_condition(
    session: Session, sender: uuid.UUID, people: dict[str, Person]
) -> None:
    type = DocumentType.delivery_sheet
    case = a_case(session, sender, {}, (), type, supplier=None)

    assert open_actions(session, people, case, "level_1") == (
        APPROVER_ACTIONS,
        REVIEWER_ACTIONS,
    )


def counted_queries(get: Callable[[], Any]) -> tuple[int, Any]:
    made: list[str] = []

    def note(*args: Any) -> None:
        made.append(args[2])  # the statement

    event.listen(engine, "before_cursor_execute", note)
    try:
        answer = get()
    finally:
        event.remove(engine, "before_cursor_execute", note)
    return len(made), answer


def test_the_list_makes_the_same_queries_for_any_number_of_cases(
    session: Session, sender: uuid.UUID, people: dict[str, Person]
) -> None:
    reviewer = people["reviewer"]
    a_case(session, sender, checks=(INACTIVE,))
    of_one, one = counted_queries(lambda: reviewer.cases(page_size=100))
    for _ in range(99):
        a_case(session, sender, checks=(INACTIVE,))

    of_hundred, hundred = counted_queries(lambda: reviewer.cases(page_size=100))

    assert len(one["items"]) == 1
    assert len(hundred["items"]) == 100
    assert hundred["items"][-1]["reasons"] == [
        {"rule": "K1", "reason": "inactive_supplier"}
    ]
    assert of_hundred == of_one


def test_the_list_is_newest_first_filtered_and_paged(
    session: Session, sender: uuid.UUID, people: dict[str, Person]
) -> None:
    start = datetime(2026, 12, 1, tzinfo=UTC)
    made = []
    for minutes, status, type in (
        (1, CaseStatus.waiting_review, DocumentType.invoice),
        (3, CaseStatus.waiting_approval, DocumentType.contract),
        (2, CaseStatus.approved, DocumentType.invoice),
    ):
        case = a_case(session, sender, checks=(), type=type, status=status)
        document = session.get_one(Document, case.document_id)
        document.received_at = start + timedelta(minutes=minutes)
        session.add(document)
        session.commit()
        made.append(str(case.id))
    first, second, third = made

    def ids(**params: Any) -> tuple[list[str], int]:
        answer = people["reviewer"].cases(**params)
        return [row["id"] for row in answer["items"]], answer["total"]

    assert ids() == ([second, third, first], 3)
    assert ids(status=["waiting_review", "approved"]) == ([third, first], 2)
    assert ids(type="contract") == ([second], 1)
    assert ids(page=2, page_size=2) == ([first], 3)


def test_a_case_that_was_never_read_answers_without_the_erp(
    session: Session, sender: uuid.UUID, people: dict[str, Person]
) -> None:
    # No ERP server runs in this test
    case = stored_case(session, sender, None, supplier_cnpj=VALE)

    view = people["reviewer"].case(case.id)
    row = people["reviewer"].cases()["items"][0]

    assert (view["run"], view["fields"], view["checks"]) == (None, [], [])
    assert (view["supplier_name"], view["payable"]) == (None, None)
    assert view["allowed_actions"] == []
    assert (row["supplier_name"], row["reasons"]) == (None, [])


def test_a_posted_case_answers_without_the_erp(
    session: Session, sender: uuid.UUID, people: dict[str, Person]
) -> None:
    case = a_case(session, sender, status=CaseStatus.posted)

    view = people["reviewer"].case(case.id)

    assert (view["supplier_name"], view["payable"]) == (None, None)


def test_the_view_writes_out_the_passage_and_the_contract(
    session: Session, sender: uuid.UUID, people: dict[str, Person]
) -> None:
    type, status = DocumentType.contract, CaseStatus.approved
    contract = a_case(session, sender, CONTRACT, (), type, status)
    term = ContractTerm(
        case_id=contract.id,
        supplier_cnpj=VALE,
        contract_number="CT-031",
        amendment_number=0,
        valid_from=date(2026, 1, 1),
        clause="4.1",
        page=2,
    )
    session.add(term)
    session.commit()
    above: Stored = (Rule.K5, CheckOutcome.fail, "price_above_contract", {})
    case = a_case(session, sender, checks=(above,))
    query = select(CheckResult).where(CheckResult.run_id == case.current_run_id)
    row = session.exec(query).one()
    row.findings = [row.findings[0] | {"contract_term_id": str(term.id)}]
    session.add(row)
    session.commit()

    finding = people["reviewer"].case(case.id)["checks"][0]["findings"][0]

    assert finding["contract"] == {
        "case_id": str(contract.id),
        "number": "CT-031",
        "amendment_number": 0,
        "clause": "4.1",
        "page": 2,
    }
    assert finding["passage"]["policy_code"].startswith("POL-")


def test_a_sender_is_not_told_about_the_earlier_case_of_another(
    session: Session,
    client: TestClient,
    sender: uuid.UUID,
    people: dict[str, Person],
) -> None:
    ana = Person(client, Role.sender)
    type, status = DocumentType.contract, CaseStatus.approved
    theirs = a_case(session, sender, CONTRACT, (), type, status)
    own = a_case(session, ana.id, checks=())
    term = ContractTerm(
        case_id=theirs.id,
        supplier_cnpj=VALE,
        contract_number="CT-031",
        amendment_number=0,
        valid_from=date(2026, 1, 1),
    )
    session.add(term)
    session.commit()

    def earlier(case: WorkCase) -> dict[str, str | int]:
        return {
            "case_id": str(case.id),
            "number": "000819",
            "received_at": "2026-12-01T10:00:00+00:00",
            "status": "approved",
        }

    paid: dict[str, str | int] = {
        "payable_id": 7,
        "number": "000819",
        "amount": "5900.00",
        "payment_date": "2026-12-17",
    }
    above: Stored = (Rule.K5, CheckOutcome.fail, "price_above_contract", {})
    twice: Stored = (Rule.K7, CheckOutcome.fail, "same_number", earlier(theirs))
    case = a_case(session, ana.id, checks=(above, twice))
    query = select(CheckResult).where(CheckResult.run_id == case.current_run_id)
    rows = {row.rule: row for row in session.exec(query)}
    k5, k7 = rows[Rule.K5], rows[Rule.K7]
    k5.findings = [k5.findings[0] | {"contract_term_id": str(term.id)}]
    first = k7.findings[0]
    k7.findings = [first, first | {"found": earlier(own)}, first | {"found": paid}]
    session.add_all([k5, k7])
    session.commit()

    view = ana.case(case.id)
    contract, duplicate = view["checks"]

    assert [f["found"] for f in duplicate["findings"]] == [
        {"number": "000819"},
        earlier(own),
        paid,
    ]
    assert duplicate["findings"][0]["reason"] == "same_number"
    assert contract["findings"][0]["contract"]["case_id"] == str(theirs.id)
    for name in ("reviewer", "level_1", "level_2", "administrator"):
        seen = people[name].case(case.id)
        assert seen["checks"][1]["findings"][0]["found"] == earlier(theirs), name
        assert seen["seen_fingerprint"] == view["seen_fingerprint"], name
    session.refresh(k7)
    assert k7.findings[0]["found"] == earlier(theirs)


def test_the_passage_does_not_tell_the_status_of_a_hidden_case(
    session: Session,
    client: TestClient,
    sender: uuid.UUID,
    people: dict[str, Person],
) -> None:
    ana = Person(client, Role.sender)
    theirs = a_case(session, sender, checks=())
    own = a_case(session, ana.id, checks=())
    of_k7 = select(PolicyPassage).join(Policy).where(Policy.code == "POL-06")
    passages = {passage.section: passage for passage in session.exec(of_k7)}
    duplicate: Stored = (Rule.K7, CheckOutcome.fail, "same_number", {})
    case = a_case(session, ana.id, checks=(duplicate,))
    query = select(CheckResult).where(CheckResult.run_id == case.current_run_id)
    k7 = session.exec(query).one()
    stored = [
        k7.findings[0]
        | {
            "found": {"case_id": str(earlier.id), "number": "000819"},
            "passage_id": str(passages[section].id),
        }
        for earlier in (theirs, own)
        for section in ("3.1", "3.2")
    ]
    k7.findings = stored
    session.add(k7)
    session.commit()

    def written(*sections: str) -> list[tuple[str, str, str]]:
        return [(str(passages[s].id), s, passages[s].text) for s in sections]

    def shown(view: Any) -> list[tuple[str, str, str]]:
        found = [finding["passage"] for finding in view["checks"][0]["findings"]]
        return [(p["id"], p["section"], p["text"]) for p in found]

    view = ana.case(case.id)

    assert shown(view) == written("2.1", "2.2", "3.1", "3.2")
    for name in ("reviewer", "level_1", "level_2", "administrator"):
        seen = people[name].case(case.id)
        assert shown(seen) == written("3.1", "3.2", "3.1", "3.2"), name
        assert seen["seen_fingerprint"] == view["seen_fingerprint"], name
    session.refresh(k7)
    assert k7.findings == stored


@pytest.mark.parametrize("billed", [True, False])  # a payable of the number
@pytest.mark.parametrize(
    ("same_file", "beside", "statuses"),
    [
        (True, None, list(CaseStatus)),
        # With another hidden case of the same number, of another file
        (True, "theirs", list(CaseStatus)),
        # With the sender's own case of the same number, of another file
        (True, "own", list(CaseStatus)),
        # A case that was sent back does not count by its number
        (False, None, [s for s in CaseStatus if s != CaseStatus.sent_back]),
    ],
)
def test_a_hidden_case_looks_the_same_to_the_sender_in_every_status(
    session: Session,
    client: TestClient,
    sender: uuid.UUID,
    people: dict[str, Person],
    same_file: bool,
    beside: str | None,
    statuses: list[CaseStatus],
    billed: bool,
) -> None:
    ana = Person(client, Role.sender)
    # No supplier: the list and the view then have nothing to ask the ERP
    theirs = a_case(session, sender, checks=(), supplier=None)
    newer = a_case(session, sender, checks=(), supplier=None)
    own = a_case(session, ana.id, checks=(), supplier=None)
    case = a_case(session, ana.id, checks=(), supplier=None)
    of_k7 = select(PolicyPassage).join(Policy).where(Policy.code == "POL-06")
    passages = {
        p.section: {
            "id": str(p.id),
            "policy_code": "POL-06",
            "section": p.section,
            "text": p.text,
        }
        for p in session.exec(of_k7)
    }
    ids = {("POL-06", s): uuid.UUID(p["id"]) for s, p in passages.items()}
    sections = {passage: section for (_, section), passage in ids.items()}
    paid: dict[str, str | int] = {
        "payable_id": 7,
        "number": "000819",
        "amount": "5900.00",
        "payment_date": "2026-12-17",
    }
    payable = Payable.model_validate(
        paid | {"supplier_cnpj": VALE, "invoice_number": "000819", "order_number": None}
    )

    def checked(earlier: WorkCase, status: CaseStatus) -> list[tuple[Any, ...]]:
        """Stores what K7 gives with this earlier case, and gives it back."""
        fingerprint = ("f" if same_file else "0") * 64  # the case has "f"
        seen = other(
            id=earlier.id, status=status, number="000819", fingerprint=fingerprint
        )
        others = [seen]
        if beside:  # posted, and received after the one above
            second = newer if beside == "theirs" else own
            others.append(other(minutes=-30, id=second.id, number="000819"))
        payables = [payable] if billed else []
        output = check_k7(
            facts(case_id=case.id, other_cases=others, payables=payables, passages=ids)
        )
        assert case.current_run_id
        save_checks(session, case.current_run_id, {Rule.K7: output})
        session.commit()
        return [
            (f.reason, f.found, passages[sections[f.passage_id]])
            for f in output.findings
        ]

    def shown(person: Person) -> list[tuple[Any, ...]]:
        findings = person.case(case.id)["checks"][0]["findings"]
        return [(f["reason"], f["found"], f["passage"]) for f in findings]

    def listed(person: Person) -> list[str]:
        """The reasons in the row of the case, in the list of this person."""
        items = person.cases(page_size=100)["items"]
        (row,) = [item for item in items if item["id"] == str(case.id)]
        return [failed["reason"] for failed in row["reasons"]]

    first = "same_file" if same_file else "same_number"
    passage = passages["2.1" if same_file else "2.2"]
    hidden = [(first, {"number": "000819"}, passage)]
    in_the_row = [first]
    if billed:  # the payable stays, on the page and in the row
        hidden.append(("same_number", paid, passages["4.2"]))
        if same_file:
            in_the_row.append("same_number")
    for status in statuses:
        written = checked(theirs, status)
        # Sent back, the number finding names the newer case, when there is one
        both = same_file and (beside is not None or status != CaseStatus.sent_back)
        assert len(written) == 1 + both + billed, status
        assert shown(ana) == hidden, status
        assert listed(ana) == in_the_row, status
        for name in ("reviewer", "level_1", "level_2", "administrator"):
            assert shown(people[name]) == written, (name, status)
        if both:
            assert listed(people["reviewer"]) == ["same_file", "same_number"], status
        if not beside:
            written = checked(own, status)
            assert shown(ana) == written, status
            # The row drops the number of an own case too, to ask nothing per row
            assert listed(ana) == in_the_row, status


def test_the_erp_gives_the_supplier_name_and_the_payable(
    session: Session,
    sender: uuid.UUID,
    people: dict[str, Person],
    erp: ErpServer,  # noqa: ARG001
) -> None:
    empty_erp()  # a new ERP database holds the reference data
    with erp_database() as database:
        database.execute(
            "INSERT INTO erp.supplier (cnpj, name) VALUES (%s, %s)", [VALE, VALE_NAME]
        )
        database.execute(
            "INSERT INTO erp.payable (write_key, supplier_cnpj, invoice_number,"
            " amount, payment_date) VALUES ('k', %s, '000819', 5900, '2026-12-17')",
            [VALE],
        )
    case = a_case(session, sender, status=CaseStatus.posted)

    view = people["reviewer"].case(case.id)

    assert view["supplier_name"] == VALE_NAME
    assert view["payable"]["amount"] == "5900.00"
    assert people["reviewer"].cases()["items"][0]["supplier_name"] == VALE_NAME
