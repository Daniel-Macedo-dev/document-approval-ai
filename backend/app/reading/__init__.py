"""What reading a document gives. Only invoices are read so far."""

from typing import Literal

from pydantic import BaseModel

from app.schemas.cases import HiddenText, ReadField
from app.statuses import DocumentType, RunStatus


class ReadingCall(BaseModel):
    """One call of the model during a reading."""

    step: str
    model: str
    tokens_in: int
    tokens_out: int
    latency_ms: int
    status: str


class Reading(BaseModel):
    status: Literal[RunStatus.done, RunStatus.model_error, RunStatus.reading_error]
    pages_received: int
    pages_read: int
    fields: list[ReadField]
    hidden_text: list[HiddenText]
    model: str
    prompt_version: str
    model_calls: list[ReadingCall]


async def read_document(content: bytes, type: DocumentType) -> Reading:
    """Reads the fields of a document from the bytes of its file.

    Raises nothing for a bad document: the status of the reading says it.
    """
    if type != DocumentType.invoice:
        raise NotImplementedError
    from app.reading.invoice import read_invoice  # it needs the types above

    return await read_invoice(content)
