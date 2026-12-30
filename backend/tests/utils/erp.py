"""The ERP server as a process of the tests, and its database."""

import os
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import Future
from pathlib import Path
from threading import Thread

import psycopg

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


def empty_erp() -> None:
    with erp_database() as erp:
        erp.execute(
            "TRUNCATE erp.payable, erp.receipt, erp.order_line,"
            " erp.purchase_order, erp.supplier"
        )


class ErpServer:
    """Started as its container starts it, on the port it uses."""

    process: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        self.process = subprocess.Popen(
            [sys.executable, "-m", "erp.server"],
            cwd=ROOT,
            env={**os.environ, "ERP_DB_PASSWORD": ERP_PASSWORD},
        )
        for _ in range(150):
            try:
                socket.create_connection(("127.0.0.1", 8000), timeout=1).close()
                return
            except OSError:
                time.sleep(0.2)
        raise AssertionError("the ERP server did not start")

    def stop(self) -> None:
        if self.process:
            self.process.terminate()
            self.process.wait(timeout=10)
            self.process = None
