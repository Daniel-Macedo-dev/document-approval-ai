"""Search by meaning over the passages of the purchasing policies, and the
sentence of them that answers a question."""

import base64
import json
import logging
import math
import re
import struct
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass

import httpx
from langchain_ollama import OllamaEmbeddings
from sqlmodel import Float, Session, Text, cast, col, func, select, update

from app.core.config import settings
from app.core.db import engine
from app.models import Policy, PolicyPassage
from app.policies.errors import SearchUnavailable as SearchUnavailable
from app.policies.model import Reply, ask_model
from app.reading import recordings

logger = logging.getLogger(__name__)

type Embed = Callable[[str], list[float]]
type Ask = Callable[[str, list[str]], Reply]

DIMENSIONS = 768  # of PolicyPassage.vector
# The model takes 2048 tokens at most
MAX_CHARACTERS = 4000
# An absent server fails at once; the model may still take long on the processor
TIMEOUT = httpx.Timeout(60, connect=3)
# The comment of this index names the model that made the stored vectors
INDEX = "policy_passage_pkey"
# A sentence ends at . ! or ? only when spaces and a capital letter follow
SENTENCE_END = re.compile(r"[.!?](?=\s+(\S))")


@dataclass
class Passage:
    code: str
    version: str
    section: str
    text: str
    closeness: float  # 1 - cosine distance


@dataclass
class PolicySearch:
    passages: list[Passage]  # the closest first
    without_vector: list[str]  # policies in force that are not searched in full


@dataclass
class PolicyAnswer:
    passage: Passage | None = None  # None means "not found"
    quote: str | None = None  # whole sentences of the passage
    refused: str | None = None  # a quote of the model that no passage holds
    seconds: float | None = None  # what the model says it took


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


def embed_from_file(prompt: str) -> list[float]:
    """The saved vector of this exact text, made by EMBEDDING_MODEL."""
    path = recordings.DIRECTORY / "policies" / "vectors.json"
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SearchUnavailable("the saved vectors cannot be read") from error
    if saved["model"] != settings.EMBEDDING_MODEL:
        raise SearchUnavailable("the saved vectors are of another model")
    if prompt not in saved["vectors"]:
        raise SearchUnavailable("this text has no saved vector")
    packed = base64.b64decode(saved["vectors"][prompt])
    return list(struct.unpack(f"<{DIMENSIONS}e", packed))


def _default_embed() -> Embed:
    # Recorded mode never calls a model
    return embed_from_file if settings.MODEL_MODE == "recorded" else embed_with_model


def _vector(embed: Embed, prompt: str) -> list[float]:
    try:
        vector = embed(prompt)
    except SearchUnavailable:
        raise
    except Exception as error:
        raise SearchUnavailable("the embedding model did not answer") from error
    if len(vector) != DIMENSIONS:
        raise SearchUnavailable("the embedding model gave a vector of the wrong size")
    # The cosine distance of such a vector is not a number, or the database refuses it
    if not all(map(math.isfinite, vector)) or not any(vector):
        raise SearchUnavailable("the embedding model gave a vector with no direction")
    return vector


def _made_by(session: Session) -> str | None:
    """The model that made the stored vectors."""
    comment = func.obj_description(func.to_regclass(INDEX), "pg_class")
    model: str | None = session.connection().scalar(select(comment))
    return model


def note_model(session: Session) -> None:
    """Writes that the stored vectors are of EMBEDDING_MODEL. Does not commit."""
    # A comment takes no parameters, so the database quotes the name itself
    model = cast(settings.EMBEDDING_MODEL, Text)
    quoted = func.format(f"COMMENT ON INDEX {INDEX} IS %L", model)
    connection = session.connection()
    connection.exec_driver_sql(
        connection.scalar(select(quoted)), execution_options={"no_parameters": True}
    )


def make_vectors(session: Session, *, embed: Embed | None = None) -> int:
    """Fills the vector of the passages that have none, after it removes those
    of another model. Returns how many it made."""
    if _made_by(session) != settings.EMBEDDING_MODEL:
        session.exec(update(PolicyPassage).values(vector=None))
        note_model(session)
        session.commit()
    saved_only = embed is None and settings.MODEL_MODE == "recorded"
    embed = embed or _default_embed()
    passages = session.exec(
        select(PolicyPassage).where(col(PolicyPassage.vector).is_(None))
    ).all()
    made = 0
    for passage in passages:
        try:
            passage.vector = _vector(embed, passage_prompt(passage.text))
        except SearchUnavailable as error:
            if not saved_only:
                raise
            logger.warning(
                "Passage %s of policy %s stays without a vector: %s",
                passage.section,
                passage.policy_id,
                error,
            )
            continue
        session.commit()  # an interruption keeps what was made
        made += 1
    return made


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
    """The passages in force that are closest in meaning to the question.
    A passage returned is not proof that the policies answer it."""
    with Session(engine) if session is None else nullcontext(session) as session:
        if _made_by(session) != settings.EMBEDDING_MODEL:
            raise SearchUnavailable(
                "the policy vectors must be made again: python -m app.policies"
            )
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
        if without_vector and settings.MODEL_MODE == "recorded":
            raise SearchUnavailable("a policy passage in force has no saved vector")

        asked = _vector(embed or _default_embed(), query_prompt(question))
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
            ],
            without_vector=sorted({policies[key].code for key in without_vector}),
        )


def _sentences_holding(text: str, quote: str) -> str | None:
    """The whole sentences of the text that hold the quote word for word, if any.
    Only spaces and line ends may differ, and no word or number is cut."""
    words = quote.split()
    if sum(any(map(str.isalnum, word)) for word in words) < 3:
        return None
    pattern = (
        r"(?<!\w)(?<!\w[.,-])" + r"\s+".join(map(re.escape, words)) + r"(?!\w|[.,-]\w)"
    )
    found = [match.span() for match in re.finditer(pattern, text)]
    if not found:
        return None
    # A piece of a sentence can say the opposite of it, so no piece is given.
    # A quote that stands more than once gives every sentence in between
    ends = [end.end() for end in SENTENCE_END.finditer(text) if end[1].isupper()]
    first = max((end for end in ends if end <= found[0][0]), default=0)
    last = min((end for end in ends if end >= found[-1][1]), default=len(text))
    return text[first:last].strip()


def answer_question(
    question: str,
    *,
    session: Session | None = None,
    embed: Embed | None = None,
    ask: Ask | None = None,
) -> PolicyAnswer:
    """The closest passage that holds the sentence the model quotes, or "not found"."""
    # Cut, it would lose part of what is asked, and "not found" could be wrong
    if len(question) > MAX_CHARACTERS:
        raise SearchUnavailable("the question is too long")
    search = search_policies(question, session=session, embed=embed)
    try:
        reply = (ask or ask_model)(question, [one.text for one in search.passages])
    except SearchUnavailable:
        raise
    except Exception as error:
        raise SearchUnavailable("the model did not answer") from error
    if reply.quote is not None:
        for passage in search.passages:
            if quote := _sentences_holding(passage.text, reply.quote):
                return PolicyAnswer(passage, quote, seconds=reply.seconds)
    # The answer may be in a passage that was not searched
    if search.without_vector:
        raise SearchUnavailable("some policy passages have no vector")
    return PolicyAnswer(refused=reply.quote, seconds=reply.seconds)
