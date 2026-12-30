"""The ERP server as a process of the tests, and its database."""

import atexit
import os
import socket
import subprocess
import sys
import time
from collections.abc import AsyncGenerator, Callable, Generator
from concurrent.futures import Future
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Thread

import httpx2
import psycopg
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.core.config import settings

# The default is the development value of .env.example
ERP_PASSWORD = os.environ.get("ERP_DB_PASSWORD", "local-erp-db-password")
ROOT = Path(__file__).parents[3]
# Not localhost: the backend calls the server by a host name too
URL = f"http://{socket.gethostname()}:8000/mcp"


def erp_database() -> psycopg.Connection:
    return psycopg.connect(
        host="erp-db",
        dbname="erp",
        user="erp",
        password=ERP_PASSWORD,
        connect_timeout=5,
        # In place of PGOPTIONS, whose role in the flow tests this server lacks
        options="-c lock_timeout=30s -c statement_timeout=60s",
    )


def bounded[T](wait: Callable[[], T], seconds: float = 20) -> T:
    """What `wait` returns, or TimeoutError. It cannot hang the tests."""
    outcome: Future[T] = Future()

    def run() -> None:
        try:
            outcome.set_result(wait())
        except BaseException as error:
            outcome.set_exception(error)

    # A daemon thread: a wait that never ends does not keep the process alive
    Thread(target=run, daemon=True).start()
    return outcome.result(timeout=seconds)


@asynccontextmanager
async def erp_session(key: str = settings.ERP_WRITE_KEY) -> AsyncGenerator[Client]:
    """A client of the running server that sends this key."""
    async with (
        httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {key}"}, timeout=15
        ) as http,
        Client(streamable_http_client(URL, http_client=http)) as client,
    ):
        yield client


def empty_erp() -> None:
    with erp_database() as erp:
        erp.execute(
            "TRUNCATE erp.payable, erp.receipt, erp.order_line,"
            " erp.purchase_order, erp.supplier"
        )


def load_reference_data() -> None:
    """What the server does at start: a running server does not do it again."""
    # erp is not an installed package
    if str(ROOT) not in sys.path:
        sys.path.append(str(ROOT))
    from erp.server import load_reference

    os.environ.setdefault("ERP_DB_PASSWORD", ERP_PASSWORD)
    load_reference()


def listening() -> bool:
    try:
        socket.create_connection(("127.0.0.1", 8000), timeout=1).close()
    except OSError:
        return False
    return True


class ErpServer:
    """Started as its container starts it, on the port it uses."""

    process: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        # Another process on the port must not pass as the new server
        if listening():
            raise AssertionError("another process already holds port 8000")
        self.process = subprocess.Popen(
            [sys.executable, "-m", "erp.server"],
            cwd=ROOT,
            env={
                **os.environ,
                "ERP_DB_PASSWORD": ERP_PASSWORD,
                "ERP_READ_KEY": settings.ERP_READ_KEY,
                "ERP_WRITE_KEY": settings.ERP_WRITE_KEY,
            },
        )
        for _ in range(150):
            code = self.process.poll()
            if code is not None:
                self.process = None
                raise AssertionError(f"the ERP server ended at start, exit code {code}")
            if listening():
                return
            time.sleep(0.2)
        self.stop()
        raise AssertionError("the ERP server did not start")

    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None and listening()

    def stop(self) -> None:
        if self.process:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=10)
            self.process = None


# One process for the whole test session
SERVER = ErpServer()
atexit.register(SERVER.stop)


def running_erp() -> Generator[ErpServer]:
    """The shared server, on an ERP database that holds the reference data."""
    empty_erp()
    if not SERVER.running():
        SERVER.stop()
        SERVER.start()
    load_reference_data()
    yield SERVER
    empty_erp()
