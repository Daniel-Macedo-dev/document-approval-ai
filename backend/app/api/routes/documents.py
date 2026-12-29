import os
import threading
import uuid
from hashlib import sha256
from tempfile import NamedTemporaryFile
from typing import Annotated

import pypdfium2  # type: ignore[import-untyped]
from fastapi import APIRouter, Depends, Form, UploadFile
from fastapi.responses import FileResponse

from app.api.deps import CurrentUser, SessionDep, get_current_user
from app.api.refusal import REFUSALS, RefusalRoute, Refused
from app.core.config import settings
from app.flow.tasks import queue_case
from app.models import Document, WorkCase
from app.schemas.cases import DocumentAccepted
from app.schemas.errors import RefusalCode
from app.statuses import DocumentType, Role

router = APIRouter(
    prefix="/documents",
    tags=["documents"],
    route_class=RefusalRoute,
    dependencies=[Depends(get_current_user)],
    responses=REFUSALS,
)

PDFIUM = threading.Lock()  # PDFium is not safe to call from two threads


def _pages(content: bytes) -> int:
    """The pages of a PDF, or 0 when the bytes are not one."""
    if not content.startswith(b"%PDF-"):
        return 0
    with PDFIUM:
        try:
            pdf = pypdfium2.PdfDocument(content)
        except pypdfium2.PdfiumError:
            return 0
        pages = len(pdf)
        pdf.close()
    return pages


def _keep(content: bytes, name: str) -> None:
    """Writes the file whole or not at all."""
    settings.FILES_DIR.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=settings.FILES_DIR, delete=False) as temporary:
        temporary.write(content)
    os.replace(temporary.name, settings.FILES_DIR / name)


@router.post("", status_code=201)
def upload_document(
    file: UploadFile,
    type: Annotated[DocumentType, Form()],
    session: SessionDep,
    user: CurrentUser,
) -> DocumentAccepted:
    """
    Take a document from its sender, who states its type.
    """
    content = file.file.read()
    pages = _pages(content)
    if not pages:
        raise Refused(RefusalCode.unsafe_file, "Only a PDF can be sent.")
    fingerprint = sha256(content).hexdigest()
    _keep(content, fingerprint)
    document = Document(
        fingerprint=fingerprint,
        type=type,
        file_name=file.filename or "document.pdf",
        uploaded_by=user.id,
        pages_received=pages,
    )
    session.add(document)
    session.flush()
    case = WorkCase(document_id=document.id)
    session.add(case)
    session.commit()
    queue_case(case.id)
    return DocumentAccepted(case_id=case.id)


@router.get(
    "/{id}/file",
    response_class=FileResponse,
    responses={
        200: {
            "description": "The file as it was sent",
            "content": {
                "application/octet-stream": {
                    "schema": {"type": "string", "format": "binary"}
                }
            },
        }
    },
)
def read_document_file(
    id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> FileResponse:
    """
    Get the file of a document.
    """
    document = session.get(Document, id)
    # A sender sees their own files only; the other roles decide or manage
    if document and (user.role != Role.sender or document.uploaded_by == user.id):
        path = settings.FILES_DIR / document.fingerprint
        if path.is_file():
            return FileResponse(
                path, media_type="application/pdf", filename=document.file_name
            )
    raise Refused(RefusalCode.not_found, "There is no such document.")
