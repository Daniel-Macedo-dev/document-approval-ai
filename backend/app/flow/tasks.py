"""The Procrastinate jobs: one moves a case, one finds the jobs that were lost.

The worker runs `procrastinate --app=app.flow.tasks.app worker`.
"""

import asyncio
import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from procrastinate import (
    App,
    JobContext,
    PsycopgConnector,
    RetryStrategy,
    SyncPsycopgConnector,
)
from sqlalchemy.exc import DBAPIError
from sqlmodel import Session, text

from app.core.config import settings
from app.core.db import engine
from app.flow import erp
from app.flow.graph import TO_POST, advance
from app.flow.store import give_up
from app.models import WorkCase

logger = logging.getLogger(__name__)
# Finished jobs are removed: recover alone would leave one every 10 seconds
app = App(
    connector=PsycopgConnector(conninfo=settings.LIBPQ_URL),
    worker_defaults={"delete_jobs": "successful"},
)

RETRIES = 5
STALLED_AFTER_SECONDS = 30
# Longer than any honest run of a job: the model alone may take 10 minutes
STUCK_AFTER_SECONDS = 30 * 60
# Any number that no other advisory lock of this database uses
RECOVERY_LOCK = 7_301_001
# The database ends the transaction of that lock when it is idle for longer, as
# it is for a whole recover. An honest one ends well inside this
RECOVERY_IDLE_SECONDS = 60
STUCK = """
SELECT j.id FROM procrastinate_jobs j
WHERE j.task_name = 'process_case' AND j.status = 'doing'
  AND (SELECT max(e.at) FROM procrastinate_events e
       WHERE e.job_id = j.id AND e.type = 'started')
      < now() - :seconds * interval '1 second'
"""
# Cases that a job must move and that have none waiting or running, and whether
# a job of theirs has failed. A rejected or sent-back case is one of them until
# its graph has ended: until its last checkpoint has seen the step "wait" end.
# So is an approved case that is not an invoice, until it has seen "post" end,
# and a waiting case that was not asked why it waits. That one has its route, so
# an old failed job is no reason to give it up
LOST = """
SELECT c.id,
       c.status NOT IN ('waiting_review', 'waiting_approval')
       AND EXISTS (SELECT 1 FROM procrastinate_jobs j
                   WHERE j.lock = c.id::text AND j.status = 'failed') AS failed
FROM work_case c JOIN document d ON d.id = c.document_id
WHERE (c.status IN ('received', 'reading', 'checking', 'posting')
       OR (c.status = 'approved' AND d.type = 'invoice')
       OR (c.status IN ('waiting_review', 'waiting_approval')
           AND EXISTS (SELECT 1 FROM run r
                       WHERE r.id = c.current_run_id AND r.explanation IS NULL))
       OR (c.status IN ('approved', 'rejected', 'sent_back')
           AND (SELECT p.checkpoint -> 'versions_seen'
                       -> CASE c.status WHEN 'approved' THEN 'post' ELSE 'wait' END
                       IS NULL
                FROM checkpoints p WHERE p.thread_id = c.id::text
                ORDER BY p.checkpoint_id DESC LIMIT 1)))
  AND NOT EXISTS (SELECT 1 FROM procrastinate_jobs j
                  WHERE j.lock = c.id::text AND j.status IN ('todo', 'doing'))
"""


def _give_up(case_id: uuid.UUID) -> None:
    with Session(engine) as session:
        give_up(session, case_id)  # nothing for a case routed or decided
        session.commit()


async def _hand_to_a_person(case_id: uuid.UUID) -> None:
    await asyncio.to_thread(_give_up, case_id)
    # On to the pause of the graph, from which a later step resumes
    await advance(case_id)


def _to_post(case_id: uuid.UUID) -> bool:
    with Session(engine) as session:
        case = session.get(WorkCase, case_id)
        return case is not None and case.status in TO_POST


@app.task(
    name="process_case",
    retry=RetryStrategy(max_attempts=RETRIES, wait=10),
    pass_context=True,
)
async def process_case(context: JobContext, case_id: str) -> None:
    key = uuid.UUID(case_id)
    if await asyncio.to_thread(_to_post, key):  # never goes back to a person
        try:
            await advance(key)
        except erp.ErpUnavailable:  # the case stays posting, and is queued again
            logger.warning("The ERP did not answer for case %s", key, exc_info=True)
        return
    attempts = context.job.attempts  # the runs before this one
    if attempts > RETRIES:
        # recover retries the job of a dead worker with no limit
        logger.error("Case %s: its job came back too often to be run", case_id)
        await _hand_to_a_person(key)
        return
    last = attempts == RETRIES
    try:
        await advance(key, retry_erp=not last)
    except Exception:
        if last:
            logger.exception("Case %s: its last attempt failed", case_id)
            await _hand_to_a_person(key)
        raise  # the job is kept as failed


def queue_case(case_id: uuid.UUID) -> None:
    """For the API, after its commit. One job at a time runs for a case."""
    sender = App(connector=SyncPsycopgConnector(conninfo=settings.LIBPQ_URL))
    with sender.open():
        job = sender.configure_task(process_case.name, lock=str(case_id))
        job.defer(case_id=str(case_id))


def _lock_recovery(session: Session) -> bool:
    connection = session.connection()
    idle = text("SELECT set_config('idle_in_transaction_session_timeout', :t, true)")
    connection.execute(idle, {"t": f"{RECOVERY_IDLE_SECONDS}s"})
    query = text("SELECT pg_try_advisory_xact_lock(:key)")
    return connection.execute(query, {"key": RECOVERY_LOCK}).scalar_one() is True


def _stuck_jobs() -> Sequence[int]:
    with Session(engine) as session:
        values = {"seconds": STUCK_AFTER_SECONDS}
        return session.connection().execute(text(STUCK), values).scalars().all()


def _lost_cases() -> Sequence[tuple[uuid.UUID, bool]]:
    with Session(engine) as session:
        rows = session.connection().execute(text(LOST))
        return [(case_id, failed) for case_id, failed in rows]


@app.periodic(cron="* * * * * */10")  # the sixth field is seconds
@app.task(name="recover")
async def recover(timestamp: int) -> None:  # noqa: ARG001
    # Two of these jobs can overlap, and only one may work. Not a Procrastinate
    # lock, which a stalled job would hold for ever: this one dies with its
    # transaction
    with Session(engine) as session:
        if not await asyncio.to_thread(_lock_recovery, session):
            return
        await _recover()
        try:
            session.commit()  # frees the lock
        except DBAPIError:  # the database ended the transaction meanwhile
            logger.warning("Recovery took so long that it lost its lock", exc_info=True)


async def _recover() -> None:
    # The job of a killed worker stays "doing" for ever
    stalled = await app.job_manager.get_stalled_jobs(
        seconds_since_heartbeat=STALLED_AFTER_SECONDS
    )
    # So does one whose end could not be written, though its worker still beats.
    # A run that is in fact alive does no harm: each step locks and looks again
    stuck = await asyncio.to_thread(_stuck_jobs)
    for job_id in {job.id for job in stalled if job.id} | set(stuck):
        await app.job_manager.retry_job_by_id_async(job_id, retry_at=datetime.now(UTC))
    # The server can stop between the commit of a route and its job.
    # In a thread, so that a slow query does not stop the heartbeat
    for case_id, failed in await asyncio.to_thread(_lost_cases):
        try:
            if failed:  # queued as if new, it could fail for ever
                await asyncio.to_thread(_give_up, case_id)
            # For a case given up, the job only takes the graph to its pause, and
            # for a rejected or sent-back one to its end
            await process_case.configure(lock=str(case_id)).defer_async(
                case_id=str(case_id)
            )
        except Exception:
            logger.exception("Case %s: not recovered, to be tried again", case_id)
