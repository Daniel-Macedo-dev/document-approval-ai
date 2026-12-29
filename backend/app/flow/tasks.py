"""The Procrastinate jobs: one moves a case, one finds the jobs that were lost.

The worker runs `procrastinate --app=app.flow.tasks.app worker`.
"""

import asyncio
import logging
import uuid
from collections.abc import Sequence

from procrastinate import App, PsycopgConnector, RetryStrategy, SyncPsycopgConnector
from sqlmodel import Session, text

from app.core.config import settings
from app.core.db import engine
from app.flow.erp import ErpUnavailable
from app.flow.graph import advance

logger = logging.getLogger(__name__)
app = App(connector=PsycopgConnector(conninfo=settings.LIBPQ_URL))

STALLED_AFTER_SECONDS = 30
# Cases that a job must move and that have none waiting or running
LOST = """
SELECT c.id FROM work_case c JOIN document d ON d.id = c.document_id
WHERE (c.status IN ('received', 'posting')
       OR (c.status = 'approved' AND d.type = 'invoice'))
  AND NOT EXISTS (SELECT 1 FROM procrastinate_jobs j
                  WHERE j.lock = c.id::text AND j.status IN ('todo', 'doing'))
"""


@app.task(name="process_case", retry=RetryStrategy(max_attempts=5, wait=10))
async def process_case(case_id: str) -> None:
    try:
        await advance(uuid.UUID(case_id))
    except ErpUnavailable:  # the case stays posting, and is queued again
        logger.warning("The ERP did not answer for case %s", case_id, exc_info=True)


def queue_case(case_id: uuid.UUID) -> None:
    """For the API, after its commit. One job at a time runs for a case."""
    sender = App(connector=SyncPsycopgConnector(conninfo=settings.LIBPQ_URL))
    with sender.open():
        job = sender.configure_task(process_case.name, lock=str(case_id))
        job.defer(case_id=str(case_id))


def _lost_cases() -> Sequence[uuid.UUID]:
    with Session(engine) as session:
        return session.connection().execute(text(LOST)).scalars().all()


@app.periodic(cron="* * * * * */10")  # the sixth field is seconds
@app.task(name="recover")
async def recover(timestamp: int) -> None:  # noqa: ARG001
    # The job of a killed worker stays "doing" for ever
    stalled = await app.job_manager.get_stalled_jobs(
        seconds_since_heartbeat=STALLED_AFTER_SECONDS
    )
    for job in stalled:
        await app.job_manager.retry_job(job)
    # The server can stop between the commit of a route and its job.
    # In a thread, so that a slow query does not stop the heartbeat
    for case_id in await asyncio.to_thread(_lost_cases):
        await process_case.configure(lock=str(case_id)).defer_async(
            case_id=str(case_id)
        )
