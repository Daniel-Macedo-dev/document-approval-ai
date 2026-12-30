"""The limits of the policies: a value changes only together with its sentence."""

import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, col, select, text

from app.core.config import settings
from app.decisions.rules import _above
from app.flow.facts import _passages
from app.flow.store import not_run, run_checks
from app.initial_data import LIMITS, PASSAGE, POLICIES_DIR, load_policies
from app.models import Policy, PolicyLimit, PolicyPassage
from app.statuses import DocumentType, Reason, Role, Rule
from tests.checks.make import facts, reasons, term
from tests.utils.user import create_person

URL = f"{settings.API_V1_STR}/policy-limits"
L1 = "APPROVAL_LIMIT_LEVEL_1"
L2 = "APPROVAL_LIMIT_LEVEL_2"
TOTAL = "TOTAL_TOLERANCE_PERCENT"
SENTENCE = "O aprovador de nível 1 aprova notas fiscais com valor total de até R$ {}, inclusive."


@pytest.fixture
def administrator(scratch: Session) -> dict[str, str]:
    load_policies(scratch)
    return create_person(scratch, Role.administrator)[1]


def written(code: str, section: str) -> str:
    """The sentence of that section in the file of the policy."""
    lines = (POLICIES_DIR / f"{code}.md").read_text(encoding="utf-8").splitlines()
    found = (PASSAGE.fullmatch(line.strip()) for line in lines)
    return next(line[2] for line in found if line and line[1] == section)


def state(db: Session) -> tuple[Any, ...]:
    db.rollback()  # to see what the requests committed
    return (
        db.exec(
            select(
                PolicyLimit.code, PolicyLimit.value, PolicyLimit.passage_id
            ).order_by(col(PolicyLimit.code))
        ).all(),
        db.exec(
            select(
                PolicyPassage.id, PolicyPassage.policy_id, PolicyPassage.text
            ).order_by(col(PolicyPassage.id))
        ).all(),
    )


def limit(client: TestClient, headers: dict[str, str], code: str) -> dict[str, Any]:
    rows = client.get(URL, headers=headers).json()
    return next(row for row in rows if row["code"] == code)


def change(
    client: TestClient,
    headers: dict[str, str],
    code: str,
    value: str | None,
    sentence: str,
) -> Any:
    body = {"code": code, "sentence": sentence}
    if value is not None:
        body["value"] = value
    return client.put(URL, headers=headers, json=body)


def edited(
    client: TestClient, headers: dict[str, str], code: str, old: str, new: str
) -> str:
    """The current sentence of a limit with `old` replaced."""
    sentence: str = limit(client, headers, code)["passage"]["text"]
    assert old in sentence
    return sentence.replace(old, new)


def passages(db: Session, version: str) -> dict[str, tuple[str, float | None]]:
    """Of POL-08: section, text and what marks its vector."""
    db.rollback()
    rows = db.exec(
        select(PolicyPassage)
        .join(Policy)
        .where(Policy.code == "POL-08", Policy.version == version)
    ).all()
    return {
        row.section: (row.text, None if row.vector is None else float(row.vector[0]))
        for row in rows
    }


def test_each_limit_comes_with_its_passage(
    client: TestClient, administrator: dict[str, str]
) -> None:
    r = client.get(URL, headers=administrator)

    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == len(LIMITS) == 8
    answered = {
        row["code"]: (
            row["value"],
            row["passage"]["policy_code"],
            row["passage"]["section"],
            row["passage"]["text"],
        )
        for row in rows
    }
    assert answered == {
        limit: (f"{Decimal(value):.2f}", code, section, written(code, section))
        for limit, value, code, section in LIMITS
    }
    assert answered["MAX_ITEMS_PER_DOCUMENT"][0] == "40.00"


def test_reading_the_limits_changes_nothing(
    client: TestClient, scratch: Session, administrator: dict[str, str]
) -> None:
    before = state(scratch)

    assert client.get(URL, headers=administrator).status_code == 200

    assert state(scratch) == before


def test_a_change_writes_a_new_version_and_keeps_the_old_one(
    client: TestClient, scratch: Session, administrator: dict[str, str]
) -> None:
    for number, row in enumerate(scratch.exec(select(PolicyPassage)).all(), start=1):
        row.vector = [float(number)] * 768
    scratch.commit()
    old = passages(scratch, "1.0")
    other = limit(client, administrator, "APPROVAL_LIMIT_LEVEL_2")
    new = SENTENCE.format("12.000,00")
    spaced = "  " + new.replace(" ", "\n ")  # only the spaces differ

    r = change(client, administrator, L1, "12000", spaced)

    assert r.status_code == 200, r.text
    assert r.json()["value"] == "12000.00"
    assert r.json()["passage"]["text"] == new
    assert r.json() == limit(client, administrator, L1)
    assert passages(scratch, "1.0") == old
    # The other sections keep their vectors, the changed sentence has none
    assert passages(scratch, "1.1") == {**old, "2.1": (new, None)}
    moved = limit(client, administrator, "APPROVAL_LIMIT_LEVEL_2")
    assert moved["value"] == other["value"]
    assert moved["passage"]["text"] == other["passage"]["text"]
    assert moved["passage"]["id"] != other["passage"]["id"]
    before = state(scratch)
    load_policies(scratch)
    assert state(scratch) == before

    # The same again, as a double click: the same answer and no new version
    again = change(client, administrator, L1, "12000", spaced)
    assert (again.status_code, again.json()) == (200, r.json())
    # Another sentence with the current value is still refused
    other_words = new.replace("até", "no máximo")
    assert change(client, administrator, L1, "12000", other_words).status_code == 422
    assert state(scratch) == before

    later = SENTENCE.format("13.000,50")
    assert change(client, administrator, L1, "13000.50", later).status_code == 200
    assert passages(scratch, "1.2")["2.1"] == (later, None)
    assert passages(scratch, "1.1")["2.1"] == (new, None)


@pytest.mark.parametrize(
    ("code", "value", "old", "new"),
    [
        ("UNIT_PRICE_TOLERANCE", "0.5", "0,00", "0,50"),
        ("LINE_ROUNDING_TOLERANCE", "0", "0,01", "0,00"),
        (TOTAL, "2.50", "2%", "2,5%"),
        ("QUANTITY_TOLERANCE", "3", "0 unidade", "3 unidade"),
        ("DUE_DATE_EARLY_TOLERANCE", "2", "0 dia", "2 dia"),
        ("MAX_ITEMS_PER_DOCUMENT", "1000", "40", "1.000"),
        ("APPROVAL_LIMIT_LEVEL_2", "60000", "50.000,00", "60.000,00"),
    ],
)
def test_a_value_is_written_in_brazilian_format(
    client: TestClient,
    administrator: dict[str, str],
    code: str,
    value: str,
    old: str,
    new: str,
) -> None:
    sentence = edited(client, administrator, code, old, new)

    r = change(client, administrator, code, value, sentence)

    assert r.status_code == 200, r.text
    assert r.json()["passage"]["text"] == sentence
    assert r.json()["value"] == f"{Decimal(value):.2f}"


@pytest.mark.parametrize(
    ("code", "value", "old", "new"),
    [
        # No sentence, or no value in it (`old` None: `new` is the whole sentence)
        (L1, "12000", None, ""),
        (L1, "12000", None, "   "),
        (L1, "12000", None, "O aprovador de nível 1 aprova notas fiscais."),
        (L1, "12000", "10.000,00", "10.000,00"),  # still the old value
        # Another format, or the value inside a bigger number
        (L1, "12000", "10.000,00", "12,000.00"),
        (L1, "12000", "10.000,00", "12000,00"),
        (L1, "12000", "10.000,00", "doze mil"),
        (L1, "10000", "10.000,00", "110.000,00"),
        (L1, "12000", "10.000,00", "112.000,00"),
        (TOTAL, "1", "2%", "12%"),
        (TOTAL, "2", "2%", "12%"),
        (TOTAL, "3", "2%", "3,00%"),
        # Another unit, word or number
        (TOTAL, "3", "2%", "3 reais"),
        (TOTAL, "2", "até", "até no máximo"),
        ("LINE_ROUNDING_TOLERANCE", "0.02", "máximo R$ 0,01", "mínimo R$ 0,02"),
        (L1, "12000", "10.000,00,", "12.000,00 em 5 dias,"),
        (L1, "12000", None, SENTENCE.format("12.000,00").replace("nível 1", "nível")),
        (L1, "12000", None, SENTENCE.format("12.000,00").replace("nível 1", "nível 2")),
        # A value that no limit takes
        (L1, "-1", "10.000,00", "-1,00"),
        (L1, "12000.001", "10.000,00", "12.000,001"),
        (L1, "1000000000000", "10.000,00", "1.000.000.000.000,00"),
        (L1, "NaN", "10.000,00", "NaN"),
        (L1, None, "10.000,00", "12.000,00"),
        ("MAX_ITEMS_PER_DOCUMENT", "40.5", "40", "40,5"),
        ("QUANTITY_TOLERANCE", "0.5", "0 unidade", "0,5 unidade"),
        ("DUE_DATE_EARLY_TOLERANCE", "1.5", "0 dia", "1,5 dia"),
    ],
)
def test_a_change_that_does_not_fit_is_refused_and_changes_nothing(
    client: TestClient,
    scratch: Session,
    administrator: dict[str, str],
    code: str,
    value: str | None,
    old: str | None,
    new: str,
) -> None:
    sentence = new if old is None else edited(client, administrator, code, old, new)
    before = state(scratch)

    r = change(client, administrator, code, value, sentence)

    assert r.status_code == 422, r.text
    assert state(scratch) == before


def test_an_unknown_limit_is_not_found(
    client: TestClient, scratch: Session, administrator: dict[str, str]
) -> None:
    before = state(scratch)

    r = change(client, administrator, "NO_SUCH_LIMIT", "1", "1")

    assert r.status_code == 404
    assert r.json()["code"] == "not_found"
    assert state(scratch) == before


@pytest.mark.parametrize("role", [r for r in Role if r != Role.administrator])
def test_only_an_administrator_changes_a_limit(
    client: TestClient, scratch: Session, administrator: dict[str, str], role: Role
) -> None:
    sentence = edited(client, administrator, L1, "10.000,00", "12.000,00")
    _, headers = create_person(scratch, role)
    before = state(scratch)

    r = change(client, headers, L1, "12000", sentence)

    assert r.status_code == 403
    assert r.json()["code"] == "not_allowed"
    assert state(scratch) == before


def test_a_change_that_fails_before_its_commit_leaves_all_as_it_was(
    client: TestClient,
    scratch: Session,
    administrator: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sentence = SENTENCE.format("12.000,00")
    before = state(scratch)

    def lost(session: Session) -> None:
        session.flush()  # all is written, nothing is committed
        raise ConnectionError("the connection was lost")

    with monkeypatch.context() as patch:
        patch.setattr(Session, "commit", lost)
        with pytest.raises(ConnectionError):
            change(client, administrator, L1, "12000", sentence)

    assert state(scratch) == before
    assert passages(scratch, "1.1") == {}
    # And no lock is left behind
    assert change(client, administrator, L1, "12000", sentence).status_code == 200


@pytest.mark.parametrize(
    ("second", "versions"),
    [
        (("15000.00", "15.000,00"), ["1.0", "1.1", "1.2"]),
        (("12000.00", "12.000,00"), ["1.0", "1.1"]),  # sent twice at once
    ],
)
def test_two_changes_of_a_limit_at_once_take_turns(
    client: TestClient,
    scratch: Session,
    administrator: dict[str, str],
    second: tuple[str, str],
    versions: list[str],
) -> None:
    sent = [("12000.00", "12.000,00"), second]
    engine = scratch.get_bind().engine
    waiting = text(
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE wait_event_type = 'Lock' AND datname = current_database()"
    )

    # The holder is closed first, so a failure here cannot leave a change waiting
    with ThreadPoolExecutor(2) as pool, engine.connect() as holder:
        holder.execute(text("SELECT code FROM policy_limit FOR UPDATE"))
        clicks = [
            pool.submit(
                change, client, administrator, L1, value, SENTENCE.format(number)
            )
            for value, number in sent
        ]
        deadline = time.monotonic() + 20
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as watch:
            while watch.execute(waiting).scalar_one() < 2:
                assert time.monotonic() < deadline, "a change did not wait"
                time.sleep(0.05)
        holder.rollback()
        answers = [click.result(timeout=60) for click in clicks]

    assert [answer.status_code for answer in answers] == [200, 200]
    row = limit(client, administrator, L1)
    assert row["passage"]["text"] == SENTENCE.format(dict(sent)[row["value"]])
    scratch.rollback()
    stored = select(Policy.version).where(Policy.code == "POL-08")
    assert scratch.exec(stored.order_by(col(Policy.version))).all() == versions


@pytest.mark.parametrize(
    ("level_2", "most"),  # the most that level 1 and level 2 may approve
    [
        ("50000", ("10000.00", "50000.00")),
        ("5000", ("5000.00", "5000.00")),  # set below level 1
    ],
)
def test_the_level_2_limit_is_the_ceiling_of_every_level(
    scratch: Session, level_2: str, most: tuple[str, str]
) -> None:
    load_policies(scratch)
    scratch.get_one(PolicyLimit, L2).value = Decimal(level_2)
    scratch.commit()

    for level, amount in enumerate(most, start=1):
        assert not _above(scratch, Decimal(amount), level)
        assert _above(scratch, Decimal(amount) + Decimal("0.01"), level)


@pytest.mark.parametrize(("missing", "level"), [(L1, 1), (L2, 1), (L2, 2)])
def test_without_the_own_limit_or_the_ceiling_everything_is_above(
    scratch: Session, missing: str, level: int
) -> None:
    load_policies(scratch)
    scratch.delete(scratch.get_one(PolicyLimit, missing))
    scratch.commit()

    assert _above(scratch, Decimal("0.01"), level)


# The story of RULES.md, a little over each limit that a check reads
OVER: dict[str, object] = {
    "lines.1.quantity": "53",
    "lines.1.line_total": "6254.50",
    "total": "6254.50",
    "issue_date": "2026-11-17",
    "due_date": "2026-12-15",
}


def test_all_checks_run_after_a_change_and_use_the_new_values(
    client: TestClient, scratch: Session, administrator: dict[str, str]
) -> None:
    def outcomes(kind: DocumentType) -> Any:
        """The checks with the limits and passages that the database holds."""
        scratch.rollback()
        limits = {x.code: x.value for x in scratch.exec(select(PolicyLimit))}
        return run_checks(
            facts(
                OVER,
                type=kind,
                contract_terms=[term(price="117.00")],
                limits=limits,
                passages=_passages(scratch),
            )
        )

    before = outcomes(DocumentType.invoice)
    assert {rule: reasons(output) for rule, output in before.items()} == {
        Rule.K1: [None],
        Rule.K2: [None],
        Rule.K3: [Reason.line_total_differs],
        Rule.K4: [Reason.quantity_above_allowed],
        Rule.K5: [Reason.price_above_contract],
        Rule.K6: [Reason.total_above_tolerance],
        Rule.K7: [None],
        Rule.K8: [Reason.due_too_early],
    }

    for code, value, old, new in (
        ("UNIT_PRICE_TOLERANCE", "1", "0,00", "1,00"),
        ("QUANTITY_TOLERANCE", "3", "0 unidade", "3 unidade"),
        ("DUE_DATE_EARLY_TOLERANCE", "2", "0 dia", "2 dia"),
        ("MAX_ITEMS_PER_DOCUMENT", "0", "40", "0"),
        ("LINE_ROUNDING_TOLERANCE", "1", "0,01", "1,00"),
        (TOTAL, "10", "2%", "10%"),
        (L1, "12000", "10.000,00", "12.000,00"),
        ("APPROVAL_LIMIT_LEVEL_2", "60000", "50.000,00", "60.000,00"),
    ):
        sentence = edited(client, administrator, code, old, new)
        r = change(client, administrator, code, value, sentence)
        assert r.status_code == 200, r.text

    after = outcomes(DocumentType.invoice)
    assert {rule: reasons(output) for rule, output in after.items()} == {
        Rule.K1: [None],
        Rule.K2: [None],
        Rule.K3: [None],
        Rule.K4: [None],
        Rule.K5: [None],
        Rule.K6: [None],
        Rule.K7: [None],
        Rule.K8: [Reason.too_many_items],
    }
    assert after[Rule.K8].findings[0].expected == {"max_items": 0}
    assert not _above(scratch, Decimal("12000"), 1)
    assert _above(scratch, Decimal("12000.01"), 1)
    assert not _above(scratch, Decimal("60000"), 2)

    # Every passage that a check cites is there, in the version in force
    for kind in DocumentType:
        outputs = outcomes(kind)
        cited = {f.passage_id for output in outputs.values() for f in output.findings}
        assert cited <= set(_passages(scratch).values())
        assert not_run(scratch, kind)
