"""The first data: the policies and the table of limits."""

import re
from collections.abc import Generator
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import Engine, func
from sqlmodel import Session, SQLModel, create_engine, select, text

from app.initial_data import load_policies
from app.models import Policy, PolicyLimit, PolicyPassage
from tests.utils.scratch import alembic, run_python, scratch_database

DOCS = Path(__file__).parents[3] / "docs"
CODES = [f"POL-0{number}" for number in range(1, 9)]
MONEY = r"R\$ ([\d.]+,\d{2})"

# Where each limit is written in the sentence of its passage
SENTENCES = {
    "UNIT_PRICE_TOLERANCE": rf"tolerância no preço unitário é de {MONEY}",
    "QUANTITY_TOLERANCE": r"tolerância de quantidade é de (\d+) unidade",
    "DUE_DATE_EARLY_TOLERANCE": r"antecipação do vencimento é de (\d+) dia",
    "MAX_ITEMS_PER_DOCUMENT": r"com mais de (\d+) itens",
    "LINE_ROUNDING_TOLERANCE": rf"arredondamento de no máximo {MONEY}",
    "TOTAL_TOLERANCE_PERCENT": r"total do pedido é aceita até (\d+)%",
    "APPROVAL_LIMIT_LEVEL_1": rf"nível 1 aprova notas .* até {MONEY}",
    "APPROVAL_LIMIT_LEVEL_2": rf"nível 2 aprova notas .* até {MONEY}",
}


def load_first_data(url: str) -> None:
    run_python(url, "app/initial_data.py")


def count(session: Session, model: type[SQLModel]) -> int:
    return session.exec(select(func.count()).select_from(model)).one()


def counts(engine: Engine) -> tuple[int, int, int]:
    with Session(engine) as session:
        return (
            count(session, Policy),
            count(session, PolicyPassage),
            count(session, PolicyLimit),
        )


@pytest.fixture(scope="module")
def first_data() -> Generator[Engine]:
    with scratch_database() as url:
        alembic(url, "upgrade", "head")
        load_first_data(url)
        engine = create_engine(url)
        yield engine
        engine.dispose()


def test_there_are_eight_limits(first_data: Engine) -> None:
    with Session(first_data) as session:
        codes = session.exec(select(PolicyLimit.code)).all()

    assert sorted(codes) == sorted(SENTENCES)


@pytest.mark.parametrize("code", SENTENCES)
def test_a_limit_is_the_number_written_in_its_passage(
    first_data: Engine, code: str
) -> None:
    with Session(first_data) as session:
        value, sentence = session.exec(
            select(PolicyLimit.value, PolicyPassage.text)
            .join(PolicyPassage)
            .where(PolicyLimit.code == code)
        ).one()

    written = re.search(SENTENCES[code], sentence)
    assert written, sentence
    assert value == Decimal(written[1].replace(".", "").replace(",", "."))


def test_every_numbered_line_is_a_passage(first_data: Engine) -> None:
    lines = [
        line
        for code in CODES
        for line in (DOCS / "policies" / f"{code}.md")
        .read_text(encoding="utf-8")
        .splitlines()
        if re.match(r"\d+\.\d+ ", line)
    ]

    with Session(first_data) as session:
        passages = session.exec(select(PolicyPassage)).all()
        codes = session.exec(select(Policy.code)).all()

    assert sorted(codes) == CODES
    assert sorted(f"{p.section} {p.text}" for p in passages) == sorted(lines)
    assert all(p.page is None and p.vector is None for p in passages)


def test_a_second_run_adds_nothing(database: Engine, scratch_url: str) -> None:
    load_first_data(scratch_url)
    first = counts(database)
    load_first_data(scratch_url)

    assert counts(database) == first
    assert first[0] == 8
    assert first[2] == 8


def test_a_second_run_overwrites_nothing(database: Engine, scratch_url: str) -> None:
    load_first_data(scratch_url)
    with database.begin() as connection:
        connection.execute(text("UPDATE policy SET title = 'changed'"))
        connection.execute(text("UPDATE policy_passage SET text = 'changed'"))
        connection.execute(text("UPDATE policy_limit SET value = 7"))

    load_first_data(scratch_url)

    with Session(database) as session:
        assert set(session.exec(select(Policy.title)).all()) == {"changed"}
        assert set(session.exec(select(PolicyPassage.text)).all()) == {"changed"}
        assert set(session.exec(select(PolicyLimit.value)).all()) == {Decimal("7")}


def test_a_missing_limit_takes_the_passage_in_force(
    database: Engine, scratch_url: str
) -> None:
    load_first_data(scratch_url)
    with Session(database) as session:
        policy = Policy(code="POL-08", version="1.1", title="Alçadas")
        session.add(policy)
        session.flush()
        new = {
            # A missing limit is only added beside a sentence that holds its value
            section: PolicyPassage(
                policy_id=policy.id, section=section, text="até R$ 10.000,00"
            )
            for section in ("2.1", "2.2")
        }
        session.add_all(new.values())
        session.delete(session.get_one(PolicyLimit, "APPROVAL_LIMIT_LEVEL_1"))
        session.commit()
        in_force = new["2.1"].id
        kept = session.get_one(PolicyLimit, "APPROVAL_LIMIT_LEVEL_2").passage_id
    before = counts(database)

    load_first_data(scratch_url)
    first = counts(database)
    load_first_data(scratch_url)

    assert first == (before[0], before[1], before[2] + 1)
    assert counts(database) == first
    with Session(database) as session:
        added = session.get_one(PolicyLimit, "APPROVAL_LIMIT_LEVEL_1")
        other = session.get_one(PolicyLimit, "APPROVAL_LIMIT_LEVEL_2")
        assert added.passage_id == in_force
        assert other.passage_id == kept


@pytest.mark.parametrize(
    "sentences",
    [
        {"2.1": "até R$ 5.000,00", "2.2": "até R$ 50.000,00"},  # another amount
        {"2.2": "até R$ 50.000,00"},  # no such section
    ],
)
def test_a_missing_limit_without_its_sentence_stops_the_start(
    database: Engine, scratch_url: str, sentences: dict[str, str]
) -> None:
    load_first_data(scratch_url)
    with Session(database) as session:
        policy = Policy(code="POL-08", version="1.1", title="Alçadas")
        session.add(policy)
        session.flush()
        for section, sentence in sentences.items():
            session.add(
                PolicyPassage(policy_id=policy.id, section=section, text=sentence)
            )
        # The first one could be added: it stays missing with the other
        for code in ("UNIT_PRICE_TOLERANCE", "APPROVAL_LIMIT_LEVEL_1"):
            session.delete(session.get_one(PolicyLimit, code))
        session.commit()
    before = counts(database)

    message = "APPROVAL_LIMIT_LEVEL_1 .* section 2.1 of policy POL-08"
    with Session(database) as session, pytest.raises(RuntimeError, match=message):
        load_policies(session)

    assert counts(database) == before


def test_there_is_one_file_for_each_policy() -> None:
    files = sorted(path.name for path in (DOCS / "policies").iterdir())

    assert files == [f"{code}.md" for code in CODES]


@pytest.mark.parametrize("code", CODES)
def test_a_policy_file_equals_its_block_in_the_rules(code: str) -> None:
    rules = (DOCS / "RULES.md").read_text(encoding="utf-8")
    block = re.search(rf"^### ({code} .*?)(?=^##)", rules, re.MULTILINE | re.DOTALL)
    policy = (DOCS / "policies" / f"{code}.md").read_text(encoding="utf-8")

    assert block
    assert policy.strip() == f"# {block[1].strip()}"
