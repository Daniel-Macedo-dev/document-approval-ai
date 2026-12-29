"""The LangGraph graph of a case: read, check, then wait for a person.

A step that was cut off runs again from its start, so each one looks at what is
stored first and can be run twice. The steps are plain functions, which
LangGraph runs in a thread: the reading and the database calls block, and on the
worker's loop they would stop its heartbeat, so that it would seem to be dead
and its job would be started twice.
"""

import asyncio
import threading
import uuid
from typing import TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import START, StateGraph
from langgraph.types import interrupt
from sqlmodel import Session

from app import reading
from app.core.config import settings
from app.core.db import engine
from app.flow.erp import ErpUnavailable
from app.flow.facts import gather
from app.flow.store import record_checks, run_checks, save_reading
from app.models import Document, Run, WorkCase, get_datetime_utc
from app.statuses import CaseStatus, RunStatus, change_status

READER = threading.Lock()  # PDFium cannot read two documents at once


class State(TypedDict):
    case_id: str


def _load(session: Session, state: State) -> tuple[WorkCase, Document]:
    case = session.get_one(WorkCase, uuid.UUID(state["case_id"]))
    return case, session.get_one(Document, case.document_id)


def read(state: State) -> None:
    with Session(engine) as session:
        case, document = _load(session, state)
        if case.status == CaseStatus.received:
            change_status(session, case, CaseStatus.reading)
            session.commit()
        if case.current_run_id:
            return
        content = (settings.FILES_DIR / document.fingerprint).read_bytes()
        type = document.type
    started_at = get_datetime_utc()
    with READER:
        result = asyncio.run(reading.read_document(content, type))
    with Session(engine) as session:
        case, document = _load(session, state)
        # Another worker may have taken the job while this one was reading. The
        # lock holds the row until the commit
        session.refresh(case, with_for_update=True)
        if case.current_run_id or case.status != CaseStatus.reading:
            return
        save_reading(session, case, document, result, started_at)
        session.commit()


def check(state: State, *, retry_erp: bool = False) -> None:
    """With `retry_erp`, an ERP that does not answer fails the step."""
    with Session(engine) as session:
        case, _ = _load(session, state)
        if case.status not in (CaseStatus.reading, CaseStatus.checking):
            return
        assert case.current_run_id
        run = session.get_one(Run, case.current_run_id)
        if case.status == CaseStatus.reading and run.status == RunStatus.done:
            change_status(session, case, CaseStatus.checking)
            session.commit()
        facts = asyncio.run(gather(session, case))
        if retry_erp and not facts.erp_answered:
            raise ErpUnavailable("no answer: the case is to be checked again")
        # Another worker may have routed the case meanwhile. The lock holds the
        # row until the commit
        session.refresh(case, with_for_update=True)
        if case.status not in (CaseStatus.reading, CaseStatus.checking):
            return
        record_checks(session, case, facts, run_checks(facts))
        session.commit()


def wait(state: State) -> None:
    interrupt(state["case_id"])  # nothing is written in this step


async def advance(case_id: uuid.UUID, *, retry_erp: bool = False) -> None:
    """Takes a case as far as it can go without a person."""
    config: RunnableConfig = {"configurable": {"thread_id": str(case_id)}}

    def check_step(state: State) -> None:
        check(state, retry_erp=retry_erp)

    async with AsyncPostgresSaver.from_conn_string(settings.LIBPQ_URL) as saver:
        builder = StateGraph(State)  # ty: ignore[invalid-argument-type]  # a TypedDict
        builder.add_sequence([("read", read), ("check", check_step), ("wait", wait)])
        builder.add_edge(START, "read")
        graph = builder.compile(checkpointer=saver)
        snapshot = await graph.aget_state(config)
        if snapshot.interrupts:  # it waits for a person
            return
        step: State | None = None  # None: run the step that was cut off again
        if snapshot.created_at is None:
            step = {"case_id": str(case_id)}
        await graph.ainvoke(step, config, durability="sync")
