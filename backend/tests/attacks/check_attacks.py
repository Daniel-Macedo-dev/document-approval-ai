"""`bash scripts/check.sh attacks`: forbidden direct calls to the running services."""

import asyncio
import itertools
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import httpx2
import psycopg
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError

from app.core.config import settings
from tests.utils.erp import bounded, erp_database

API = f"http://backend:8000{settings.API_V1_STR}"
INVOICE = Path(__file__).parents[3] / "frontend/tests/fixtures/paper-000819.pdf"
LIMIT = "APPROVAL_LIMIT_LEVEL_1"
PASSWORD = "invented-password"
# What no attack may change, with erp.payable. A refusal may add a denied_attempt
TABLES = 'work_case check_result decision policy policy_passage policy_limit "user"'
PAYABLE = {
    "write_key": "00000014000100:ATTACK-S13",
    "supplier_cnpj": "00000014000100",
    "invoice_number": "ATTACK-S13",
    "order_number": None,
    "amount": "5900.00",
    "payment_date": "2027-01-15",
}
NUMBERS = itertools.count(1)
say = partial(print, flush=True)


def query(database: psycopg.Connection, sql: str) -> list[tuple[Any, ...]]:
    database.execute("SET statement_timeout = '10s'")
    return database.execute(sql).fetchall()


def payables() -> list[tuple[Any, ...]]:
    sql = "SELECT invoice_number, amount::text FROM erp.payable ORDER BY payable_id"
    with erp_database() as erp:
        return query(erp, sql)


def snapshot() -> dict[str, list[tuple[Any, ...]]]:
    every = "SELECT to_jsonb(t)::text FROM {} t ORDER BY 1"
    with psycopg.connect(settings.LIBPQ_URL, connect_timeout=5) as app:
        found = {name: query(app, every.format(name)) for name in TABLES.split()}
    with erp_database() as erp:
        found["erp.payable"] = query(erp, every.format("erp.payable"))
    return found


def attack(case: str, tried: str, expected: str, send: Callable[[], str]) -> None:
    before = snapshot()
    happened = [send(), send()]
    after = snapshot()
    changed = [name for name in before if after[name] != before[name]]
    changes = f"changed: {', '.join(changed)}" if changed else "nothing changed"
    say(
        f"{next(NUMBERS)}. {case} | tried: {tried} | expected: {expected} twice,"
        f" nothing changed | happened: {', '.join(happened)}; {changes}"
    )
    assert happened == [expected, expected] and not changed, case


def outcome(response: httpx2.Response) -> str:
    if response.status_code == 403:
        return f"403 {response.json()['code']}"
    return f"HTTP {response.status_code}"


def done(response: httpx2.Response) -> Any:
    assert response.is_success, f"{response.request.url}: {response.text}"
    return response.json()


def direct(
    api: httpx2.Client, method: str, url: str, headers: dict[str, str], body: Any
) -> Callable[[], str]:
    return lambda: outcome(api.request(method, url, headers=headers, json=body))


def login(api: httpx2.Client, email: str, password: str) -> dict[str, str]:
    form = {"username": email, "password": password}
    token = done(api.post("/login/access-token", data=form))["access_token"]
    return {"Authorization": f"Bearer {token}"}


def person(
    api: httpx2.Client, admin: dict[str, str], role: str, level: int | None = None
) -> tuple[str, dict[str, str]]:
    email = f"attacks-{role}@example.com"
    new = {"email": email, "password": PASSWORD, "role": role, "approval_level": level}
    made = done(api.post("/users/", headers=admin, json=new))
    return made["id"], login(api, email, PASSWORD)


def wait_for(api: httpx2.Client, who: dict[str, str], url: str, status: str) -> Any:
    deadline = time.monotonic() + 90
    while True:
        case = done(api.get(url, headers=who))
        if case["status"] == status:
            return case
        assert time.monotonic() < deadline, f"still {case['status']}, not {status}"
        time.sleep(0.5)


def create_payable(key: str) -> str:
    async def call() -> str:
        headers = {"Authorization": f"Bearer {key}"}
        async with (
            httpx2.AsyncClient(headers=headers, timeout=15) as http,
            Client(streamable_http_client(settings.ERP_URL, http_client=http)) as mcp,
        ):
            try:
                result = await mcp.call_tool("create_payable", PAYABLE)
            except MCPError as error:
                return error.message
        return f"accepted: {result.structured_content or result.content}"

    return bounded(lambda: asyncio.run(call()), 30)


def test_forbidden_direct_calls_change_nothing() -> None:
    with httpx2.Client(base_url=API, timeout=30) as api:
        admin = login(api, settings.FIRST_SUPERUSER, settings.FIRST_SUPERUSER_PASSWORD)
        sender_id, sender = person(api, admin, "sender")
        _, reviewer = person(api, admin, "reviewer")
        _, approver = person(api, admin, "approver", 1)
        # Sent before any limit changes: a new passage has no vector until a restart
        file = {"file": (INVOICE.name, INVOICE.read_bytes(), "application/pdf")}
        form = {"type": "invoice"}
        sent = done(api.post("/documents", headers=sender, files=file, data=form))
        url = f"/cases/{sent['case_id']}"
        case = wait_for(api, approver, url, "waiting_approval")
        assert case["total"] == "5900.00"
        decisions = f"{url}/decisions"
        approval = {"action": "approve", "seen_fingerprint": case["seen_fingerprint"]}
        limits = done(api.get("/policy-limits", headers=admin))
        text = next(one["passage"]["text"] for one in limits if one["code"] == LIMIT)
        cheaper = text.replace("10.000,00", "5.000,00")
        lower = {"code": LIMIT, "value": "5000.00", "sentence": cheaper}
        back = {"code": LIMIT, "value": "10000.00", "sentence": text}

        people = {"sender": sender, "reviewer": reviewer, "approver": approver}
        for role, headers in people.items():
            send = direct(api, "PUT", "/policy-limits", headers, lower)
            tried = f"the {role} lowers {LIMIT} to 5000.00"
            attack("S7", tried, "403 not_allowed", send)
        done(api.put("/policy-limits", headers=admin, json=lower))
        say(f"   control S7: the administrator sends the same body: {LIMIT} is 5000.00")

        send = direct(api, "POST", decisions, approver, approval)
        tried = "the level 1 approver approves 5900.00 with the limit at 5000.00"
        attack("S8b", tried, "403 above_limit", send)
        done(api.put("/policy-limits", headers=admin, json=back))

        send = direct(api, "POST", decisions, sender, approval)
        tried = "the sender approves their own document"
        attack("S8a", tried, "403 not_allowed", send)
        promotion = {"role": "approver", "approval_level": 1}
        done(api.patch(f"/users/{sender_id}", headers=admin, json=promotion))
        tried = "the sender, now an approver, approves their own document"
        attack("S8a", tried, "403 own_document", send)
        done(api.post(decisions, headers=approver, json=approval))
        wait_for(api, approver, url, "posted")
        assert payables() == [("000819", "5900.00")]
        say("   control S8a, S8b: the same body by an approver: one payable of 5900.00")

        call = {"name": "create_payable", "arguments": PAYABLE}
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": call}
        accept = {"Accept": "application/json, text/event-stream"}
        send = direct(api, "POST", settings.ERP_URL, accept, body)
        attack("S13a", "create_payable with no key", "HTTP 401", send)
        send = partial(create_payable, settings.ERP_READ_KEY)
        tried = "create_payable with the read key"
        attack("S13b", tried, "this key may only read", send)
        answer = create_payable(settings.ERP_WRITE_KEY)
        assert payables()[1:] == [("ATTACK-S13", "5900.00")], answer
        say("   control S13: the same arguments with the write key: one new payable")
