"""Reads an invoice: text of the PDF, one question to the model, check of each value."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from itertools import groupby
from typing import Literal

from app.core.config import settings
from app.reading import Reading, ReadingCall
from app.reading.answer import PROMPT_VERSION, InvoiceAnswer, ask
from app.reading.fields import locate
from app.reading.pdf import Document, extract
from app.reading.search import Text
from app.schemas.cases import ReadField
from app.statuses import RunStatus

logger = logging.getLogger(__name__)


async def read_invoice(content: bytes) -> Reading:
    return await read_pdf(
        content, lambda text: ask(text, InvoiceAnswer), locate, PROMPT_VERSION
    )


async def read_pdf[Answer](
    content: bytes,
    ask_model: Callable[[str], Awaitable[tuple[Answer | None, ReadingCall]]],
    check: Callable[[Answer, Text], list[ReadField]],
    version: str,
) -> Reading:
    """The steps of every PDF: its visible text, the question, the checked fields."""
    try:
        document = await asyncio.to_thread(extract, content)
    except Exception:  # whatever is wrong with the file, the status says it
        logger.warning("A file could not be read", exc_info=True)
        document = Document(0, [], [])

    status: Literal[RunStatus.done, RunStatus.model_error, RunStatus.reading_error]
    status = RunStatus.reading_error
    fields: list[ReadField] = []
    calls: list[ReadingCall] = []
    if document.words:
        # One line for each baseline, in the order of the file
        lines = groupby(document.words, key=lambda w: (w.page, round(w.chars[0].y)))
        text = "\n".join(" ".join(word.text for word in line) for _, line in lines)
        answer, call = await ask_model(text)
        calls.append(call)
        status = RunStatus.model_error
        if answer is not None:
            status = RunStatus.done
            fields = check(answer, Text(document.words))
    return Reading(
        status=status,
        pages_received=document.pages_received,
        pages_read=document.pages_read,
        fields=fields,
        hidden_text=document.hidden,
        model=settings.MODEL_NAME,
        prompt_version=version,
        model_calls=calls,
    )
