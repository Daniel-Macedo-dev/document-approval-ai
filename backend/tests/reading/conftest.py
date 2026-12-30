import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_ollama import ChatOllama

from app.core.config import settings
from app.reading import recordings
from tests.reading.pdfs import answer


@dataclass
class FakeModel:
    """Stands where the model server would be."""

    reply: dict[str, object] | str = field(default_factory=answer)
    # When given, one for each question in turn, in place of `reply` and `error`
    replies: list[dict[str, object] | str | Exception] = field(default_factory=list)
    done_reason: str = "stop"
    tokens_in: int | None = None
    error: Exception | None = None
    asked: list[list[BaseMessage]] = field(default_factory=list)


@pytest.fixture(autouse=True)
def model(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeModel:
    """No test of the reader reaches a server or writes into the repository."""
    fake = FakeModel()

    async def generate(
        _llm: ChatOllama, messages: list[BaseMessage], *_args: Any, **_kwargs: Any
    ) -> ChatResult:
        fake.asked.append(messages)
        reply: dict[str, object] | str | Exception = fake.error or fake.reply
        if fake.replies:  # a question with no reply of its own is a failed call
            reply = fake.replies[len(fake.asked) - 1]
        if isinstance(reply, Exception):
            raise reply
        content = reply if isinstance(reply, str) else json.dumps(reply)
        tokens = fake.tokens_in
        if tokens is None:
            tokens = sum(len(str(m.content)) for m in messages) // 3
        message = AIMessage(
            content=content,
            response_metadata={
                "done_reason": fake.done_reason,
                "total_duration": 2_500_000_000,
            },
            usage_metadata={
                "input_tokens": tokens,
                "output_tokens": 50,
                "total_tokens": tokens + 50,
            },
        )
        return ChatResult(generations=[ChatGeneration(message=message)])

    monkeypatch.setattr(ChatOllama, "_agenerate", generate)
    monkeypatch.setattr(settings, "MODEL_MODE", "live")
    monkeypatch.setattr(recordings, "DIRECTORY", tmp_path / "recordings")
    return fake
