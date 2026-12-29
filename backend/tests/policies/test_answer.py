"""The sentence that answers a question, proven to be in a passage. No model."""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_ollama import ChatOllama
from sqlmodel import Session

from app import policies
from app.core.config import settings
from app.reading import recordings
from tests.policies.conftest import set_vectors, vector

QUESTION = "Posso pagar mais que o preço do contrato?"
SENTENCE = "nenhum centavo acima do preço contratado é aceito"


@dataclass
class FakeModel:
    """Stands where the model server would be."""

    reply: dict[str, object] | str = field(default_factory=lambda: {"quote": None})
    done_reason: str = "stop"
    tokens_in: int | None = None
    error: Exception | None = None
    asked: list[list[BaseMessage]] = field(default_factory=list)


@pytest.fixture(autouse=True)
def model(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeModel:
    fake = FakeModel()

    def generate(
        _llm: ChatOllama, messages: list[BaseMessage], *_args: Any, **_kwargs: Any
    ) -> ChatResult:
        fake.asked.append(messages)
        if fake.error:
            raise fake.error
        content = fake.reply if isinstance(fake.reply, str) else json.dumps(fake.reply)
        tokens = fake.tokens_in
        if tokens is None:
            tokens = len(str(messages[-1].content)) // 3
        message = AIMessage(
            content=content,
            response_metadata={
                "done_reason": fake.done_reason,
                "total_duration": 2_500_000_000,
            },
            usage_metadata={
                "input_tokens": tokens,
                "output_tokens": 20,
                "total_tokens": tokens + 20,
            },
        )
        return ChatResult(generations=[ChatGeneration(message=message)])

    monkeypatch.setattr(ChatOllama, "_generate", generate)
    monkeypatch.setattr(settings, "MODEL_MODE", "live")
    monkeypatch.setattr(recordings, "DIRECTORY", tmp_path / "recordings")
    return fake


@pytest.fixture(autouse=True)
def vectors(session: Session) -> None:
    """POL-03 2.1 is the closest, then POL-07 3.1, then POL-04 2.2."""
    set_vectors(session, vector(0, 1))
    set_vectors(session, vector(1), "POL-03 2.1")
    set_vectors(session, vector(1, 1), "POL-07 3.1")
    set_vectors(session, vector(1, 2), "POL-04 2.2")


def answer(session: Session) -> policies.PolicyAnswer:
    return policies.answer_question(
        QUESTION, session=session, embed=lambda _: vector(1)
    )


def test_a_quote_of_a_passage_gives_the_passage_and_the_sentence(
    session: Session, model: FakeModel
) -> None:
    model.reply = {"quote": "  nenhum centavo\nacima  do preço contratado é aceito "}

    found = answer(session)

    assert found.passage
    assert (found.passage.code, found.passage.section) == ("POL-03", "2.1")
    assert (found.quote, found.refused, found.seconds) == (SENTENCE, None, 2.5)


def test_the_model_gets_only_the_question_and_five_passages(
    session: Session, model: FakeModel
) -> None:
    answer(session)

    (system, human) = model.asked[0]
    message = str(human.content)
    assert message.count("<passage>") == 5
    assert message.endswith(f"<question>\n{QUESTION}\n</question>")
    assert SENTENCE in message
    assert "POL-03" not in message.split("</passage>")[0]
    assert QUESTION not in str(system.content)


def test_the_closest_passage_that_holds_the_quote_is_given(
    session: Session, model: FakeModel
) -> None:
    model.reply = {"quote": "que estão aprovadas ou aguardando decisão"}

    found = answer(session)

    assert found.passage
    assert (found.passage.code, found.passage.section) == ("POL-07", "3.1")


def test_no_quote_is_not_found(session: Session) -> None:
    assert answer(session) == policies.PolicyAnswer(seconds=2.5)


@pytest.mark.parametrize(
    "quote",
    [
        "um centavo acima do preço contratado é permitido",
        "preço contratado",
        "nhum centavo acima do preço",
        "nenhum centavo acima do preço contratad",
        "Nenhum centavo acima do preço",
        "A tolerância no preço unitário é de R$ 0",
        "",
    ],
    ids=[
        "invented",
        "two words",
        "cut first word",
        "cut last word",
        "other case",
        "cut number",
        "empty",
    ],
)
def test_a_quote_that_no_passage_holds_is_refused_and_kept(
    session: Session, model: FakeModel, quote: str
) -> None:
    model.reply = {"quote": quote}

    assert answer(session) == policies.PolicyAnswer(refused=quote, seconds=2.5)


def test_limit_a_true_sentence_is_accepted_for_a_question_with_no_answer(
    session: Session, model: FakeModel
) -> None:
    """The code proves where a sentence is, not that it answers the question."""
    model.reply = {"quote": SENTENCE}

    found = policies.answer_question(
        "Qual é o telefone do setor de compras?",
        session=session,
        embed=lambda _: vector(1),
    )

    assert found.quote == SENTENCE


def test_an_injected_model_is_used_as_given(
    session: Session, model: FakeModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "MODEL_MODE", "recorded")

    found = policies.answer_question(
        QUESTION,
        session=session,
        embed=lambda _: vector(1),
        ask=lambda _question, _passages: policies.Reply(SENTENCE),
    )

    assert (found.quote, found.seconds) == (SENTENCE, None)
    assert model.asked == []


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"done_reason": "length"}, "the answer was cut"),
        ({"reply": '{"quote": "nenhum'}, "does not match the schema"),
        ({"reply": {}}, "does not match the schema"),
        (
            {"reply": {"quote": None, "passage": "2.1"}},
            "does not match the schema",
        ),
        ({"tokens_in": 10}, "did not get the whole prompt"),
        ({"error": ConnectionError("refused")}, "does not answer"),
        ({"error": httpx.ReadTimeout("slow")}, "does not answer"),
        ({"error": RuntimeError("boom")}, "the call of the model failed"),
    ],
)
def test_a_failed_model_step_is_unavailable_and_never_not_found(
    session: Session, model: FakeModel, changes: dict[str, object], why: str
) -> None:
    for name, value in changes.items():
        setattr(model, name, value)

    with pytest.raises(policies.SearchUnavailable, match=why):
        answer(session)


def test_a_missing_recording_is_unavailable_and_calls_nothing(
    session: Session, model: FakeModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "MODEL_MODE", "recorded")

    with pytest.raises(policies.SearchUnavailable, match="no recorded answer"):
        answer(session)

    assert model.asked == []


def test_a_recorded_answer_is_read_back_with_no_model(
    session: Session, model: FakeModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    model.reply = {"quote": SENTENCE}
    monkeypatch.setattr(recordings, "recording", True)
    live = answer(session)
    monkeypatch.setattr(recordings, "recording", False)
    monkeypatch.setattr(settings, "MODEL_MODE", "recorded")

    assert answer(session) == live
    assert len(model.asked) == 1


def test_with_a_passage_not_searched_nothing_is_not_said_to_be_not_found(
    session: Session, model: FakeModel
) -> None:
    set_vectors(session, None, "POL-05 2.1")

    with pytest.raises(policies.SearchUnavailable):
        answer(session)

    model.reply = {"quote": SENTENCE}
    assert answer(session).quote == SENTENCE


def test_a_model_server_that_is_off_is_unavailable(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.undo()  # the real client, against a port where nothing listens
    monkeypatch.setattr(settings, "MODEL_MODE", "live")
    monkeypatch.setattr(settings, "OLLAMA_URL", "http://127.0.0.1:9")

    with pytest.raises(policies.SearchUnavailable):
        answer(session)
