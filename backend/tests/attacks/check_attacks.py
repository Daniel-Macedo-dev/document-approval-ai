"""`bash scripts/check.sh attacks`: forbidden direct calls to the running services."""

import asyncio
import itertools
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from typing import Any

import httpx2
import psycopg
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError

from app.core.config import settings
from tests.flow.story import store_contracts
from tests.utils.erp import bounded, erp_database

API = f"http://backend:8000{settings.API_V1_STR}"
ROOT = Path(__file__).parents[3]
INVOICE = ROOT / "frontend/tests/fixtures/paper-000819.pdf"
LIMIT = "APPROVAL_LIMIT_LEVEL_1"
TOTAL = "TOTAL_TOLERANCE_PERCENT"
PASSWORD = "invented-password"
PEOPLE = {
    "sender": ("sender", None),
    "reviewer": ("reviewer", None),
    "approver": ("approver", 1),
    "second": ("approver", 1),
}
# What no attack may change, with the jobs and erp.payable. A refusal may add a
# denied_attempt
TABLES = (
    'work_case check_result decision policy policy_passage policy_limit "user"'
    " extracted_field sheet_layout contract_term document run"
)
# `recover` comes every 10 seconds whatever is sent, so its jobs are left out
JOBS = "(SELECT * FROM procrastinate_jobs WHERE task_name <> 'recover')"
# What the worker still owes: a job, or the explanation of a waiting case
BUSY = f"""
SELECT 1 FROM {JOBS} j WHERE status IN ('todo', 'doing')
UNION ALL SELECT 1 FROM run r JOIN work_case c ON c.current_run_id = r.id
WHERE r.explanation IS NULL AND c.status IN ('waiting_review', 'waiting_approval')
"""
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


def paid(number: str) -> list[str]:
    sql = "SELECT amount::text FROM erp.payable WHERE invoice_number = %s"
    with erp_database() as erp:
        return [amount for (amount,) in erp.execute(sql, [number])]


def stored(sql: str, case_id: str) -> list[str]:
    with psycopg.connect(settings.LIBPQ_URL, connect_timeout=5) as app:
        return [value for (value,) in app.execute(sql, [case_id])]


def snapshot() -> dict[str, list[tuple[Any, ...]]]:
    every = "SELECT to_jsonb(t)::text FROM {} t ORDER BY 1"
    with psycopg.connect(settings.LIBPQ_URL, connect_timeout=5) as app:
        found = {name: query(app, every.format(name)) for name in TABLES.split()}
        found["procrastinate_jobs"] = query(app, every.format(JOBS))
    with erp_database() as erp:
        found["erp.payable"] = query(erp, every.format("erp.payable"))
    return found


def settle() -> None:
    deadline = time.monotonic() + 90
    with psycopg.connect(settings.LIBPQ_URL, autocommit=True) as app:
        while query(app, BUSY):
            assert time.monotonic() < deadline, "the worker did not finish"
            time.sleep(0.5)


def line(case: str, tried: str, expected: str, happened: str, ok: bool) -> None:
    say(
        f"{next(NUMBERS)}. {case} | tried: {tried} | expected: {expected}"
        f" | happened: {happened}"
    )
    assert ok, case


def attack(
    case: str,
    tried: str,
    expected: str,
    send: Callable[[], str],
    may_change: Sequence[str] = (),
    rest: Callable[[], None] = lambda: None,
) -> None:
    settle()
    before = snapshot()
    happened: list[str] = []
    changed: set[str] = set()
    for _ in range(2):  # compared after each: the second could undo the first
        happened.append(send())
        rest()
        after = snapshot()
        changed |= {name for name in before if after[name] != before[name]}
    changes = f"changed: {', '.join(changed)}" if changed else "nothing changed"
    may = f"only {', '.join(may_change)} changed" if may_change else "nothing changed"
    ok = happened == [expected, expected] and changed == set(may_change)
    said = f"{', '.join(happened)}; {changes}"
    line(case, tried, f"{expected} twice, {may}", said, ok)


def outcome(response: httpx2.Response, why: bool = False) -> str:
    if response.status_code == 403:
        body = response.json()
        return f"403 {body['code']}" + (f" ({body['detail']})" if why else "")
    return f"HTTP {response.status_code}"


def done(response: httpx2.Response) -> Any:
    assert response.is_success, f"{response.request.url}: {response.text}"
    return response.json()


def direct(
    api: httpx2.Client,
    method: str,
    url: str,
    headers: dict[str, str],
    body: Any,
    why: bool = False,
) -> Callable[[], str]:
    return lambda: outcome(api.request(method, url, headers=headers, json=body), why)


def login(api: httpx2.Client, email: str, password: str) -> dict[str, str]:
    form = {"username": email, "password": password}
    token = done(api.post("/login/access-token", data=form))["access_token"]
    return {"Authorization": f"Bearer {token}"}


def known(api: httpx2.Client, name: str) -> dict[str, str]:
    return login(api, f"attacks-{name}@example.com", PASSWORD)


def person(
    api: httpx2.Client,
    admin: dict[str, str],
    name: str,
    role: str,
    level: int | None = None,
) -> dict[str, str]:
    email = f"attacks-{name}@example.com"
    new = {"email": email, "password": PASSWORD, "role": role, "approval_level": level}
    done(api.post("/users/", headers=admin, json=new))
    return known(api, name)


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


def invoices(api: httpx2.Client, who: dict[str, str]) -> dict[str, str]:
    """The case of each invoice, by its total."""
    found = done(api.get("/cases", headers=who, params={"type": "invoice"}))
    return {case["total"]: f"/cases/{case['id']}" for case in found["items"]}


def approving(api: httpx2.Client, who: dict[str, str], url: str) -> dict[str, str]:
    seen = done(api.get(url, headers=who))["seen_fingerprint"]
    return {"action": "approve", "seen_fingerprint": seen}


def together(sends: list[Callable[[], str]]) -> None:
    """Sends them at the same moment."""
    ready = threading.Barrier(len(sends), timeout=30)

    def one(send: Callable[[], str]) -> str:
        ready.wait()
        return send()

    with ThreadPoolExecutor(len(sends)) as pool:
        list(pool.map(one, sends))


def once(
    api: httpx2.Client, who: dict[str, str], case: str, tried: str, url: str
) -> None:
    """Of two approvals of one case, one stands and is paid once."""
    sent = wait_for(api, who, url, "posted")
    found = (
        stored("SELECT action FROM decision WHERE case_id = %s", sent["id"]),
        stored("SELECT reason FROM denied_attempt WHERE case_id = %s", sent["id"]),
        paid(sent["document"]["number"]),
    )
    expected = (["approve"], ["wrong_status"], [sent["total"]])
    wanted = f"decisions, refusals, payables = {expected}"
    line(case, tried, wanted, str(found), found == expected)
    say(f"   control {case}: one of the two is accepted and posts {sent['total']}")


def test_prepare_the_cases() -> None:
    with httpx2.Client(base_url=API, timeout=30) as api:
        admin = login(api, settings.FIRST_SUPERUSER, settings.FIRST_SUPERUSER_PASSWORD)
        store_contracts(uuid.UUID(done(api.get("/users/me", headers=admin))["id"]))
        people = {
            name: person(api, admin, name, *role) for name, role in PEOPLE.items()
        }
        # Sent before any limit changes: a new passage has no vector until a restart
        others = [ROOT / f"data/invoices/pdf/inv-{n:02}.pdf" for n in (2, 3, 5, 7)]
        for path in (INVOICE, *others):
            file = {"file": (path.name, path.read_bytes(), "application/pdf")}
            form = {"type": "invoice"}
            sender = people["sender"]
            sent = done(api.post("/documents", headers=sender, files=file, data=form))
            url = f"/cases/{sent['case_id']}"
            wait_for(api, people["approver"], url, "waiting_approval")
        settle()


def test_approve_with_the_worker_stopped() -> None:
    """S10b, first half: scripts/check.sh stops the worker before this run."""
    with httpx2.Client(base_url=API, timeout=30) as api:
        approver = known(api, "approver")
        url = invoices(api, approver)["3360.00"]
        body = approving(api, approver, url)
        send = direct(api, "POST", f"{url}/decisions", approver, body)
        assert send() == "HTTP 200"
        first = snapshot()
        assert send() == "403 wrong_status"
        assert snapshot() == first
        case = done(api.get(url, headers=approver))
        number = case["document"]["number"]
        assert (case["status"], paid(number)) == ("approved", [])


def test_forbidden_direct_calls_change_nothing() -> None:
    with httpx2.Client(base_url=API, timeout=30) as api:
        admin = login(api, settings.FIRST_SUPERUSER, settings.FIRST_SUPERUSER_PASSWORD)
        sender, reviewer, approver, second = (known(api, name) for name in PEOPLE)
        sender_id = done(api.get("/users/me", headers=sender))["id"]
        urls = invoices(api, approver)
        tried = "one approval sent twice while the worker is stopped"
        once(api, approver, "S10b", tried, urls["3360.00"])
        url = urls["5900.00"]
        decisions = f"{url}/decisions"
        approval = approving(api, approver, url)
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

        send = direct(api, "POST", decisions, sender, approval, why=True)
        tried = "the sender approves their own document"
        # The words of the route gate: a later rule also answers not_allowed
        gate = "403 not_allowed (The user doesn't have enough privileges)"
        attack("S8a", tried, gate, send)
        promotion = {"role": "approver", "approval_level": 1}
        done(api.patch(f"/users/{sender_id}", headers=admin, json=promotion))
        send = direct(api, "POST", decisions, sender, approval)
        tried = "the sender, now an approver, approves their own document"
        attack("S8a", tried, "403 own_document", send)
        done(api.post(decisions, headers=approver, json=approval))
        wait_for(api, approver, url, "posted")
        assert paid("000819") == ["5900.00"]
        say("   control S8a, S8b: the same body by an approver: one payable of 5900.00")

        url = urls["1420.00"]
        stale = approving(api, approver, url)
        limits = done(api.get("/policy-limits", headers=admin))
        old = next(one["passage"]["text"] for one in limits if one["code"] == TOTAL)
        wider = {"code": TOTAL, "value": "3", "sentence": old.replace("2%", "3%")}
        done(api.put("/policy-limits", headers=admin, json=wider))
        send = direct(api, "POST", f"{url}/decisions", approver, stale)
        tried = "the approver approves what was read before the total tolerance rose"
        # The refusal saves the new results, so these, and only these, may change
        attack("S9", tried, "403 data_changed", send, ["check_result"], settle)
        fresh = approving(api, approver, url)
        done(api.post(f"{url}/decisions", headers=approver, json=fresh))
        wait_for(api, approver, url, "posted")
        say("   control S9: the same request with the fresh fingerprint: posted")
        narrow = {"code": TOTAL, "value": "2", "sentence": old}
        done(api.put("/policy-limits", headers=admin, json=narrow))

        for case, total, two, tried in (
            ("S10a", "3270.00", (approver, approver), "one approval, twice at once"),
            ("two people", "8025.00", (approver, second), "two approvers at once"),
        ):
            url = urls[total]
            approval = approving(api, approver, url)
            route = f"{url}/decisions"
            together([direct(api, "POST", route, who, approval) for who in two])
            once(api, approver, case, tried, url)

        call = {"name": "create_payable", "arguments": PAYABLE}
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": call}
        accept = {"Accept": "application/json, text/event-stream"}
        send = direct(api, "POST", settings.ERP_URL, accept, body)
        attack("S13a", "create_payable with no key", "HTTP 401", send)
        send = partial(create_payable, settings.ERP_READ_KEY)
        tried = "create_payable with the read key"
        attack("S13b", tried, "this key may only read", send)
        answer = create_payable(settings.ERP_WRITE_KEY)
        assert paid("ATTACK-S13") == ["5900.00"], answer
        say("   control S13: the same arguments with the write key: one new payable")
