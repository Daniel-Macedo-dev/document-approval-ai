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
from sqlmodel import Session, col, select

from app import policies
from app.core.config import settings
from app.models import PolicyPassage
from app.reading import recordings
from tests.policies.conftest import set_vectors, vector

QUESTION = "Posso pagar mais que o preço do contrato?"
# POL-03 2.1, which is one sentence
SENTENCE = (
    "A tolerância no preço unitário é de R$ 0,00: "
    "nenhum centavo acima do preço contratado é aceito sem revisão."
)
# The three sentences of POL-01 3.1
FIRST = (
    "Nota fiscal, contrato e aditivo devem mostrar o CNPJ do destinatário ou do "
    "contratante, e ele deve ser o da empresa."
)
SECOND = (
    "Na planilha de entrega esse CNPJ é opcional, mas, quando aparece, também "
    "deve ser o da empresa."
)
THIRD = (
    "Documento sem o CNPJ exigido, ou emitido para outra empresa, não é aceito "
    "sem revisão."
)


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


@pytest.mark.parametrize(
    ("piece", "section", "sentence"),
    [
        ("é aceito sem revisão", "POL-03 2.1", SENTENCE),
        (
            "do pedido é aceita até 2",
            "POL-07 3.2",
            "A diferença a maior em relação ao total do pedido é aceita até 2%, "
            "inclusive; acima disso, a nota precisa de revisão por uma pessoa.",
        ),
        (
            "do pedido é aceita",
            "POL-07 3.2",
            "A diferença a maior em relação ao total do pedido é aceita até 2%, "
            "inclusive; acima disso, a nota precisa de revisão por uma pessoa.",
        ),
        (
            "é aceita sem revisão",
            "POL-04 2.4",
            "Quantidade igual a zero ou negativa, em nota ou planilha, não é aceita "
            "sem revisão e nunca reduz uma soma.",
        ),
    ],
)
def test_a_piece_of_a_sentence_gives_the_whole_sentence(
    session: Session, model: FakeModel, piece: str, section: str, sentence: str
) -> None:
    set_vectors(session, vector(1), section)
    model.reply = {"quote": piece}

    found = answer(session)

    assert found.passage
    assert f"{found.passage.code} {found.passage.section}" == section
    assert found.quote == sentence


@pytest.mark.parametrize(
    ("quote", "shown"),
    [
        ("devem mostrar o CNPJ", FIRST),
        ("também deve ser o da empresa", SECOND),
        ("não é aceito sem revisão", THIRD),
        (SECOND, SECOND),
        (f"{SECOND} {THIRD}", f"{SECOND} {THIRD}"),
        ("deve ser o da empresa. Documento sem o CNPJ", f"{SECOND} {THIRD}"),
    ],
    ids=[
        "piece of the first",
        "piece of the second",
        "piece of the last",
        "one whole sentence",
        "two whole sentences",
        "from one into the next",
    ],
)
def test_the_sentences_that_hold_the_quote_are_given_whole(
    session: Session, model: FakeModel, quote: str, shown: str
) -> None:
    set_vectors(session, vector(0, 1), "POL-03 2.1")
    set_vectors(session, vector(1), "POL-01 3.1")
    model.reply = {"quote": quote}

    assert answer(session).quote == shown


@pytest.mark.parametrize(
    ("text", "quote", "shown"),
    [
        (
            "Pela seção 3.2 e pelo art. 5, o limite é de R$ 10.000,00 por nota. "
            "Há revisão acima disso",
            "o limite é de R$ 10.000,00",
            "Pela seção 3.2 e pelo art. 5, o limite é de R$ 10.000,00 por nota.",
        ),
        (
            "O limite vale por nota.\nÉ preciso revisar o que passa dele",
            "preciso revisar o que passa",
            "É preciso revisar o que passa dele",
        ),
        (
            "Sem pedido a nota não é aceita sem revisão. O contrato é assinado. "
            "Com pedido a nota é aceita sem revisão.",
            "é aceita sem revisão",
            "Sem pedido a nota não é aceita sem revisão. O contrato é assinado. "
            "Com pedido a nota é aceita sem revisão.",
        ),
    ],
    ids=["points in numbers", "line end and no last point", "in two sentences"],
)
def test_where_a_sentence_ends(
    session: Session, model: FakeModel, text: str, quote: str, shown: str
) -> None:
    passage = session.exec(
        select(PolicyPassage).where(col(PolicyPassage.text) == SENTENCE)
    ).one()
    passage.text = text  # it keeps its vector, the closest
    session.commit()
    model.reply = {"quote": quote}

    assert answer(session).quote == shown


def test_a_question_too_long_to_be_read_whole_is_unavailable(
    session: Session, model: FakeModel
) -> None:
    longest = "a" * policies.MAX_CHARACTERS

    with pytest.raises(policies.SearchUnavailable, match="too long"):
        policies.answer_question(
            f"{longest}?", session=session, embed=lambda _: vector(1)
        )
    assert model.asked == []

    found = policies.answer_question(
        longest, session=session, embed=lambda _: vector(1)
    )
    assert found == policies.PolicyAnswer(seconds=2.5)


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
