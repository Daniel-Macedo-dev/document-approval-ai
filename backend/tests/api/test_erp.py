"""The ERP is apart: its own database, its own server, its named tools."""

import asyncio
import os
import socket
import subprocess
import sys
import time
from collections.abc import Generator
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import psycopg
import pytest
from mcp.shared.exceptions import MCPError
from sqlalchemy import make_url

from app.core.config import settings
from app.flow import erp as erp_client
from tests.utils.erp import (
    ERP_PASSWORD,
    ROOT,
    URL,
    ErpServer,
    bounded,
    erp_database,
    erp_session,
    running_erp,
)

BACKEND_DIR = Path(__file__).parents[2]
SUPPLIER = "00000014000100"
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


def test_the_application_database_user_cannot_reach_the_erp_tables() -> None:
    url = make_url(str(settings.DATABASE_URL))
    with psycopg.connect(
        host=url.host,
        port=url.port,
        dbname=url.database,
        user=url.username,
        password=url.password,
        connect_timeout=5,
    ) as application:
        row = application.execute("SELECT to_regnamespace('erp')").fetchone()
        assert row == (None,)

    with pytest.raises(psycopg.OperationalError):
        psycopg.connect(
            host="erp-db",
            dbname="erp",
            user=url.username,
            password=url.password,
            connect_timeout=5,
        )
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
        timeout=60,
    )


@pytest.fixture
def erp_server() -> Generator[ErpServer]:
    yield from running_erp()


def call_tools(*calls: tuple[str, dict[str, Any]]) -> list[Any]:
    """The results of the tools, called one after the other."""

    async def call_each() -> list[Any]:
        async with erp_session() as client:
            return [await client.call_tool(*call) for call in calls]

    return bounded(lambda: asyncio.run(call_each()))


def ask(*calls: tuple[str, dict[str, Any]]) -> list[Any]:
    """The answers of the tools. A list or a null arrives under "result"."""
    results = call_tools(*calls)
    assert not any(result.is_error for result in results), results
    contents = [result.structured_content for result in results]
    return [content.get("result", content) for content in contents]


def payables() -> list[tuple[Any, ...]]:
    with erp_database() as erp:
        return erp.execute(
            "SELECT payable_id, write_key, invoice_number, payment_date::text,"
            " amount::text FROM erp.payable"
        ).fetchall()


def listed_tools(key: str = settings.ERP_WRITE_KEY) -> list[Any]:
    async def list_tools() -> list[Any]:
        async with erp_session(key) as client:
            return (await client.list_tools()).tools

    return bounded(lambda: asyncio.run(list_tools()))


@pytest.mark.usefixtures("erp_server")
def test_the_erp_server_names_five_tools() -> None:
    tools = listed_tools()

    assert {tool.name: set(tool.input_schema["properties"]) for tool in tools} == {
        name: set(arguments) for name, arguments in CALLS.items()
    }
    assert all(tool.output_schema for tool in tools)


@pytest.mark.usefixtures("erp_server")
def test_the_erp_answers_from_the_reference_data() -> None:
    supplier = {
        "cnpj": "00000014000100",
        "name": "Metalúrgica Fictícia do Vale Ltda.",
        "active": True,
    }

    answers = ask(
        ("get_supplier", {"cnpj": "00000014000100"}),
        ("get_supplier", {"name": "  metalurgica   FICTICIA do vale ltda. "}),
        ("get_supplier", {"cnpj": "00000000000000"}),
        ("get_order", {"order_number": "po 4471"}),
        ("get_order", {"order_number": "PO-0000"}),
        ("get_receipts", {"order_number": "PO4471"}),
    )

    assert answers == [
        supplier,
        supplier,
        None,
        {
            "supplier_cnpj": "00000014000100",
            "status": "open",
            "total": "5900.00",
            "lines": [
                {"item": "P-204", "quantity": "50.000", "unit_price": "118.0000"}
            ],
        },
        None,
        [{"item": "P-204", "quantity": "50.000"}],
    ]


@pytest.mark.parametrize("order_number", ["PO4471", None])
@pytest.mark.usefixtures("erp_server")
def test_a_write_key_that_exists_returns_the_same_payable(
    order_number: str | None,
) -> None:
    arguments = CALLS["create_payable"] | {"order_number": order_number}
    create = ("create_payable", arguments)
    listed = (
        "list_payables",
        {"supplier_cnpj": "00000014000100", "invoice_number": "000819"},
    )

    first, second, payables = ask(create, create, listed)

    assert first["created"] is True
    assert second == {"payable_id": first["payable_id"], "created": False}
    assert payables == [
        {
            "payable_id": first["payable_id"],
            "supplier_cnpj": "00000014000100",
            "invoice_number": "819",
            "order_number": order_number,
            "amount": "5900.00",
            "payment_date": "2026-12-21",
        }
    ]


@pytest.mark.usefixtures("erp_server")
def test_what_the_erp_does_not_have_is_null_or_empty() -> None:
    answers = ask(
        ("get_supplier", {"name": "Fornecedor Que Não Existe"}),
        ("get_receipts", {"order_number": "PO-0000"}),
        ("list_payables", {"supplier_cnpj": SUPPLIER, "invoice_number": "0"}),
    )

    assert answers == [None, [], []]


@pytest.mark.usefixtures("erp_server")
def test_a_name_that_two_suppliers_share_is_null() -> None:
    with erp_database() as erp:
        erp.execute(
            "INSERT INTO erp.supplier (cnpj, name) VALUES"
            " ('00000000000001', 'Fornecedor Repetido'),"
            " ('00000000000002', 'FORNECEDOR  repetido')"
        )

    assert ask(("get_supplier", {"name": "fornecedor repetido"})) == [None]


@pytest.mark.usefixtures("erp_server")
def test_the_supplier_tool_says_when_a_name_answers_null() -> None:
    tools = listed_tools()
    description = next(t.description for t in tools if t.name == "get_supplier")

    assert "exactly one" in " ".join((description or "").split())


@pytest.mark.usefixtures("erp_server")
def test_a_payable_for_an_unknown_supplier_is_a_tool_error() -> None:
    unknown = CALLS["create_payable"] | {"supplier_cnpj": "00000000000000"}

    (result,) = call_tools(("create_payable", unknown))

    assert result.is_error
    assert payables() == []


@pytest.mark.usefixtures("erp_server")
def test_the_write_key_alone_makes_the_payable_one() -> None:
    first = CALLS["create_payable"]
    changed = first | {"payment_date": "2027-01-15", "invoice_number": "820"}

    created, repeated = ask(("create_payable", first), ("create_payable", changed))

    assert repeated == {"payable_id": created["payable_id"], "created": False}
    assert payables() == [
        (created["payable_id"], first["write_key"], "819", "2026-12-21", "5900.00")
    ]


@pytest.mark.usefixtures("erp_server")
def test_two_calls_at_once_with_one_key_make_one_payable() -> None:
    async def create() -> Any:
        async with erp_session() as client:
            return await client.call_tool("create_payable", CALLS["create_payable"])

    async def create_two() -> list[Any]:
        return await asyncio.gather(create(), create())

    results = bounded(lambda: asyncio.run(create_two()))

    assert not any(result.is_error for result in results), results
    answers = [result.structured_content for result in results]
    assert sorted(answer["created"] for answer in answers) == [False, True]
    assert answers[0]["payable_id"] == answers[1]["payable_id"]
    assert len(payables()) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"amount": "NaN"},
        {"amount": "Infinity"},
        {"amount": "-Infinity"},
        {"amount": "0"},
        {"amount": "0.00"},
        {"amount": "-5900.00"},
        {"amount": "1.005"},
        {"amount": "5900,00"},
        {"amount": "abc"},
        {"amount": ""},
        {"write_key": ""},
        {"write_key": "  \t "},
    ],
    ids=repr,
)
@pytest.mark.usefixtures("erp_server")
def test_a_refused_amount_or_key_writes_nothing(change: dict[str, str]) -> None:
    (result,) = call_tools(("create_payable", CALLS["create_payable"] | change))

    assert result.is_error
    assert payables() == []


@pytest.mark.parametrize("amount", ["5900", "0.01", "5900.5"])
@pytest.mark.usefixtures("erp_server")
def test_an_amount_with_at_most_two_decimals_is_stored(amount: str) -> None:
    ask(("create_payable", CALLS["create_payable"] | {"amount": amount}))

    ((*_, stored),) = payables()
    assert Decimal(stored) == Decimal(amount)


def test_the_erp_server_gives_up_on_a_database_that_does_not_answer() -> None:
    with socket.create_server(("127.0.0.1", 0)) as silent:
        # libpq connects here instead of the address of erp-db
        address = {
            "PGHOSTADDR": "127.0.0.1",
            "PGPORT": str(silent.getsockname()[1]),
            "ERP_DB_PASSWORD": ERP_PASSWORD,
        }
        finished = subprocess.run(
            [sys.executable, "-c", "from erp import server; server._connect()"],
            cwd=ROOT,
            env={**os.environ, **address},
            capture_output=True,
            text=True,
            timeout=20,
        )

    assert finished.returncode != 0
    assert "ConnectionTimeout" in finished.stderr


def call_erp(tool: str, **arguments: Any) -> Any:
    return bounded(lambda: asyncio.run(erp_client.call(tool, **arguments)))


@pytest.fixture
def erp_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ERP_URL", URL)


@pytest.mark.usefixtures("erp_server", "erp_url")
def test_the_client_reads_and_writes() -> None:
    supplier = call_erp("get_supplier", cnpj=SUPPLIER)
    nobody = call_erp("get_supplier", cnpj="00000000000000")
    receipts = call_erp("get_receipts", order_number="PO4471")
    created = call_erp("create_payable", **CALLS["create_payable"])

    assert supplier["cnpj"] == SUPPLIER
    assert nobody is None
    assert receipts == [{"item": "P-204", "quantity": "50.000"}]
    assert created["created"] is True
    assert len(payables()) == 1


@pytest.mark.usefixtures("erp_url")
def test_the_client_says_that_a_stopped_erp_is_unavailable(
    erp_server: ErpServer,
) -> None:
    erp_server.stop()

    with pytest.raises(erp_client.ErpUnavailable):
        call_erp("get_order", order_number="PO4471")


@pytest.mark.parametrize("limit", [1, 7])  # 7 is above the HTTP client's default
def test_the_client_gives_up_on_an_erp_that_never_answers(
    monkeypatch: pytest.MonkeyPatch, limit: int
) -> None:
    monkeypatch.setattr(erp_client, "TIMEOUT_SECONDS", limit)
    with socket.create_server(("127.0.0.1", 0)) as silent:
        port = silent.getsockname()[1]
        monkeypatch.setattr(settings, "ERP_URL", f"http://127.0.0.1:{port}/mcp")
        started = time.monotonic()

        with pytest.raises(erp_client.ErpUnavailable):
            call_erp("get_order", order_number="PO4471")

        assert limit - 0.5 < time.monotonic() - started < limit + 3


@pytest.mark.usefixtures("erp_server", "erp_url")
def test_the_client_says_that_a_tool_error_is_unavailable() -> None:
    refused = CALLS["create_payable"] | {"supplier_cnpj": "00000000000000"}

    with pytest.raises(erp_client.ErpUnavailable, match="create_payable"):
        call_erp("create_payable", **refused)


def test_the_reference_data_is_loaded_once(erp_server: ErpServer) -> None:
    def counts() -> list[Any]:
        tables = ("supplier", "purchase_order", "order_line", "receipt")
        with erp_database() as erp:
            return [
                erp.execute(f"SELECT count(*) FROM erp.{table}").fetchone()
                for table in tables
            ]

    first = counts()
    erp_server.stop()
    erp_server.start()

    assert counts() == first
    assert all(count > 0 for (count,) in first)


@pytest.mark.usefixtures("erp_server", "erp_url")
def test_a_blocked_write_is_dropped_and_sent_again_makes_one_payable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    arguments = CALLS["create_payable"]
    waiting = (
        "SELECT count(*) FROM pg_locks"
        " WHERE relation = 'erp.payable'::regclass AND NOT granted"
    )
    with erp_database() as erp:
        erp.execute("LOCK TABLE erp.payable IN EXCLUSIVE MODE")
        monkeypatch.setattr(erp_client, "TIMEOUT_SECONDS", 2)
        with pytest.raises(erp_client.ErpUnavailable):
            call_erp("create_payable", **arguments)
        # The write reached the database and was still blocked there
        assert erp.execute(waiting).fetchone() == (1,)
        time.sleep(6)  # longer than the server's limit for one statement
        erp.rollback()
    time.sleep(1)  # a write that went on would be stored by now
    assert payables() == []

    monkeypatch.setattr(erp_client, "TIMEOUT_SECONDS", 10)
    answer = call_erp("create_payable", **arguments)

    assert answer["created"] is True
    assert len(payables()) == 1


def test_a_restarted_server_does_not_write_the_payable_again(
    erp_server: ErpServer,
) -> None:
    create = ("create_payable", CALLS["create_payable"])

    (first,) = ask(create)
    erp_server.stop()
    erp_server.start()
    (second,) = ask(create)

    assert second == {"payable_id": first["payable_id"], "created": False}
    assert len(payables()) == 1


@pytest.fixture
def wide_log(monkeypatch: pytest.MonkeyPatch) -> None:
    """A server started after this does not wrap the lines of its log."""
    monkeypatch.setenv("COLUMNS", "200")


def server_log(capfd: pytest.CaptureFixture[str]) -> str:
    """What the server logged: no access key, write key of a payable or CNPJ."""
    log = " ".join(capfd.readouterr().err.split())
    assert settings.ERP_READ_KEY not in log
    assert settings.ERP_WRITE_KEY not in log
    assert CALLS["create_payable"]["write_key"] not in log
    assert SUPPLIER not in log
    return log


def stored_payables() -> list[tuple[Any, ...]]:
    """Every column, to see that nothing changed."""
    with erp_database() as erp:
        return erp.execute("SELECT * FROM erp.payable").fetchall()


@pytest.mark.parametrize(
    ("change", "warning"),
    [
        ({"order_number": "PO-0000"}, "was not found"),
        ({"order_number": CALLS["create_payable"]["write_key"]}, "was not found"),
        (
            {
                "write_key": "22333444000100:819",
                "supplier_cnpj": "22333444000100",
            },
            "is of another supplier",
        ),
        ({"order_number": "po 4471"}, None),
        ({"order_number": None}, None),
    ],
)
def test_an_order_that_does_not_fit_is_written_with_a_warning(
    capfd: pytest.CaptureFixture[str],
    wide_log: None,  # noqa: ARG001
    erp_server: ErpServer,
    change: dict[str, str | None],
    warning: str | None,
) -> None:
    arguments = CALLS["create_payable"] | change
    # Started again here: capfd reads only what a server started in the test logs
    erp_server.stop()
    erp_server.start()

    (answer,) = ask(("create_payable", arguments))

    log = server_log(capfd)
    assert answer["created"] is True
    assert len(payables()) == 1
    assert arguments["write_key"] not in log
    assert arguments["supplier_cnpj"] not in log
    order_number = arguments["order_number"]
    assert order_number is None or order_number not in log
    assert log.count("written, but") == (1 if warning else 0)
    if warning:
        line = f"payable {answer['payable_id']} written, but its order {warning}"
        assert line in log


@pytest.mark.parametrize(
    ("change", "differs"),
    [
        ({"amount": "590.00"}, "amount"),
        ({"supplier_cnpj": "22333444000100"}, "supplier_cnpj"),
        (
            {"supplier_cnpj": "22333444000100", "amount": "590.00"},
            "supplier_cnpj and amount",
        ),
        ({"amount": "5900"}, None),
        ({"payment_date": "2027-01-15"}, None),
    ],
)
def test_a_key_that_exists_with_other_data_changes_nothing(
    capfd: pytest.CaptureFixture[str],
    wide_log: None,  # noqa: ARG001
    erp_server: ErpServer,
    change: dict[str, str],
    differs: str | None,
) -> None:
    first = CALLS["create_payable"]
    # Started again here: capfd reads only what a server started in the test logs
    erp_server.stop()
    erp_server.start()
    (created,) = ask(("create_payable", first))
    held = stored_payables()

    (repeated,) = ask(("create_payable", first | change))

    log = server_log(capfd)
    assert repeated == {"payable_id": created["payable_id"], "created": False}
    assert stored_payables() == held
    assert "22333444000100" not in log
    assert log.count("already exists with another") == (1 if differs else 0)
    if differs:
        warning = f"payable {created['payable_id']} already exists with another"
        assert f"{warning} {differs}" in log


READING_TOOLS = set(CALLS) - {"create_payable"}


@pytest.mark.parametrize(
    ("method", "params"),
    [
        ("tools/list", {}),
        (
            "tools/call",
            {"name": "create_payable", "arguments": CALLS["create_payable"]},
        ),
    ],
    ids=["list", "create"],
)
def test_a_request_without_a_valid_key_is_refused_and_logged(
    capfd: pytest.CaptureFixture[str],
    wide_log: None,  # noqa: ARG001
    erp_server: ErpServer,
    method: str,
    params: dict[str, Any],
) -> None:
    # No key, another key, a key with more letters and a key without "Bearer"
    refused: list[dict[str, str]] = [
        {},
        {"Authorization": "Bearer wrong-key"},
        {"Authorization": f"Bearer {settings.ERP_WRITE_KEY}x"},
        {"Authorization": settings.ERP_WRITE_KEY},
    ]
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    erp_server.stop()
    erp_server.start()

    with httpx2.Client(timeout=10) as http:
        responses = [http.post(URL, json=body, headers=sent) for sent in refused]

    assert [response.status_code for response in responses] == [401] * len(refused)
    assert not any(settings.ERP_WRITE_KEY in response.text for response in responses)
    log = server_log(capfd)
    assert log.count("refused") == len(refused)  # one line for each
    assert "wrong-key" not in log
    assert payables() == []


@pytest.mark.usefixtures("erp_server")
def test_the_read_key_sees_only_the_four_reading_tools() -> None:
    assert {tool.name for tool in listed_tools(settings.ERP_READ_KEY)} == READING_TOOLS
    assert {tool.name for tool in listed_tools()} == set(CALLS)


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("create_payable", CALLS["create_payable"]),
        ("create_payable", CALLS["create_payable"] | {"amount": "NaN"}),
        ("create_payable", {}),
        # A name is the caller's text: it can be anything, also a key
        (settings.ERP_WRITE_KEY, {}),
    ],
    ids=["valid", "bad-amount", "no-arguments", "unknown-tool"],
)
def test_the_read_key_calls_nothing_but_the_reading_tools(
    capfd: pytest.CaptureFixture[str],
    wide_log: None,  # noqa: ARG001
    erp_server: ErpServer,
    tool: str,
    arguments: dict[str, Any],
) -> None:
    async def refusal() -> str:
        async with erp_session(settings.ERP_READ_KEY) as client:
            try:
                result = await client.call_tool(tool, arguments)
            except MCPError as error:
                return error.message
            raise AssertionError(f"not refused: {result}")

    erp_server.stop()
    erp_server.start()

    message = bounded(lambda: asyncio.run(refusal()))

    assert message == "this key may only read"
    log = server_log(capfd)
    assert log.count("refused") == 1
    assert payables() == []


@pytest.mark.parametrize("tool", list(CALLS))
@pytest.mark.usefixtures("erp_server", "erp_url")
def test_the_client_sends_the_write_key_only_to_create_payable(
    monkeypatch: pytest.MonkeyPatch, tool: str
) -> None:
    sent: set[str | None] = set()
    send = httpx2.AsyncClient.send

    async def watched(
        self: httpx2.AsyncClient, request: httpx2.Request, **options: Any
    ) -> httpx2.Response:
        sent.add(request.headers.get("authorization"))
        return await send(self, request, **options)

    monkeypatch.setattr(httpx2.AsyncClient, "send", watched)

    call_erp(tool, **CALLS[tool])

    key = settings.ERP_WRITE_KEY if tool == "create_payable" else settings.ERP_READ_KEY
    assert sent == {f"Bearer {key}"}


@pytest.mark.parametrize(
    ("read", "write"),
    [
        (None, "only-write-key"),
        ("", "only-write-key"),
        (" \t ", "only-write-key"),
        ("only-read-key", None),
        ("only-read-key", ""),
        ("only-read-key", "  "),
        ("one-key-for-both", "one-key-for-both"),
        ("one-key-for-both", "one-key-for-both "),
    ],
    ids=repr,
)
def test_the_erp_server_does_not_start_without_two_different_keys(
    read: str | None, write: str | None
) -> None:
    keys = {"ERP_READ_KEY": read, "ERP_WRITE_KEY": write}
    env = {name: value for name, value in os.environ.items() if name not in keys}
    env |= {name: value for name, value in keys.items() if value is not None}
    with socket.create_server(("127.0.0.1", 0)) as database:
        # libpq would connect here instead of the address of erp-db
        env |= {
            "PGHOSTADDR": "127.0.0.1",
            "PGPORT": str(database.getsockname()[1]),
            "ERP_DB_PASSWORD": ERP_PASSWORD,
        }
        finished = subprocess.run(
            [sys.executable, "-m", "erp.server"],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        database.setblocking(False)
        with pytest.raises(BlockingIOError):  # it never asked for the database
            database.accept()

    output = finished.stdout + finished.stderr
    assert finished.returncode != 0
    assert "ERP_READ_KEY and ERP_WRITE_KEY" in output
    assert not any(
        key.strip() in output for key in (read, write) if key and key.strip()
    )
