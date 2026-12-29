"""Cases stored in the database, and the facts gathered from them."""

import asyncio
import uuid
from datetime import UTC, datetime

from sqlmodel import Session

from app.checks import Facts
from app.flow.facts import gather
from app.flow.store import save_reading
from app.models import Document, WorkCase
from app.reading import Reading
from app.statuses import CaseStatus, DocumentType

WAIT_SECONDS = 60


def stored_case(
    session: Session,
    sender: uuid.UUID,
    reading: Reading | None,
    type: DocumentType = DocumentType.invoice,
    status: CaseStatus = CaseStatus.received,
    supplier_cnpj: str | None = None,
) -> WorkCase:
    """A committed case; with no reading, one that was not read yet."""
    document = Document(
        fingerprint=uuid.uuid4().hex * 2,
        type=type,
        file_name="documento.pdf",
        uploaded_by=sender,
        pages_received=1,
    )
    session.add(document)
    session.flush()
    case = WorkCase(document_id=document.id, status=status)
    session.add(case)
    session.flush()
    if reading:
        save_reading(session, case, document, reading, datetime.now(UTC))
    # The copied column is written after the reading, when the checks end
    case.supplier_cnpj = supplier_cnpj
    session.commit()
    return case


def gathered(session: Session, case: WorkCase) -> Facts:
    return asyncio.run(asyncio.wait_for(gather(session, case), WAIT_SECONDS))
