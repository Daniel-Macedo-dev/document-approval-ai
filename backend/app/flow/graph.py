"""The LangGraph graph of a case: read, check, wait for a person, post.

A step that was cut off runs again from its start, so each one looks at what is
stored first and can be run twice. The steps are plain functions, which
LangGraph runs in a thread: the reading and the database calls block, and on the
worker's loop they would stop its heartbeat, so that it would seem to be dead
and its job would be started twice.

Where a run starts is read from the status of the case, not from the last
checkpoint: a late worker can leave a checkpoint that is not the pause.
"""

import asyncio
import threading
import uuid
from datetime import timedelta
from typing import Any, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import interrupt
from sqlmodel import Session

from app import reading
from app.checks.common import as_cnpj, as_date, as_number, printed, read
from app.core.config import settings
from app.core.db import engine
from app.decisions.rules import total_as_read
from app.flow import erp
from app.flow.facts import gather
from app.flow.store import record_checks, run_checks, save_reading, stored_reading
from app.models import Document, Run, WorkCase, get_datetime_utc
from app.reading import Reading
from app.statuses import CaseStatus, DocumentType, RunStatus, change_status

READER = threading.Lock()  # PDFium cannot read two documents at once
# Approved, and the payable may still have to be written
TO_POST = (CaseStatus.approved, CaseStatus.posting)


class State(TypedDict):
    case_id: str


def _load(session: Session, state: State) -> tuple[WorkCase, Document]:
    case = session.get_one(WorkCase, uuid.UUID(state["case_id"]))
    return case, session.get_one(Document, case.document_id)


def read_step(state: State) -> None:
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


def check(state: State) -> None:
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
        record_checks(session, case, facts, run_checks(facts))
        session.commit()


def wait(state: State) -> None:
    interrupt(state["case_id"])  # nothing is written in this step


def payable(case: WorkCase, stored: Reading) -> dict[str, Any]:
    """What the ERP is asked to write: the same at every try."""
    due = read(stored, "due_date", as_date)[0]
    total = total_as_read(stored)
    cnpj = as_cnpj(case.supplier_cnpj or "")
    number = read(stored, "number", as_number)[0]
    assert due and total and cnpj and number  # or it could not be approved
    due += timedelta(days={5: 2, 6: 1}.get(due.weekday(), 0))  # paid on Monday
    return {
        "write_key": f"{cnpj}:{number}",
        "supplier_cnpj": cnpj,
        "invoice_number": printed(stored, "number"),
        "order_number": case.order_number,
        "amount": str(total),
        "payment_date": due.isoformat(),
    }


def post(state: State) -> None:
    with Session(engine) as session:
        case, document = _load(session, state)
        if document.type != DocumentType.invoice:
            return
        session.refresh(case, with_for_update=True)
        if case.status == CaseStatus.approved:
            change_status(session, case, CaseStatus.posting)
        if case.status != CaseStatus.posting:
            return
        written = payable(case, stored_reading(session, case, document))
        session.commit()
    # ErpUnavailable means "not known": the case stays posting and is tried again
    asyncio.run(erp.call("create_payable", **written))
    with Session(engine) as session:
        case, _ = _load(session, state)
        session.refresh(case, with_for_update=True)
        if case.status == CaseStatus.posting:  # or another worker ended it
            change_status(session, case, CaseStatus.posted)
            session.commit()


def _first_step(state: State) -> str:
    with Session(engine) as session:
        return "post" if _load(session, state)[0].status in TO_POST else "read"


def build(saver: AsyncPostgresSaver) -> CompiledStateGraph[Any, Any, Any, Any]:
    builder = StateGraph(State)  # ty: ignore[invalid-argument-type]  # a TypedDict
    builder.add_sequence([("read", read_step), ("check", check), ("wait", wait)])
    builder.add_node("post", post)
    builder.add_conditional_edges(START, _first_step, ["read", "post"])
    return builder.compile(checkpointer=saver)


async def advance(case_id: uuid.UUID) -> None:
    """Takes a case as far as it can go without a person."""
    config: RunnableConfig = {"configurable": {"thread_id": str(case_id)}}
    with Session(engine) as session:
        approved = session.get_one(WorkCase, case_id).status in TO_POST
    async with AsyncPostgresSaver.from_conn_string(settings.LIBPQ_URL) as saver:
        graph = build(saver)
        snapshot = await graph.aget_state(config)
        if snapshot.interrupts and not approved:  # it waits for a person
            return
        step: State | None = None  # None: run the step that was cut off again
        if snapshot.created_at is None or approved:  # approved: a new run
            step = {"case_id": str(case_id)}
        await graph.ainvoke(step, config, durability="sync")
