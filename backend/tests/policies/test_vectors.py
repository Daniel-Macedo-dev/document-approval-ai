"""The vectors that the policy passages are missing."""

import math

import pytest
from sqlalchemy import Engine
from sqlmodel import Session, col, func, select, text

from app import policies
from app.core.config import settings
from app.models import PolicyPassage
from tests.policies.conftest import add_version, set_vectors, vector
from tests.utils.scratch import run_python

MADE = vector(0, 1)


def missing(session: Session) -> int:
    return session.exec(
        select(func.count()).where(col(PolicyPassage.vector).is_(None))
    ).one()


def stored(session: Session) -> dict[str, str]:
    rows = session.exec(
        text("SELECT text, vector::text FROM policy_passage")  # type: ignore
    ).all()
    return dict(rows)


def test_only_the_missing_vectors_are_made(session: Session) -> None:
    set_vectors(session, vector(1))
    set_vectors(session, None, "POL-03 2.1", "POL-04 2.1")
    before = stored(session)
    received = []

    def embed(prompt: str) -> list[float]:
        received.append(prompt)
        return MADE

    assert policies.make_vectors(session, embed=embed) == 2

    after = stored(session)
    made = [passage for passage in after if after[passage] != before[passage]]
    assert sorted(received) == sorted(f"title: none | text: {p}" for p in made)
    assert len(made) == 2
    assert missing(session) == 0
    assert policies.make_vectors(session, embed=embed) == 0
    assert len(received) == 2


def test_a_new_version_gets_its_own_vectors(session: Session) -> None:
    set_vectors(session, vector(1))
    add_version(session, "POL-01", "2.0", {"1.1": None})

    assert policies.make_vectors(session, embed=lambda _: MADE) == 1

    found = policies.search_policies("preço", session=session, embed=lambda _: MADE)
    assert (found.passages[0].version, found.passages[0].section) == ("2.0", "1.1")
    assert found.without_vector == []


def test_a_very_long_passage_is_cut(session: Session) -> None:
    set_vectors(session, vector(1))
    add_version(session, "POL-01", "2.0", {"1.1": None})
    session.exec(
        text("UPDATE policy_passage SET text = repeat('a', 9000) WHERE vector IS NULL")  # type: ignore
    )
    received = []

    def embed(prompt: str) -> list[float]:
        received.append(prompt)
        return MADE

    policies.make_vectors(session, embed=embed)

    assert received == ["title: none | text: " + "a" * 4000]


@pytest.mark.parametrize(
    "unusable",
    [vector(), vector(1, math.nan), vector(1, math.inf), vector(1, -math.inf)],
    ids=["all zeros", "one NaN", "one infinity", "one negative infinity"],
)
@pytest.mark.parametrize("given_for", ["the question", "the passages"])
def test_a_vector_that_cannot_be_compared_is_unavailable(
    database: Engine, session: Session, given_for: str, unusable: list[float]
) -> None:
    set_vectors(session, vector(1))
    if given_for == "the question":
        with pytest.raises(policies.SearchUnavailable):
            policies.search_policies("preço", session=session, embed=lambda _: unusable)
        return
    set_vectors(session, None, "POL-03 2.1", "POL-04 2.1")
    answers = iter([MADE, unusable])  # a good vector first, which is kept

    with pytest.raises(policies.SearchUnavailable):
        policies.make_vectors(session, embed=lambda _: next(answers))

    session.close()
    with Session(database) as other:
        assert missing(other) == 1


def test_an_interrupted_run_keeps_what_was_made(
    database: Engine, session: Session
) -> None:
    before = missing(session)
    made = []

    def embed(_prompt: str) -> list[float]:
        if len(made) == 2:
            raise KeyboardInterrupt
        made.append(True)
        return MADE

    with pytest.raises(KeyboardInterrupt):
        policies.make_vectors(session, embed=embed)

    session.close()
    with Session(database) as other:
        assert missing(other) == before - 2


@pytest.mark.parametrize("model", ["another-model", "it's 100%s \\ another"])
def test_a_changed_embedding_model_never_mixes_vectors(
    session: Session, monkeypatch: pytest.MonkeyPatch, model: str
) -> None:
    set_vectors(session, vector(1))
    monkeypatch.setattr(settings, "EMBEDDING_MODEL", model)

    with pytest.raises(policies.SearchUnavailable, match="made again"):
        policies.search_policies("preço", session=session, embed=lambda _: MADE)

    made = policies.make_vectors(session, embed=lambda _: MADE)

    assert made == len(stored(session))
    assert len(set(stored(session).values())) == 1
    assert policies.search_policies(
        "preço", session=session, embed=lambda _: MADE
    ).passages
    assert policies.make_vectors(session, embed=lambda _: MADE) == 0


def test_vectors_of_an_unknown_model_are_removed_even_with_the_model_off(
    session: Session,
) -> None:
    set_vectors(session, vector(1))
    session.exec(text("COMMENT ON INDEX policy_passage_pkey IS NULL"))  # type: ignore
    session.commit()

    def embed(_prompt: str) -> list[float]:
        raise ConnectionError("refused")

    with pytest.raises(policies.SearchUnavailable):
        policies.make_vectors(session, embed=embed)

    assert missing(session) == len(stored(session))


def test_the_command_makes_the_vectors(
    database: Engine, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.policies import __main__ as command

    monkeypatch.setattr(settings, "MODEL_MODE", "live")
    monkeypatch.setattr(command, "engine", database)
    monkeypatch.setattr(policies, "embed_with_model", lambda _: MADE)

    command.main()

    assert missing(session) == 0


def test_the_command_says_that_the_vectors_made_before_a_stop_are_kept(
    database: Engine,
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from app.policies import __main__ as command

    before = missing(session)
    answers = iter([MADE])

    def embed(_prompt: str) -> list[float]:
        if made := next(answers, None):
            return made
        raise ConnectionError("refused")

    monkeypatch.setattr(settings, "MODEL_MODE", "live")
    monkeypatch.setattr(command, "engine", database)
    monkeypatch.setattr(policies, "embed_with_model", embed)

    command.main()

    assert missing(session) == before - 1
    assert "those already made are kept" in caplog.text
    assert "No policy vectors were made" not in caplog.text


def test_the_command_ends_well_with_the_model_off(
    session: Session,
    scratch_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("MODEL_MODE", "live")
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(settings, "OLLAMA_URL", "http://127.0.0.1:9")
    before = missing(session)

    run_python(scratch_url, "-m", "app.policies")  # fails unless it exits with 0

    assert "WARNING" in capfd.readouterr().err
    assert missing(session) == before > 0
