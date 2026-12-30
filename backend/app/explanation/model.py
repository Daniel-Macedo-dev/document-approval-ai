"""The explanation that the local model writes (docs/EXPLANATION.md)."""

import asyncio
import logging

from pydantic import BaseModel, ConfigDict

from app.core.config import settings
from app.explanation.code import facts
from app.explanation.guard import refusals
from app.reading import ReadingCall
from app.reading.answer import ask
from app.schemas.cases import CaseCheck, Explanation
from app.statuses import CheckOutcome

logger = logging.getLogger(__name__)

STEP = "explanation"
TIMEOUT_SECONDS: float = 120  # for the whole call
RULES = """\
You write, in Brazilian Portuguese, why a case needs a person. The facts are \
between <document> and </document>, one sentence a line, and the policy and \
section of each one follow it in brackets.

Rules:
- First write every fact sentence, in order, word for word, without the brackets.
- Then write one last sentence: \
"Vale a POL-07, seção 3.2: uma pessoa precisa decidir.", with the policy and \
section in the brackets of the last fact that has them.
- Never leave a fact out. Add nothing else.
- Plain sentences: no list, no heading, no formatting.
"""
QUESTION = "Write the explanation from the facts below."


class ExplanationAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str


def question_of(checks: list[CaseCheck]) -> str:
    return "\n".join(facts(checks))


def by_model(
    checks: list[CaseCheck], coded: Explanation, *, heard: list[str] | None = None
) -> tuple[Explanation, ReadingCall]:
    """The text of the model when the guard proves it, else `coded`, which is what
    `explain(checks)` gave. `heard` is given the model's text, refused or not.
    """
    asked = ask(
        question_of(checks),
        ExplanationAnswer,
        rules=RULES,
        question=QUESTION,
        step=STEP,
    )
    try:
        answer, call = asyncio.run(asyncio.wait_for(asked, TIMEOUT_SECONDS))
    except TimeoutError:
        call = ReadingCall(
            step=STEP,
            model=settings.MODEL_NAME,
            tokens_in=0,
            tokens_out=0,
            latency_ms=int(TIMEOUT_SECONDS * 1000),
            status="the model took too long",
        )
        logger.warning("%s: %s", STEP, call.status)
        return coded, call
    if answer is None:
        return coded, call
    text = answer.text.replace("\x00", "").strip()  # the database cannot hold a NUL
    if heard is not None:
        heard.append(text)
    # Proved against what the model was told: not what a check that passed holds
    failed = [check for check in checks if check.result != CheckOutcome.pass_]
    if broken := refusals(text, failed, coded.passages):
        call.status = f"refused by the guard: {', '.join(broken)}"
        logger.warning("%s: %s", STEP, call.status)  # never the refused text
        return coded, call
    return Explanation(text=text, source="model", passages=coded.passages), call
