"""The Procrastinate jobs: one moves a case, one finds the jobs that were lost.

The worker runs `procrastinate --app=app.flow.tasks.app worker`.
"""

import asyncio
import logging
import uuid
from collections.abc import Sequence

from procrastinate import (
    App,
    JobContext,
    PsycopgConnector,
    RetryStrategy,
    SyncPsycopgConnector,
)
from sqlmodel import Session, text

from app.core.config import settings
from app.core.db import engine
from app.flow.graph import advance
from app.flow.store import give_up

logger = logging.getLogger(__name__)
# Finished jobs are removed: recover alone would leave one every 10 seconds
app = App(
    connector=PsycopgConnector(conninfo=settings.LIBPQ_URL),
    worker_defaults={"delete_jobs": "successful"},
)

RETRIES = 5
STALLED_AFTER_SECONDS = 30
# Any number that no other advisory lock of this database uses
RECOVERY_LOCK = 7_301_001
# Cases that are on their way and have no job waiting or running, and whether a
# job of theirs has failed
LOST = """
SELECT c.id,
       EXISTS (SELECT 1 FROM procrastinate_jobs j
               WHERE j.lock = c.id::text AND j.status = 'failed') AS failed
FROM work_case c
WHERE c.status IN ('received', 'reading', 'checking')
  AND NOT EXISTS (SELECT 1 FROM procrastinate_jobs j
                  WHERE j.lock = c.id::text AND j.status IN ('todo', 'doing'))
"""


def _give_up(case_id: uuid.UUID) -> None:
    with Session(engine) as session:
        give_up(session, case_id)
        session.commit()


async def _hand_to_a_person(case_id: uuid.UUID) -> None:
    await asyncio.to_thread(_give_up, case_id)
    # On to the pause of the graph, from which a later step resumes
    await advance(case_id)


@app.task(
    name="process_case",
    retry=RetryStrategy(max_attempts=RETRIES, wait=10),
    pass_context=True,
)
async def process_case(context: JobContext, case_id: str) -> None:
    key = uuid.UUID(case_id)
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
    query = text("SELECT pg_try_advisory_xact_lock(:key)")
    values = {"key": RECOVERY_LOCK}
    return session.connection().execute(query, values).scalar_one() is True


def _lost_cases() -> Sequence[tuple[uuid.UUID, bool]]:
    with Session(engine) as session:
        rows = session.connection().execute(text(LOST))
        return [(case_id, failed) for case_id, failed in rows]


@app.periodic(cron="* * * * * */10")  # the sixth field is seconds
@app.task(name="recover")
async def recover(timestamp: int) -> None:  # noqa: ARG001
    # Two of these jobs can overlap, and only one may work. Not a Procrastinate
    # lock, which a stalled job would hold for ever: this one dies with its
    # connection
    with Session(engine) as session:
        if await asyncio.to_thread(_lock_recovery, session):
            await _recover()


async def _recover() -> None:
    # The job of a killed worker stays "doing" for ever
    stalled = await app.job_manager.get_stalled_jobs(
        seconds_since_heartbeat=STALLED_AFTER_SECONDS
    )
    for job in stalled:
        await app.job_manager.retry_job(job)
    # The server can stop between the commit of a route and its job.
    # In a thread, so that a slow query does not stop the heartbeat
    for case_id, failed in await asyncio.to_thread(_lost_cases):
        try:
            if failed:  # queued as if new, it could fail for ever
                await asyncio.to_thread(_give_up, case_id)
            # For a case given up, the job only takes the graph to its pause
            await process_case.configure(lock=str(case_id)).defer_async(
                case_id=str(case_id)
            )
        except Exception:
            logger.exception("Case %s: not recovered, to be tried again", case_id)
