"""Stands where the model server would be, for the explanation."""

import asyncio
import json
from collections.abc import Callable
from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_ollama import ChatOllama

from app.core.config import settings


def fake_model(
    monkeypatch: pytest.MonkeyPatch,
    *texts: str,
    done_reason: str = "stop",
    seconds: float = 0,
    hold: Callable[[int], None] | None = None,
) -> list[str]:
    """Switches the model on and answers with these texts in turn, the last one
    from then on. `hold` is given the number of the call before it is answered.
    Gives the list of what was asked, rules and question, one entry a call.
    """
    asked: list[str] = []

    async def generate(
        _llm: ChatOllama, messages: list[BaseMessage], *_args: Any, **_kwargs: Any
    ) -> ChatResult:
        asked.append("\n".join(str(message.content) for message in messages))
        number = len(asked)
        if hold:
            await asyncio.to_thread(hold, number)
        await asyncio.sleep(seconds)
        content = json.dumps({"text": texts[min(number, len(texts)) - 1]})
        tokens = len(asked[number - 1]) // 3
        message = AIMessage(
            content=content,
            response_metadata={"done_reason": done_reason},
            usage_metadata={
                "input_tokens": tokens,
                "output_tokens": 50,
                "total_tokens": tokens + 50,
            },
        )
        return ChatResult(generations=[ChatGeneration(message=message)])

    monkeypatch.setattr(ChatOllama, "_agenerate", generate)
    monkeypatch.setattr(settings, "EXPLANATION_BY_MODEL", True)
    monkeypatch.setattr(settings, "MODEL_MODE", "live")
    return asked
