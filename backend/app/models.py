import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal, Self

from pgvector.sqlalchemy import Vector
from pydantic import EmailStr, ValidationInfo, field_validator, model_validator
from sqlalchemy import (
    CheckConstraint,
    Enum,
    ForeignKeyConstraint,
    Numeric,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import DateTime, Field, SQLModel

from app.statuses import (
    Action,
    CaseStatus,
    CheckOutcome,
    DocumentType,
    FieldState,
    Role,
    Rule,
    RunStatus,
)

TIMESTAMP = DateTime(timezone=True)


def get_datetime_utc() -> datetime:
    return datetime.now(UTC)


def _codes(vocabulary: type[StrEnum], name: str) -> Enum:
    """A VARCHAR column that the database limits to the codes of a vocabulary."""
    return Enum(
        vocabulary,
        name=name,
        native_enum=False,
        create_constraint=True,
        values_callable=lambda members: [member.value for member in members],
    )


# Shared properties
class UserBase(SQLModel):
    email: EmailStr = Field(unique=True, index=True, max_length=255)
    is_active: bool = True
    full_name: str | None = Field(default=None, max_length=255)


# Properties to receive via API on creation
class UserCreate(UserBase):
    password: str = Field(min_length=8, max_length=128)
    role: Role = Role.sender
    approval_level: Literal[1, 2] | None = None

    @model_validator(mode="after")
    def level_fits_the_role(self) -> Self:
        if (self.role == Role.approver) != (self.approval_level is not None):
            raise ValueError("An approver, and nobody else, has an approval level")
        return self


# Properties to receive via API on update, all are optional
class UserUpdate(SQLModel):
    email: EmailStr | None = Field(default=None, max_length=255)
    is_active: bool | None = None
    full_name: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, min_length=8, max_length=128)
    role: Role | None = None
    approval_level: Literal[1, 2] | None = None

    @field_validator("role", "is_active", "email", "password")
    @classmethod
    def is_not_emptied(cls, value: object, info: ValidationInfo) -> object:
        # Runs only for a field that was sent: it may be left out, not be null
        if value is None:
            raise ValueError(f"{info.field_name} cannot be null")
        return value


class UserUpdateMe(SQLModel):
    full_name: str | None = Field(default=None, max_length=255)
    email: EmailStr | None = Field(default=None, max_length=255)

    @field_validator("email")
    @classmethod
    def email_is_not_emptied(cls, email: str | None) -> str:
        if email is None:
            raise ValueError("email cannot be null")
        return email


class UpdatePassword(SQLModel):
    current_password: str = Field(min_length=8, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


# Database model, database table inferred from class name
class User(UserBase, table=True):
    __table_args__ = (
        # IS NOT NULL, because a check lets NULL IN (1, 2) pass
        CheckConstraint(
            "(role = 'approver' AND approval_level IS NOT NULL "
            "AND approval_level IN (1, 2)) "
            "OR (role <> 'approver' AND approval_level IS NULL)",
            name="ck_user_approval_level",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    hashed_password: str
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )
    role: Role = Field(
        default=Role.sender,
        sa_type=_codes(Role, "ck_user_role"),
        sa_column_kwargs={"server_default": Role.sender.value},
    )
    approval_level: int | None = None


# Properties to return via API, id is always required
class UserPublic(UserBase):
    id: uuid.UUID
    created_at: datetime | None = None


class UsersPublic(SQLModel):
    data: list[UserPublic]
    count: int


# Generic message
class Message(SQLModel):
    message: str


# JSON payload containing access token
class Token(SQLModel):
    access_token: str
    token_type: str = "bearer"


# Contents of JWT token
class TokenPayload(SQLModel):
    sub: str | None = None


class Record(SQLModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)


class Document(Record, table=True):
    fingerprint: str = Field(max_length=64, index=True)  # SHA-256 of the file
    type: DocumentType = Field(sa_type=_codes(DocumentType, "ck_document_type"))
    file_name: str
    uploaded_by: uuid.UUID = Field(foreign_key="user.id", ondelete="RESTRICT")
    received_at: datetime = Field(default_factory=get_datetime_utc, sa_type=TIMESTAMP)
    number: str | None = None
    pages_received: int
    pages_read: int | None = None


class WorkCase(Record, table=True):
    __tablename__ = "work_case"
    # A case and its runs point at each other, so this key is added afterwards
    __table_args__ = (
        ForeignKeyConstraint(
            ["current_run_id"],
            ["run.id"],
            name="fk_work_case_current_run_id",
            use_alter=True,
        ),
    )

    document_id: uuid.UUID = Field(foreign_key="document.id", unique=True)
    status: CaseStatus = Field(
        default=CaseStatus.received,
        sa_type=_codes(CaseStatus, "ck_work_case_status"),
    )
    current_run_id: uuid.UUID | None = None
    # These three are copied from the current run when its checks end
    supplier_cnpj: str | None = Field(default=None, max_length=14, index=True)
    order_number: str | None = Field(default=None, index=True)  # normalised
    total: Decimal | None = Field(default=None, sa_type=Numeric(14, 2))


class Run(Record, table=True):
    case_id: uuid.UUID = Field(foreign_key="work_case.id")
    model: str
    prompt_version: str
    started_at: datetime = Field(default_factory=get_datetime_utc, sa_type=TIMESTAMP)
    finished_at: datetime | None = Field(default=None, sa_type=TIMESTAMP)
    status: RunStatus = Field(sa_type=_codes(RunStatus, "ck_run_status"))
    # {"page": int, "words": str}
    hidden_text: list[dict[str, Any]] = Field(default_factory=list, sa_type=JSONB)
    # {"text": str, "source": "model" or "code", "passages": cited passages}
    explanation: dict[str, Any] | None = Field(
        default=None, sa_type=JSONB(none_as_null=True)
    )


class ExtractedField(Record, table=True):
    __tablename__ = "extracted_field"

    run_id: uuid.UUID = Field(foreign_key="run.id")
    field: str
    original_text: str | None = None
    value: str | None = None
    page: int | None = None
    state: FieldState = Field(sa_type=_codes(FieldState, "ck_extracted_field_state"))
    # [left, bottom, right, top] in PDF points, origin at the bottom left
    boxes: list[list[float]] | None = Field(
        default=None, sa_type=JSONB(none_as_null=True)
    )
    cell: str | None = None  # in a sheet, in place of boxes


class ContractTerm(Record, table=True):
    __tablename__ = "contract_term"
    __table_args__ = (
        CheckConstraint(
            "(item IS NULL) = (max_price IS NULL)", name="ck_contract_term_item_price"
        ),
    )

    case_id: uuid.UUID = Field(foreign_key="work_case.id")
    supplier_cnpj: str = Field(max_length=14)
    contract_number: str
    amendment_number: int  # 0 is the original contract
    item: str | None = None
    max_price: Decimal | None = Field(default=None, sa_type=Numeric(14, 4))
    valid_from: date
    valid_until: date | None = None
    payment_term_days: int | None = None
    clause: str | None = None
    page: int | None = None


class Policy(Record, table=True):
    __table_args__ = (UniqueConstraint("code", "version"),)

    code: str
    version: str
    title: str


class PolicyPassage(Record, table=True):
    __tablename__ = "policy_passage"
    __table_args__ = (UniqueConstraint("policy_id", "section"),)

    policy_id: uuid.UUID = Field(foreign_key="policy.id")
    section: str
    page: int | None = None
    text: str
    vector: list[float] | None = Field(default=None, sa_type=Vector(768))


class PolicyLimit(SQLModel, table=True):
    __tablename__ = "policy_limit"

    code: str = Field(primary_key=True)
    value: Decimal = Field(sa_type=Numeric(14, 2))
    passage_id: uuid.UUID = Field(foreign_key="policy_passage.id", ondelete="RESTRICT")


class CheckResult(Record, table=True):
    __tablename__ = "check_result"
    __table_args__ = (
        UniqueConstraint("run_id", "rule"),
        CheckConstraint(
            "jsonb_array_length(findings) > 0", name="ck_check_result_findings"
        ),
    )

    run_id: uuid.UUID = Field(foreign_key="run.id")
    rule: Rule = Field(sa_type=_codes(Rule, "ck_check_result_rule"))
    result: CheckOutcome = Field(sa_type=_codes(CheckOutcome, "ck_check_result_result"))
    # Each one is a Finding of app.statuses, dumped in JSON mode
    findings: list[dict[str, Any]] = Field(sa_type=JSONB)


class Decision(Record, table=True):
    case_id: uuid.UUID = Field(foreign_key="work_case.id")
    action: Action = Field(sa_type=_codes(Action, "ck_decision_action"))
    reason: str | None = None
    person_id: uuid.UUID = Field(foreign_key="user.id", ondelete="RESTRICT")
    decided_at: datetime = Field(default_factory=get_datetime_utc, sa_type=TIMESTAMP)
    seen_fingerprint: str  # of what the person saw


class ModelCall(Record, table=True):
    __tablename__ = "model_call"

    run_id: uuid.UUID = Field(foreign_key="run.id")
    step: str
    model: str
    tokens_in: int
    tokens_out: int
    cost: Decimal = Field(sa_type=Numeric(14, 2))
    latency_ms: int
    status: str


class DeniedAttempt(Record, table=True):
    __tablename__ = "denied_attempt"

    at: datetime = Field(default_factory=get_datetime_utc, sa_type=TIMESTAMP)
    person_id: uuid.UUID = Field(foreign_key="user.id", ondelete="RESTRICT")
    action: str
    case_id: uuid.UUID | None = Field(default=None, foreign_key="work_case.id")
    reason: str


class SheetLayout(Record, table=True):
    __tablename__ = "sheet_layout"
    __table_args__ = (UniqueConstraint("supplier_cnpj", "header_fingerprint"),)

    supplier_cnpj: str = Field(max_length=14)
    header_fingerprint: str  # of the normalised column titles
    # The same shape as `columns` in a truth file: SheetColumns of app.truth
    columns: dict[str, Any] = Field(sa_type=JSONB)
    confirmed_by: uuid.UUID = Field(foreign_key="user.id", ondelete="RESTRICT")
    confirmed_at: datetime = Field(default_factory=get_datetime_utc, sa_type=TIMESTAMP)
