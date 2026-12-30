"""Cases stored in the database, and the facts gathered from them."""

import asyncio
import io
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import openpyxl
from sqlmodel import Session

from app.checks import Facts
from app.core.config import settings
from app.flow.facts import gather
from app.flow.store import save_reading
from app.models import Document, SheetLayout, WorkCase
from app.reading import Reading
from app.reading.sheet import read_header
from app.statuses import CaseStatus, DocumentType

WAIT_SECONDS = 60
# The column titles of a delivery sheet, whose columns code proposes as A, B and C
TITLES = ["Código", "Descrição", "Qtde entregue"]


def stored_case(
    session: Session,
    sender: uuid.UUID,
    reading: Reading | None,
    type: DocumentType = DocumentType.invoice,
    status: CaseStatus = CaseStatus.received,
    supplier_cnpj: str | None = None,
    content: bytes | None = None,
) -> WorkCase:
    """A committed case; with no reading, one that was not read yet. `content` is
    stored as its file: a test that gives it sets FILES_DIR (the fixture `files`).
    """
    document = Document(
        fingerprint=uuid.uuid4().hex * 2,
        type=type,
        file_name="documento.pdf",
        uploaded_by=sender,
        pages_received=1,
    )
    session.add(document)
    session.flush()
    if content is not None:
        (settings.FILES_DIR / document.fingerprint).write_bytes(content)
    case = WorkCase(document_id=document.id, status=status)
    session.add(case)
    session.flush()
    if reading:
        save_reading(session, case, document, reading, datetime.now(UTC))
    # The copied column is written after the reading, when the checks end
    case.supplier_cnpj = supplier_cnpj
    session.commit()
    return case


def workbook(*rows: Sequence[object], merged: Sequence[str] = ()) -> bytes:
    book = openpyxl.Workbook()
    for row in rows:
        book.worksheets[0].append(list(row))
    for cells in merged:
        book.worksheets[0].merge_cells(cells)
    content = io.BytesIO()
    book.save(content)
    return content.getvalue()


def sheet_file(quantity: int = 50, titles: Sequence[str] = TITLES) -> bytes:
    """A delivery sheet with one line of the story."""
    return workbook(titles, ["P-204", "Flange usinada", quantity])


def add_layout(
    session: Session,
    sender: uuid.UUID,
    supplier: str,
    content: bytes,
    **changes: str,
) -> None:
    """Confirms for a supplier the columns that code proposes for this file, with
    the changes.
    """
    header = read_header(content)
    assert header.columns
    layout = SheetLayout(
        supplier_cnpj=supplier,
        header_fingerprint=header.header_fingerprint,
        columns=header.columns.model_dump() | changes,
        confirmed_by=sender,
    )
    session.add(layout)
    session.commit()


def gathered(session: Session, case: WorkCase) -> Facts:
    return asyncio.run(asyncio.wait_for(gather(session, case), WAIT_SECONDS))
