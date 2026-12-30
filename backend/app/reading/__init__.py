"""What reading a document gives.

Invoices and delivery sheets are read, and of a contract its number, parties, validity
dates, payment term and price lines, but no clause of a line yet. A delivery sheet is
read by code, with the columns that code proposes; the model is asked only for a supplier
name, a sheet number, an order number or a delivery date that code leaves missing, never
for a quantity, and never when the columns are given. Amendments are not read yet.
"""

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
    # Imported here, as the readers need the types above
    from app.reading.contract import read_contract
    from app.reading.invoice import read_invoice
    from app.reading.sheet import read_sheet

    if type == DocumentType.delivery_sheet:
        return await read_sheet(content)
    if type == DocumentType.invoice:
        return await read_invoice(content)
    if type == DocumentType.contract:
        return await read_contract(content)
    raise NotImplementedError
