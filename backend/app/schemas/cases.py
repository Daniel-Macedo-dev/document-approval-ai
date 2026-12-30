"""Documents and cases."""

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from app.schemas.common import Money
from app.statuses import (
    Action,
    CaseStatus,
    CheckOutcome,
    DocumentType,
    FieldState,
    Reason,
    Rule,
    RunStatus,
)
from app.truth import SheetColumns


class DocumentAccepted(BaseModel):
    case_id: uuid.UUID


class Person(BaseModel):
    id: uuid.UUID
    name: str | None


class ReadField(BaseModel):
    """One extracted field, as the reader gives it and the screen shows it."""

    name: str  # one of app.truth.FIELD_NAMES
    value: str | None
    original_text: str | None
    state: FieldState
    page: int | None
    boxes: list[list[float]] | None  # [left, bottom, right, top] in PDF points
    cell: str | None  # in a sheet, in place of boxes


class HiddenText(BaseModel):
    page: int
    words: str


class Passage(BaseModel):
    id: uuid.UUID
    policy_code: str
    section: str
    text: str


class FindingContract(BaseModel):
    case_id: uuid.UUID
    number: str
    amendment_number: int
    clause: str | None
    page: int | None


class CaseFinding(BaseModel):
    """app.statuses.Finding with the passage and the contract written out."""

    reason: Reason | None
    expected: dict[str, str | StrictInt]
    found: dict[str, str | StrictInt]
    difference: dict[str, str | StrictInt]
    fields: list[str]
    passage: Passage
    contract: FindingContract | None


class CaseCheck(BaseModel):
    rule: Rule
    result: CheckOutcome
    findings: list[CaseFinding]


class CaseDocument(BaseModel):
    id: uuid.UUID
    type: DocumentType
    number: str | None
    file_name: str
    pages_received: int
    pages_read: int | None


class Explanation(BaseModel):
    text: str
    source: Literal["model", "code"]
    passages: list[Passage]


class CaseRun(BaseModel):
    status: RunStatus
    model: str
    started_at: datetime
    finished_at: datetime | None


class CasePayable(BaseModel):
    payable_id: int
    amount: Money
    payment_date: date


class CaseSheetColumns(SheetColumns):
    confirmed: bool


class Case(BaseModel):
    id: uuid.UUID
    status: CaseStatus
    sender: Person
    received_at: datetime
    supplier_cnpj: str | None
    supplier_name: str | None
    order_number: str | None
    total: Money | None
    document: CaseDocument
    fields: list[ReadField]
    checks: list[CaseCheck]  # in order, K1 to K8
    hidden_text: list[HiddenText]
    explanation: Explanation | None
    run: CaseRun | None
    payable: CasePayable | None
    sheet_columns: CaseSheetColumns | None  # delivery sheets only
    seen_fingerprint: str  # calculated by the server from what the person sees
    allowed_actions: list[Action]  # what this person may do now


class FailedCheck(BaseModel):
    """A check that is not a pass."""

    rule: Rule
    reason: Reason


class CaseRow(BaseModel):
    id: uuid.UUID
    status: CaseStatus
    type: DocumentType
    number: str | None
    supplier_name: str | None
    total: Money | None
    sender: Person
    received_at: datetime
    reasons: list[FailedCheck]


class CaseList(BaseModel):
    items: list[CaseRow]  # newest first
    total: int  # cases that match, not money
    page: int
    page_size: int


class DecisionCreate(BaseModel):
    action: Action
    reason: str | None = None
    seen_fingerprint: str


class SheetColumnsUpdate(BaseModel):
    columns: SheetColumns
    seen_fingerprint: str


class HistoryEntry(BaseModel):
    model_config = ConfigDict(validate_by_name=True, serialize_by_alias=True)

    at: datetime
    person: str | None  # a name, never an e-mail
    actor: Literal["person", "platform", "unknown"]
    event: Literal["received", "status_changed", "decision", "denied"]
    from_status: CaseStatus | None = Field(alias="from")
    to_status: CaseStatus | None = Field(alias="to")
    action: Action | None
    reason: str | None
