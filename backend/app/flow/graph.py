"""The LangGraph graph of a case: read, check, explain, wait for a person, post.

A step that was cut off runs again from its start, so each one looks at what is
stored first and can be run twice. The steps are plain functions, which
LangGraph runs in a thread: the reading and the database calls block, and on the
worker's loop they would stop its heartbeat, so that it would seem to be dead
and its job would be started twice.

Where a run starts is read from the status of the case, not from the last
checkpoint: a late worker can leave a checkpoint that is not the pause.
"""

import asyncio
import logging
import threading
import uuid
from datetime import timedelta
from decimal import Decimal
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
from app.explanation import explain
from app.explanation.model import by_model
from app.flow import erp
from app.flow.facts import gather, left_out_of_sum
from app.flow.store import record_checks, run_checks, save_reading, stored_reading
from app.flow.view import case_checks, for_every_reader
from app.models import Document, ModelCall, Run, WorkCase, get_datetime_utc
from app.reading import Reading, ReadingCall
from app.schemas.cases import CaseCheck
from app.statuses import CaseStatus, DocumentType, Reason, RunStatus, change_status

logger = logging.getLogger(__name__)
READER = threading.Lock()  # PDFium cannot read two documents at once
# Approved, and the payable may still have to be written
TO_POST = (CaseStatus.approved, CaseStatus.posting)
# Routed, and a person has not decided yet
WAITING = (CaseStatus.waiting_review, CaseStatus.waiting_approval)
# Decided, with nothing left to do: the graph ends
TURNED_DOWN = (CaseStatus.rejected, CaseStatus.sent_back)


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
            raise erp.ErpUnavailable("no answer: the case is to be checked again")
        # Another worker may have routed the case meanwhile. The lock holds the
        # row until the commit
        session.refresh(case, with_for_update=True)
        if case.status not in (CaseStatus.reading, CaseStatus.checking):
            return
        record_checks(session, case, facts, run_checks(facts))
        session.commit()


def _unexplained(
    session: Session, case_id: uuid.UUID, *, lock: bool = False
) -> Run | None:
    """The run of a waiting case that was not asked why it waits."""
    case = session.get_one(WorkCase, case_id, with_for_update=lock)
    if case.status not in WAITING or not case.current_run_id:
        return None
    run = session.get_one(Run, case.current_run_id)
    return run if run.explanation is None else None


def _to_tell(
    session: Session, case_id: uuid.UUID, run_id: uuid.UUID
) -> tuple[list[CaseCheck], bool]:
    """What a text is made of: the checks, and whether the sum of K6 is partial."""
    checks = for_every_reader(session, case_checks(session, run_id))
    reasons = (f.reason for check in checks for f in check.findings)
    partial = Reason.total_above_tolerance in reasons and left_out_of_sum(
        session, session.get_one(WorkCase, case_id)
    )
    return checks, partial


def explain_step(state: State) -> None:
    """Stores why the case waits, when that can be said. The route is committed.

    The text is made with no lock and no open transaction, as the model may take
    minutes. It is stored only if it still tells what the case holds, and only one
    of the workers that made one stores it.
    """
    case_id = uuid.UUID(state["case_id"])
    while True:
        with Session(engine) as session:
            run = _unexplained(session, case_id)
            if not run:
                return
            run_id = run.id
            checks, partial = _to_tell(session, case_id, run_id)
        explanation = explain(checks, partial)
        call: ReadingCall | None = None
        # The model is not told that a sum is partial, so it is not asked then
        if explanation and settings.EXPLANATION_BY_MODEL and not partial:
            explanation, call = by_model(checks, explanation)
        with Session(engine) as session:
            run = _unexplained(session, case_id, lock=True)
            if not run:
                return
            # New results came while the text was made: it is made again
            if run.id != run_id or (checks, partial) != _to_tell(
                session, case_id, run_id
            ):
                continue
            # {} says that nothing can be said; NULL, that these results were not asked
            run.explanation = explanation.model_dump(mode="json") if explanation else {}
            session.add(run)
            if call:
                session.add(
                    ModelCall(run_id=run_id, cost=Decimal(0), **call.model_dump())
                )
            session.commit()
            return


def wait(state: State) -> None:
    with Session(engine) as session:
        if _load(session, state)[0].status in TURNED_DOWN:
            return  # also when it was decided before the graph got here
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


def _terms(row: dict[str, Any]) -> tuple[Any, ...]:
    """What must be equal for a payable to be the one that was approved."""
    return Decimal(row["amount"]), row["payment_date"], row["order_number"]


async def _write(sent: dict[str, Any]) -> bool:
    """Writes the payable. False: the ERP holds another one under this write key."""
    answer = await erp.call("create_payable", **sent)
    if answer["created"]:
        return True
    # The key was there already: from a try that was cut off, or from someone else
    found = await erp.call(
        "list_payables",
        supplier_cnpj=sent["supplier_cnpj"],
        invoice_number=sent["invoice_number"],
    )
    held = next((p for p in found if p["payable_id"] == answer["payable_id"]), None)
    if held and _terms(held) == _terms(sent):
        return True
    logger.error(
        "The ERP holds another payable under this key: sent %s, found %s",
        sent,
        held or found,
    )
    return False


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
    if not asyncio.run(_write(written)):
        return  # it stays posting too: a person must look at the ERP
    with Session(engine) as session:
        case, _ = _load(session, state)
        session.refresh(case, with_for_update=True)
        if case.status == CaseStatus.posting:  # or another worker ended it
            change_status(session, case, CaseStatus.posted)
            session.commit()


def _first_step(state: State) -> str:
    with Session(engine) as session:
        return "post" if _load(session, state)[0].status in TO_POST else "read"


def build(
    saver: AsyncPostgresSaver, *, retry_erp: bool = False
) -> CompiledStateGraph[Any, Any, Any, Any]:
    def check_step(state: State) -> None:
        check(state, retry_erp=retry_erp)

    builder = StateGraph(State)  # ty: ignore[invalid-argument-type]  # a TypedDict
    builder.add_sequence(
        [
            ("read", read_step),
            ("check", check_step),
            ("explain", explain_step),
            ("wait", wait),
        ]
    )
    builder.add_node("post", post)
    builder.add_conditional_edges(START, _first_step, ["read", "post"])
    return builder.compile(checkpointer=saver)


async def advance(case_id: uuid.UUID, *, retry_erp: bool = False) -> None:
    """Takes a case as far as it can go without a person."""
    config: RunnableConfig = {"configurable": {"thread_id": str(case_id)}}
    with Session(engine) as session:
        status = session.get_one(WorkCase, case_id).status
    approved = status in TO_POST
    async with AsyncPostgresSaver.from_conn_string(settings.LIBPQ_URL) as saver:
        graph = build(saver, retry_erp=retry_erp)
        snapshot = await graph.aget_state(config)
        # New results or a lost job leave no text, also when no step is left to run
        if status in WAITING:
            await asyncio.to_thread(explain_step, {"case_id": str(case_id)})
        if snapshot.interrupts and not approved and status not in TURNED_DOWN:
            return  # it waits for a person
        step: State | None = None  # None: run the step that was cut off again
        if snapshot.created_at is None or approved:  # approved: a new run
            step = {"case_id": str(case_id)}
        await graph.ainvoke(step, config, durability="sync")
