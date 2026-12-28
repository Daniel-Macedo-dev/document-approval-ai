"""Search by meaning over the passages of the purchasing policies."""

import math
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass

import httpx
from langchain_ollama import OllamaEmbeddings
from sqlmodel import Float, Session, col, select

from app.core.config import settings
from app.core.db import engine
from app.models import Policy, PolicyPassage

type Embed = Callable[[str], list[float]]

DIMENSIONS = 768  # of PolicyPassage.vector
# The model takes 2048 tokens at most
MAX_CHARACTERS = 4000
# An absent server fails at once; the model may still take long on the processor
TIMEOUT = httpx.Timeout(60, connect=3)


class SearchUnavailable(Exception):
    """The search cannot answer, which is not the same as finding nothing."""


@dataclass
class Passage:
    code: str
    version: str
    section: str
    text: str
    closeness: float  # 1 - cosine distance


@dataclass
class PolicySearch:
    passages: list[Passage]  # the closest first; empty means "not found"
    without_vector: list[str]  # policies in force that are not searched in full


def query_prompt(question: str) -> str:
    return f"task: search result | query: {question[:MAX_CHARACTERS]}"


def passage_prompt(text: str) -> str:
    return f"title: none | text: {text[:MAX_CHARACTERS]}"


def embed_with_model(prompt: str) -> list[float]:
    model = OllamaEmbeddings(
        model=settings.EMBEDDING_MODEL,
        base_url=settings.OLLAMA_URL,
        num_gpu=0,  # on the processor
        client_kwargs={"timeout": TIMEOUT},
    )
    return model.embed_query(prompt)


def _vector(embed: Embed, prompt: str) -> list[float]:
    try:
        vector = embed(prompt)
    except Exception as error:
        raise SearchUnavailable("the embedding model did not answer") from error
    if len(vector) != DIMENSIONS:
        raise SearchUnavailable("the embedding model gave a vector of the wrong size")
    # The cosine distance of such a vector is not a number, or the database refuses it
    if not all(map(math.isfinite, vector)) or not any(vector):
        raise SearchUnavailable("the embedding model gave a vector with no direction")
    return vector


def make_vectors(session: Session, *, embed: Embed | None = None) -> int:
    """Fills the vector of the passages that have none. Returns how many."""
    passages = session.exec(
        select(PolicyPassage).where(col(PolicyPassage.vector).is_(None))
    ).all()
    for passage in passages:
        prompt = passage_prompt(passage.text)
        passage.vector = _vector(embed or embed_with_model, prompt)
    session.commit()
    return len(passages)


def _in_force(session: Session) -> list[Policy]:
    """The highest version of each policy, its parts compared as numbers."""
    policies = sorted(
        session.exec(select(Policy)).all(),
        key=lambda policy: [int(part) for part in policy.version.split(".")],
    )
    return list({policy.code: policy for policy in policies}.values())


def search_policies(
    question: str,
    limit: int = 5,
    *,
    session: Session | None = None,
    embed: Embed | None = None,
) -> PolicySearch:
    """The passages in force that are closest in meaning to the question."""
    with Session(engine) if session is None else nullcontext(session) as session:
        policies = {policy.id: policy for policy in _in_force(session)}
        in_force = col(PolicyPassage.policy_id).in_(policies)
        vector = col(PolicyPassage.vector)
        if not session.exec(
            select(PolicyPassage.id).where(in_force, vector.is_not(None))
        ).first():
            raise SearchUnavailable("no policy passage in force has a vector")
        without_vector = session.exec(
            select(PolicyPassage.policy_id).where(in_force, vector.is_(None))
        ).all()

        asked = _vector(embed or embed_with_model, query_prompt(question))
        distance = vector.op("<=>", return_type=Float)(asked)
        rows = session.exec(
            select(PolicyPassage, distance)
            .where(in_force, vector.is_not(None))
            .order_by(distance)
            .limit(limit)
        ).all()

        return PolicySearch(
            passages=[
                Passage(
                    code=policies[passage.policy_id].code,
                    version=policies[passage.policy_id].version,
                    section=passage.section,
                    text=passage.text,
                    closeness=1 - far,
                )
                for passage, far in rows
                if 1 - far >= settings.POLICY_MIN_CLOSENESS
            ],
            without_vector=sorted({policies[key].code for key in without_vector}),
        )
