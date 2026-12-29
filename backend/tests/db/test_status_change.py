import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor

import pytest
from sqlalchemy import Engine
from sqlmodel import Session, select, text

from app.models import WorkCase
from app.statuses import CaseStatus, DocumentType, StatusChangeRefused, change_status
from tests.utils.scratch import add_case


def new_case(
    engine: Engine,
    status: CaseStatus,
    document_type: DocumentType = DocumentType.invoice,
) -> uuid.UUID:
    with Session(engine) as session:
        case_id = add_case(session, document_type, status).id
        session.commit()
    return case_id


def load(session: Session, case_id: uuid.UUID) -> WorkCase:
    return session.exec(select(WorkCase).where(WorkCase.id == case_id)).one()


def stored_status(engine: Engine, case_id: uuid.UUID) -> CaseStatus:
    with Session(engine) as session:
        return load(session, case_id).status


def test_a_refused_change_leaves_the_case_as_it_was(database: Engine) -> None:
    case_id = new_case(database, CaseStatus.received)

    with Session(database) as session:
        case = load(session, case_id)
        with pytest.raises(StatusChangeRefused):
            change_status(session, case, CaseStatus.approved)
        assert case.status == CaseStatus.received
        session.commit()

    assert stored_status(database, case_id) == CaseStatus.received


def test_an_allowed_change_is_written_and_left_for_the_caller_to_commit(
    database: Engine,
) -> None:
    case_id = new_case(database, CaseStatus.received)

    with Session(database) as session:
        case = load(session, case_id)
        change_status(session, case, CaseStatus.reading)
        assert case.status == CaseStatus.reading
        assert stored_status(database, case_id) == CaseStatus.received
        session.commit()

    assert stored_status(database, case_id) == CaseStatus.reading


def test_an_approved_invoice_goes_on_to_posting(database: Engine) -> None:
    case_id = new_case(database, CaseStatus.approved)

    with Session(database) as session:
        change_status(session, load(session, case_id), CaseStatus.posting)
        session.commit()

    assert stored_status(database, case_id) == CaseStatus.posting


@pytest.mark.parametrize("document_type", ["contract", "amendment", "delivery_sheet"])
def test_only_an_invoice_goes_on_to_posting(
    database: Engine, document_type: str
) -> None:
    case_id = new_case(database, CaseStatus.approved, DocumentType(document_type))

    with Session(database) as session:
        with pytest.raises(StatusChangeRefused):
            change_status(session, load(session, case_id), CaseStatus.posting)
        session.commit()

    assert stored_status(database, case_id) == CaseStatus.approved


@pytest.mark.parametrize("end", ["rejected", "sent_back", "posted"])
def test_an_end_status_stays(database: Engine, end: str) -> None:
    case_id = new_case(database, CaseStatus(end))

    with Session(database) as session:
        case = load(session, case_id)
        for new in CaseStatus:
            with pytest.raises(StatusChangeRefused):
                change_status(session, case, new)
        session.commit()

    assert stored_status(database, case_id) == end


def wait_until_blocked(engine: Engine, change: Future[None]) -> None:
    """Returns when a session of this database waits for a lock."""
    waiting = text(
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE wait_event_type = 'Lock' AND datname = current_database()"
    )
    deadline = time.monotonic() + 30
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as watcher:
        while not watcher.execute(waiting).scalar_one():
            assert not change.done(), "the second change did not wait for the first"
            assert time.monotonic() < deadline, "the second change never started"
            time.sleep(0.05)


def test_of_two_sessions_changing_the_same_case_only_one_wins(
    database: Engine,
) -> None:
    case_id = new_case(database, CaseStatus.waiting_approval)

    with Session(database) as first, Session(database) as second:
        winner = load(first, case_id)
        loser = load(second, case_id)

        def reject() -> None:
            change_status(second, loser, CaseStatus.rejected)
            second.commit()

        with ThreadPoolExecutor(max_workers=1) as pool:
            change_status(first, winner, CaseStatus.approved)
            try:
                late = pool.submit(reject)
                wait_until_blocked(database, late)
            finally:
                first.commit()
            with pytest.raises(StatusChangeRefused):
                late.result(timeout=30)

    assert stored_status(database, case_id) == CaseStatus.approved
