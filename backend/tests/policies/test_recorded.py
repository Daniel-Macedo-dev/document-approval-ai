"""Recorded mode: the saved vectors are used and no model is called."""

import json
import shutil
from pathlib import Path

import httpx
import pytest
from sqlalchemy import Engine
from sqlmodel import Session, col, func, select

from app import policies
from app.core.config import settings
from app.models import PolicyPassage
from app.policies import __main__ as command
from app.reading import recordings
from tests.policies.conftest import add_version

DATA = Path(__file__).parents[3] / "data"
ASKED = json.loads((DATA / "policy_questions.json").read_text(encoding="utf-8"))
QUESTION = ASKED["questions"][0]["question"]


@pytest.fixture(autouse=True)
def calls(
    monkeypatch: pytest.MonkeyPatch, database: Engine, tmp_path: Path
) -> list[str]:
    """Recorded mode with a copy of the saved vectors. Lists every request."""
    sent: list[str] = []

    def send(_client: httpx.Client, request: httpx.Request, **_: object) -> None:
        sent.append(str(request.url))
        raise httpx.ConnectError("no server in this test")

    (tmp_path / "policies").mkdir()
    shutil.copy(
        DATA / "recordings" / "policies" / "vectors.json", tmp_path / "policies"
    )
    monkeypatch.setattr(recordings, "DIRECTORY", tmp_path)
    monkeypatch.setattr(settings, "MODEL_MODE", "recorded")
    monkeypatch.setattr(httpx.Client, "send", send)
    monkeypatch.setattr(command, "engine", database)
    return sent


def missing(session: Session) -> int:
    return session.exec(
        select(func.count()).where(col(PolicyPassage.vector).is_(None))
    ).one()


def test_a_first_start_loads_the_saved_vectors_and_calls_no_model(
    session: Session, calls: list[str]
) -> None:
    command.main()

    assert missing(session) == 0
    assert len(policies.search_policies(QUESTION, session=session).passages) == 5
    with pytest.raises(policies.SearchUnavailable, match="no recorded answer"):
        policies.answer_question(QUESTION, session=session)
    assert calls == []


def test_a_passage_with_no_saved_vector_is_logged_and_stops_the_search(
    session: Session, calls: list[str], caplog: pytest.LogCaptureFixture
) -> None:
    add_version(session, "POL-01", "2.0", {"9.9": None})

    command.main()

    assert missing(session) == 1
    assert "9.9" in caplog.text
    with pytest.raises(policies.SearchUnavailable, match="no saved vector"):
        policies.search_policies(QUESTION, session=session)
    assert calls == []


def test_saved_vectors_of_another_model_are_not_loaded(
    session: Session, calls: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    command.main()
    monkeypatch.setattr(settings, "EMBEDDING_MODEL", "another-model")

    command.main()

    every = session.exec(select(func.count()).select_from(PolicyPassage)).one()
    assert missing(session) == every > 0
    with pytest.raises(policies.SearchUnavailable):
        policies.search_policies(QUESTION, session=session)
    assert calls == []


def test_a_question_with_no_saved_vector_is_unavailable(
    session: Session, calls: list[str]
) -> None:
    command.main()

    with pytest.raises(policies.SearchUnavailable, match="no saved vector"):
        policies.search_policies("uma pergunta nova", session=session)
    assert calls == []
