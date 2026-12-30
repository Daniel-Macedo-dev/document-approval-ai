"""The worker of the kill tests: the real one, with a fixed reading and a hold.

MARKS is a file that gets one line for each reading, post step and write. HOLD
says where a step waits, so that the test can kill the process there. NO_KEY
makes every write have another key, as an ERP without the unique key would see it.
"""

import asyncio
import os
import uuid
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app import reading
from app.flow import erp, graph, tasks
from app.reading import Reading, ReadingCall, sheet_name
from app.statuses import DocumentType
from tests.checks.make import VALE_NAME
from tests.flow.story import reading_of

HOLD = os.environ.get("HOLD")  # "read", "check", "post", "before_write" or "written"
SECONDS = float(os.environ.get("HOLD_SECONDS", "300"))


async def reached(point: str) -> None:
    with Path(os.environ["MARKS"]).open("a") as marks:
        marks.write(f"{point}\n")
    if HOLD == point:
        # Blocks only the thread of the step: the heartbeat goes on
        await asyncio.sleep(SECONDS)


real_read = reading.read_document


async def read_document(content: bytes, type: DocumentType) -> Reading:
    await reached("read")
    if type == DocumentType.delivery_sheet:  # the real reader, see ask_name
        return await real_read(content, type)
    if type == DocumentType.contract:  # a number that no stored contract has
        return reading_of("contracts/ct-01", number="CT-032")
    return reading_of("inv-12")


async def ask_name(
    _text: str, schema: type[BaseModel], **_kwargs: Any
) -> tuple[BaseModel, ReadingCall]:
    """The model's answer to the one question of a sheet: none is recorded."""
    call = ReadingCall(
        step="read_sheet",
        model="test",
        tokens_in=0,
        tokens_out=0,
        latency_ms=0,
        status="ok",
    )
    answer = dict.fromkeys(schema.model_fields) | {"supplier_name": VALE_NAME}
    return schema.model_validate(answer), call


real_check = graph.check


def check(state: graph.State, *, retry_erp: bool = False) -> None:
    asyncio.run(reached("check"))  # the reading is committed
    real_check(state, retry_erp=retry_erp)


real_post = graph.post


def post(state: graph.State) -> None:
    asyncio.run(reached("post"))  # a step runs in a thread, which has no loop
    real_post(state)


real_call = erp.call


async def call(tool: str, /, **arguments: Any) -> Any:
    if tool != "create_payable":
        return await real_call(tool, **arguments)
    await reached("before_write")
    if os.environ.get("NO_KEY"):
        arguments["write_key"] = uuid.uuid4().hex
    result = await real_call(tool, **arguments)
    await reached("written")
    return result


async def main() -> None:
    reading.read_document = read_document
    sheet_name.ask = ask_name
    graph.check = check  # build() takes each step from the module each time
    graph.post = post
    erp.call = call
    async with tasks.app.open_async():
        # The job rows stay, so that a test can see how often a job ran
        await tasks.app.run_worker_async(delete_jobs="never")


if __name__ == "__main__":
    asyncio.run(main())
