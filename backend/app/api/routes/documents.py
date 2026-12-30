import logging
import os
import uuid
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated

from fastapi import APIRouter, Depends, Form, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.exc import IntegrityError
from sqlmodel import func, select

from app.api.deps import CurrentUser, SessionDep, get_current_user
from app.api.refusal import REFUSALS, RefusalRoute, Refused
from app.core.config import settings
from app.flow.tasks import queue_case
from app.models import Document, WorkCase
from app.reading import safety
from app.schemas.cases import DocumentAccepted
from app.schemas.errors import RefusalCode
from app.statuses import DocumentType, Role

logger = logging.getLogger(__name__)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

router = APIRouter(
    prefix="/documents",
    tags=["documents"],
    route_class=RefusalRoute,
    dependencies=[Depends(get_current_user)],
    responses=REFUSALS,
)


def _keep(content: bytes, name: str) -> None:
    """Writes the file whole or not at all."""
    settings.FILES_DIR.mkdir(parents=True, exist_ok=True)
    temporary = NamedTemporaryFile(dir=settings.FILES_DIR, delete=False)
    try:
        with temporary:
            temporary.write(content)
        os.replace(temporary.name, settings.FILES_DIR / name)
    finally:
        Path(temporary.name).unlink(missing_ok=True)  # gone already if renamed


def _take_turns(session: SessionDep, fingerprint: str) -> None:
    """Holds, until the transaction ends, the others that write or remove this file."""
    key = func.hashtextextended(fingerprint, 0)
    session.exec(select(func.pg_advisory_xact_lock(key)))


def _remove_unused(session: SessionDep, fingerprint: str) -> None:
    """Removes the file, unless a document is kept in it."""
    _take_turns(session, fingerprint)
    of_it = select(Document.id).where(Document.fingerprint == fingerprint).limit(1)
    if session.exec(of_it).first() is None:
        (settings.FILES_DIR / fingerprint).unlink(missing_ok=True)
    session.commit()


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
    # One byte over the limit is enough to know that a file is too large
    content = file.file.read(settings.UPLOAD_MAX_BYTES + 1)
    extension = "xlsx" if type == DocumentType.delivery_sheet else "pdf"
    file_name = file.filename or f"document.{extension}"
    user_id = user.id
    # An upload can wait long for its turn: it holds no database connection then
    session.close()
    try:
        pages = safety.check(content, type, file_name)
    except safety.Unsafe as refusal:
        raise Refused(RefusalCode.unsafe_file, str(refusal))
    fingerprint = sha256(content).hexdigest()
    # Until the row is committed, no refused upload of the same bytes removes the file
    _take_turns(session, fingerprint)
    _keep(content, fingerprint)
    document = Document(
        fingerprint=fingerprint,
        type=type,
        file_name=file_name,
        uploaded_by=user_id,
        pages_received=pages,
    )
    try:
        session.add(document)
        session.flush()
        case = WorkCase(document_id=document.id)
        session.add(case)
        case_id = case.id  # the commit expires the object
        session.commit()
    except IntegrityError:  # such as an account deleted while the file was checked
        session.rollback()
        _remove_unused(session, fingerprint)
        raise Refused(RefusalCode.not_allowed, "The document could not be stored.")
    try:
        queue_case(case_id)
    except Exception:  # the upload is stored, and `recover` queues a received case
        logger.exception("Case %s: stored, but not queued", case_id)
    return DocumentAccepted(case_id=case_id)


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
            sheet = document.type == DocumentType.delivery_sheet
            media_type = XLSX if sheet else "application/pdf"
            return FileResponse(
                path, media_type=media_type, filename=document.file_name
            )
    raise Refused(RefusalCode.not_found, "There is no such document.")
