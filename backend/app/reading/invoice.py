"""Reads an invoice: text of the PDF, one question to the model for each page, the
answers joined, check of each value."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from itertools import groupby
from typing import Literal

from app.core.config import settings
from app.reading import Reading, ReadingCall
from app.reading.answer import PROMPT_VERSION, InvoiceAnswer, ask
from app.reading.fields import _field, _key, locate
from app.reading.pdf import Document, extract
from app.reading.search import Text
from app.schemas.cases import ReadField
from app.statuses import RunStatus

logger = logging.getLogger(__name__)

_LISTS = ("lines", "due_dates", "order_numbers")


def _join(answers: list[InvoiceAnswer]) -> tuple[InvoiceAnswer, set[str]]:
    """The answers about the pages as one, and the names of the fields in doubt:
    those for which two pages give different values. Such a field gets no value."""
    joined: dict[str, object] = {
        name: [item for answer in answers for item in getattr(answer, name)]
        for name in _LISTS
    }
    doubted: set[str] = set()
    for name in InvoiceAnswer.model_fields.keys() - set(_LISTS):
        given = [(getattr(answer, name) or "").strip() for answer in answers]
        values = [value for value in given if value]
        # `_key` drops the minus sign, which would make two amounts one
        amount = name in ("freight", "other_charges", "taxes", "discount", "total")
        compared = {
            (amount and ("-" in value or "\u2212" in value), _key(name, value))
            for value in values
        }
        if len(compared) > 1:
            doubted.add(name)
        joined[name] = values[0] if values and name not in doubted else None
    return InvoiceAnswer.model_validate(joined), doubted


async def read_invoice(content: bytes) -> Reading:
    return await read_pdf(
        content,
        lambda text: ask(text, InvoiceAnswer),
        locate,
        PROMPT_VERSION,
        join=_join,
    )


async def read_pdf[Answer](
    content: bytes,
    ask_model: Callable[[str], Awaitable[tuple[Answer | None, ReadingCall]]],
    check: Callable[[Answer, Text], list[ReadField]],
    version: str,
    *,
    join: Callable[[list[Answer]], tuple[Answer, set[str]]] | None = None,
) -> Reading:
    """The steps of every PDF: its visible text, the question, the checked fields.

    With `join` there is one question for each page with visible words, and only
    the pages that got an answer count as read."""
    try:
        document = await asyncio.to_thread(extract, content)
    except Exception:  # whatever is wrong with the file, the status says it
        logger.warning("A file could not be read", exc_info=True)
        document = Document(0, [], [])

    status: Literal[RunStatus.done, RunStatus.model_error, RunStatus.reading_error]
    status = RunStatus.reading_error
    fields: list[ReadField] = []
    calls: list[ReadingCall] = []
    pages_read = document.pages_read
    if document.words:
        parts = [document.words]
        if join:
            pages = groupby(document.words, key=lambda w: w.page)
            parts = [list(words) for _, words in pages]
        answers: list[Answer] = []
        for words in parts:
            # One line for each baseline, in the order of the file
            lines = groupby(words, key=lambda w: (w.page, round(w.chars[0].y)))
            text = "\n".join(" ".join(word.text for word in line) for _, line in lines)
            answer, call = await ask_model(text)
            calls.append(call)
            if answer is None:  # no other try, and no later page is asked
                break
            answers.append(answer)
        if join:
            pages_read = len(answers)
        status = RunStatus.model_error
        if len(answers) == len(parts):
            status = RunStatus.done
            whole, doubted = answers[0], set[str]()
            if join:
                whole, doubted = join(answers)
            # After the check, so that nothing in it fills a field in doubt again
            fields = [
                _field(f.name, None, None, True) if f.name in doubted else f
                for f in check(whole, Text(document.words))
            ]
    return Reading(
        status=status,
        pages_received=document.pages_received,
        pages_read=pages_read,
        fields=fields,
        hidden_text=document.hidden,
        model=settings.MODEL_NAME,
        prompt_version=version,
        model_calls=calls,
    )
