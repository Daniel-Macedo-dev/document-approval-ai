"""The invoices of the story, sent through the API and moved by a real worker."""

import asyncio
import io
import json
import uuid
from decimal import Decimal
from typing import Any

import pypdfium2
from fastapi.testclient import TestClient
from sqlmodel import Session, text

from app import crud
from app.core.config import settings
from app.core.db import engine
from app.flow import tasks
from app.models import ContractTerm, Document, UserCreate, WorkCase
from app.reading import Reading
from app.schemas.cases import ReadField
from app.statuses import CaseStatus, DocumentType, FieldState, Role
from tests.checks import labelled
from tests.data import dataset
from tests.utils.erp import bounded, erp_database
from tests.utils.user import user_authentication_headers
from tests.utils.utils import random_email, random_lower_string

WAIT_SECONDS = 90
REASON = "Not as agreed"  # of a reject and of a send_back


def reading_of(name: str, **changes: str) -> Reading:
    """The truth file of an invoice, or of the `folder/name` that is given;
    `lines__1__item` changes `lines.1.item`.
    """
    reading = labelled.reading(name if "/" in name else f"invoices/{name}")
    new = {key.replace("__", "."): value for key, value in changes.items()}
    fields = {field.name: field for field in reading.fields}
    for key, value in new.items():
        fields[key] = ReadField(
            name=key,
            value=value,
            original_text=value,
            state=FieldState.found,
            page=1,
            boxes=None,
            cell=None,
        )
    reading.fields = list(fields.values())
    return reading


def a_pdf() -> bytes:
    """One empty page. No two are the same file."""
    document = pypdfium2.PdfDocument.new()
    document.new_page(595, 842)
    content = io.BytesIO()
    document.save(content)
    document.close()
    return content.getvalue() + f"\n%{uuid.uuid4().hex}".encode()


def sql(query: str, **values: object) -> list[tuple[Any, ...]]:
    """A statement of the test itself, made as the owner of the database."""
    with Session(engine) as session:
        session.connection().execute(text("SET LOCAL lock_timeout = '10s'"))
        # Where the flow tests run as the application, only the owner may
        # TRUNCATE, or see what the other sessions wait for
        session.connection().execute(text("SET LOCAL ROLE NONE"))
        result = session.connection().execute(text(query), values)
        rows = [tuple(row) for row in result] if result.returns_rows else []
        session.commit()
        return rows


def empty_cases() -> None:
    sql("TRUNCATE document, work_case, sheet_layout, procrastinate_jobs CASCADE")
    sql("TRUNCATE checkpoints, checkpoint_blobs, checkpoint_writes")


def store_contracts(owner: uuid.UUID) -> None:
    """The approved contracts of the reference data, which K5 and K8 need."""
    rows = json.loads((dataset.DATA / "reference/contract_terms.json").read_text())
    cases: dict[tuple[str, int], uuid.UUID] = {}
    with Session(engine) as session:
        for row in rows:
            key = (row["contract_number"], row["amendment_number"])
            if key not in cases:
                document = Document(
                    fingerprint=uuid.uuid4().hex * 2,
                    type=DocumentType.amendment if key[1] else DocumentType.contract,
                    file_name="contrato.pdf",
                    uploaded_by=owner,
                    number=key[0],
                    pages_received=1,
                )
                session.add(document)
                session.flush()
                case = WorkCase(
                    document_id=document.id,
                    status=CaseStatus.approved,
                    supplier_cnpj=row["supplier_cnpj"],
                )
                session.add(case)
                session.flush()
                cases[key] = case.id
            price = row.get("max_price")
            values = row | {"max_price": None if price is None else Decimal(price)}
            session.add(ContractTerm.model_validate(values | {"case_id": cases[key]}))
        session.commit()


def run_jobs() -> None:
    """A real worker takes every job that is due, then stops."""

    async def work() -> None:
        async with tasks.app.open_async():
            await tasks.app.run_worker_async(
                wait=False, listen_notify=False, install_signal_handlers=False
            )

    bounded(lambda: asyncio.run(work()), WAIT_SECONDS)


def recover() -> None:
    """One turn of the periodic job."""

    async def turn() -> None:
        async with tasks.app.open_async():
            await tasks.recover(0)

    bounded(lambda: asyncio.run(turn()), WAIT_SECONDS)


def payables() -> list[tuple[Any, ...]]:
    with erp_database() as database:
        return database.execute(
            "SELECT write_key, amount::text, payment_date::text, order_number"
            " FROM erp.payable ORDER BY payable_id"
        ).fetchall()


def denials(case_id: str) -> list[str]:
    query = "SELECT reason FROM denied_attempt WHERE case_id = :id ORDER BY at"
    return [reason for (reason,) in sql(query, id=case_id)]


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
        url = f"{settings.API_V1_STR}{path}"
        return self.client.get(url, headers=self.headers, params=params)

    def case(self, case_id: str) -> Any:
        r = self.get(f"/cases/{case_id}")
        assert r.status_code == 200, r.text
        return r.json()

    def approve(
        self, case_id: str, seen: str | None = None, action: str = "approve"
    ) -> Any:
        """A decision, `approve` unless said; the others are sent with a reason."""
        if seen is None:
            answer = self.get(f"/cases/{case_id}")
            seen = answer.json().get("seen_fingerprint", "none")
        body = {"action": action, "seen_fingerprint": seen}
        if action != "approve":
            body["reason"] = REASON
        return self.decide(case_id, body)

    def decide(self, case_id: str, body: dict[str, Any]) -> Any:
        url = f"{settings.API_V1_STR}/cases/{case_id}/decisions"
        return self.client.post(url, headers=self.headers, json=body)

    def upload(self, content: bytes, type: DocumentType = DocumentType.invoice) -> Any:
        return self.client.post(
            f"{settings.API_V1_STR}/documents",
            headers=self.headers,
            files={"file": ("documento.pdf", content, "application/pdf")},
            data={"type": type},
        )


class Readings:
    """What the reader answers for each file that was sent: no model is called."""

    def __init__(self) -> None:
        self.by_content: dict[bytes, Reading] = {}

    async def read(self, content: bytes, type: DocumentType) -> Reading:  # noqa: ARG002
        return self.by_content[content]

    def send(
        self,
        person: Person,
        reading: Reading,
        type: DocumentType = DocumentType.invoice,
    ) -> str:
        content = a_pdf()
        self.by_content[content] = reading
        r = person.upload(content, type)
        assert r.status_code == 201, r.text
        case_id: str = r.json()["case_id"]
        return case_id
