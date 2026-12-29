"""The search by meaning over the policy passages."""

import pytest
from sqlalchemy import Engine
from sqlmodel import Session

from app import policies
from app.core.config import settings
from tests.policies.conftest import add_version, set_vectors, vector

QUESTION = vector(1)


def asks(_prompt: str) -> list[float]:
    return QUESTION


def search(session: Session, limit: int = 5) -> policies.PolicySearch:
    return policies.search_policies("preço", limit, session=session, embed=asks)


def test_the_closest_passages_come_first(session: Session) -> None:
    set_vectors(session, vector(0, 1))
    set_vectors(session, vector(1), "POL-03 2.1")
    set_vectors(session, vector(1, 1), "POL-04 2.1")

    found = search(session, limit=2)

    assert [(p.code, p.version, p.section) for p in found.passages] == [
        ("POL-03", "1.0", "2.1"),
        ("POL-04", "1.0", "2.1"),
    ]
    assert found.passages[0].text.startswith("A tolerância no preço unitário")
    assert found.passages[0].closeness == pytest.approx(1.0)
    assert found.passages[1].closeness == pytest.approx(0.7071, abs=1e-4)
    assert found.without_vector == []


def test_five_passages_are_returned_unless_asked_otherwise(session: Session) -> None:
    set_vectors(session, QUESTION)

    found = policies.search_policies("preço", session=session, embed=asks)

    assert len(found.passages) == 5


@pytest.mark.parametrize(
    ("question", "sent"),
    [
        ("preço", "preço"),
        ("a" * 100_000, "a" * 4000),
    ],
    ids=["short", "very long"],
)
def test_the_question_is_cut_and_gets_the_prompt_of_the_model(
    session: Session, question: str, sent: str
) -> None:
    set_vectors(session, QUESTION)
    received = []

    def embed(prompt: str) -> list[float]:
        received.append(prompt)
        return QUESTION

    found = policies.search_policies(question, session=session, embed=embed)

    assert received == [f"task: search result | query: {sent}"]
    assert found.passages


def test_closeness_under_the_limit_gives_an_empty_result(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_vectors(session, vector(1, 1))  # closeness 0.7071

    monkeypatch.setattr(settings, "POLICY_MIN_CLOSENESS", 0.71)
    assert search(session) == policies.PolicySearch(passages=[], without_vector=[])

    monkeypatch.setattr(settings, "POLICY_MIN_CLOSENESS", 0.70)
    assert len(search(session).passages) == 5


def test_a_passage_of_an_old_version_is_never_returned(session: Session) -> None:
    set_vectors(session, QUESTION)  # every old passage is a perfect match
    add_version(session, "POL-01", "1.2", {"9.1": QUESTION})
    # As numbers 1.10 comes after 1.2, and one of its passages has no vector yet
    add_version(session, "POL-01", "1.10", {"9.2": vector(1, 1), "9.3": None})

    found = search(session, limit=100)

    assert [(p.version, p.section) for p in found.passages if p.code == "POL-01"] == [
        ("1.10", "9.2")
    ]
    assert found.without_vector == ["POL-01"]


def test_policies_with_a_passage_without_a_vector_are_reported(
    session: Session,
) -> None:
    set_vectors(session, QUESTION)
    set_vectors(session, None, "POL-05 2.1", "POL-05 2.2", "POL-02 2.2")

    assert search(session).without_vector == ["POL-02", "POL-05"]


def test_no_vector_in_force_is_unavailable(session: Session) -> None:
    set_vectors(session, QUESTION)
    for number in range(1, 9):
        add_version(session, f"POL-0{number}", "2.0", {"1.1": None})

    with pytest.raises(policies.SearchUnavailable):
        search(session)


def test_a_model_that_is_off_is_unavailable(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_vectors(session, QUESTION)
    monkeypatch.setattr(settings, "OLLAMA_URL", "http://127.0.0.1:9")

    with pytest.raises(policies.SearchUnavailable) as raised:
        policies.search_policies("preço", session=session)

    assert "network" not in str(raised.value).lower()


def test_a_model_that_errors_is_unavailable(session: Session) -> None:
    set_vectors(session, QUESTION)

    def embed(_prompt: str) -> list[float]:
        raise RuntimeError("model not found")

    with pytest.raises(policies.SearchUnavailable):
        policies.search_policies("preço", session=session, embed=embed)


def test_a_vector_of_the_wrong_size_is_unavailable(session: Session) -> None:
    set_vectors(session, QUESTION)

    with pytest.raises(policies.SearchUnavailable):
        policies.search_policies("preço", session=session, embed=lambda _: [1.0])


def test_the_search_opens_its_own_session(
    database: Engine, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_vectors(session, QUESTION)
    monkeypatch.setattr(policies, "engine", database)

    assert policies.search_policies("preço", embed=asks).passages
