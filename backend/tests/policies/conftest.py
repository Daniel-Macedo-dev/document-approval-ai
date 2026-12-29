"""A migrated database with the policies, and small vectors to search them with."""

from collections.abc import Generator

import pytest
from sqlalchemy import Engine
from sqlmodel import Session, col, create_engine, func, select, update

from app.initial_data import load_policies
from app.models import Policy, PolicyPassage
from app.policies import note_model
from tests.utils.scratch import alembic, scratch_database


def vector(*head: float) -> list[float]:
    """A vector of the size of the column that starts with these numbers."""
    return [*head, *[0.0] * (768 - len(head))]


def set_vectors(session: Session, values: list[float] | None, *names: str) -> None:
    """Gives this vector to every passage, or to those named as "POL-03 2.1"."""
    wanted = select(PolicyPassage.id).join(Policy)
    if names:
        name = func.concat(Policy.code, " ", PolicyPassage.section)
        wanted = wanted.where(name.in_(names))
    ids = session.exec(wanted).all()
    session.exec(
        update(PolicyPassage)
        .where(col(PolicyPassage.id).in_(ids))
        .values(vector=values)
    )
    note_model(session)  # as if EMBEDDING_MODEL had made them
    session.commit()


def add_version(
    session: Session,
    code: str,
    version: str,
    passages: dict[str, list[float] | None],
) -> None:
    """A new version of a policy: its sections and their vectors."""
    policy = Policy(code=code, version=version, title=code)
    session.add(policy)
    session.flush()
    for section, values in passages.items():
        text = f"Version {version}, section {section}"
        session.add(
            PolicyPassage(
                policy_id=policy.id, section=section, text=text, vector=values
            )
        )
    session.commit()


@pytest.fixture
def scratch_url() -> Generator[str]:
    with scratch_database() as url:
        alembic(url, "upgrade", "head")
        yield url


@pytest.fixture
def database(scratch_url: str) -> Generator[Engine]:
    engine = create_engine(scratch_url)
    with Session(engine) as session:
        load_policies(session)
    yield engine
    engine.dispose()


@pytest.fixture
def session(database: Engine) -> Generator[Session]:
    with Session(database) as session:
        yield session
