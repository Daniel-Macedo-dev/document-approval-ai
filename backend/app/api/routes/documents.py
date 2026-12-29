# ruff: noqa: ARG001  (the arguments are the contract; nothing reads them yet)
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Form, UploadFile
from fastapi.responses import FileResponse

from app.api.deps import get_current_user
from app.api.refusal import REFUSALS, RefusalRoute, not_built
from app.schemas.cases import DocumentAccepted
from app.statuses import DocumentType

router = APIRouter(
    prefix="/documents",
    tags=["documents"],
    route_class=RefusalRoute,
    dependencies=[Depends(get_current_user)],
    responses=REFUSALS,
)


@router.post("", status_code=201)
def upload_document(
    file: UploadFile, type: Annotated[DocumentType, Form()]
) -> DocumentAccepted:
    """
    Take a document from its sender, who states its type.
    """
    not_built()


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
def read_document_file(id: uuid.UUID) -> FileResponse:
    """
    Get the file of a document.
    """
    not_built()
