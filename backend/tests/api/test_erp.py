"""The ERP is apart: its own database, its own server, its named tools."""

import asyncio
import os
import socket
import subprocess
import sys
import time
from collections.abc import Generator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from mcp import Client
from sqlalchemy import make_url

from app.core.config import settings

# The default is the development value of .env.example
ERP_PASSWORD = os.environ.get("ERP_DB_PASSWORD", "local-erp-db-password")
BACKEND_DIR = Path(__file__).parents[2]
# Every tool, with a value for every parameter it has
CALLS: dict[str, dict[str, Any]] = {
    "get_supplier": {"cnpj": "00000014000100", "name": "Fornecedor Fictício"},
    "get_order": {"order_number": "PO4471"},
    "get_receipts": {"order_number": "PO4471"},
    "list_payables": {"supplier_cnpj": "00000014000100", "invoice_number": "819"},
    "create_payable": {
        "write_key": "00000014000100:819",
        "supplier_cnpj": "00000014000100",
        "invoice_number": "819",
        "order_number": "PO4471",
        "amount": "5900.00",
        "payment_date": "2026-12-21",
    },
}


def erp_database(
    user: str | None = "erp", password: str | None = ERP_PASSWORD
) -> psycopg.Connection:
    return psycopg.connect(
        host="erp-db", dbname="erp", user=user, password=password, connect_timeout=5
    )


def test_the_application_database_user_cannot_reach_the_erp_tables() -> None:
    url = make_url(str(settings.DATABASE_URL))
    with psycopg.connect(
        host=url.host,
        port=url.port,
        dbname=url.database,
        user=url.username,
        password=url.password,
    ) as application:
        row = application.execute("SELECT to_regnamespace('erp')").fetchone()
        assert row == (None,)

    with pytest.raises(psycopg.OperationalError):
        erp_database(url.username, url.password)
    # The server is up, so the refusal above was about the user
    with erp_database() as erp:
        erp.execute("SELECT count(*) FROM erp.payable")


def test_the_erp_refuses_a_second_payable_with_the_same_write_key() -> None:
    insert = (
        "INSERT INTO erp.payable"
        " (write_key, supplier_cnpj, invoice_number, amount, payment_date)"
        " VALUES ('00000014000100:819', '00000014000100', '819', 5900.00,"
        " '2026-12-21')"
    )
    with erp_database() as erp:
        erp.execute(
            "INSERT INTO erp.supplier (cnpj, name)"
            " VALUES ('00000014000100', 'Fornecedor Fictício')"
        )
        erp.execute(insert)
        with pytest.raises(psycopg.errors.UniqueViolation):
            erp.execute(insert)
        erp.rollback()


def test_the_api_starts_when_the_erp_server_is_off() -> None:
    start = (
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "with TestClient(app) as client:\n"
        "    r = client.get('/api/v1/utils/health-check/')\n"
        "    assert r.status_code == 200\n"
    )
    subprocess.run(
        [sys.executable, "-c", start],
        cwd=BACKEND_DIR,
        env={**os.environ, "ERP_URL": "http://127.0.0.1:1/mcp"},
        check=True,
    )


@pytest.fixture
def erp_server_url() -> Generator[str]:
    """The server started as its container starts it, on the port it uses."""
    process = subprocess.Popen(
        [sys.executable, "-m", "erp.server"], cwd=BACKEND_DIR.parent
    )
    try:
        for _ in range(150):
            try:
                socket.create_connection(("127.0.0.1", 8000), timeout=1).close()
                break
            except OSError:
                time.sleep(0.2)
        else:
            pytest.fail("the ERP server did not start")
        # Not localhost: the backend calls the server by a host name too
        yield f"http://{socket.gethostname()}:8000/mcp"
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_the_erp_server_names_five_tools_that_do_nothing_yet(
    erp_server_url: str,
) -> None:
    async def call_every_tool() -> tuple[list[Any], list[Any]]:
        async with Client(erp_server_url) as client:
            tools = (await client.list_tools()).tools
            results = [await client.call_tool(*call) for call in CALLS.items()]
            # An invoice without an order number: accepted as an argument
            without_order = {**CALLS["create_payable"], "order_number": None}
            results.append(await client.call_tool("create_payable", without_order))
        return tools, results

    tools, results = asyncio.run(call_every_tool())

    assert {tool.name: set(tool.input_schema["properties"]) for tool in tools} == {
        name: set(arguments) for name, arguments in CALLS.items()
    }
    assert all(tool.output_schema for tool in tools)
    for result in results:
        assert result.is_error
        assert "not_implemented" in result.content[0].text
