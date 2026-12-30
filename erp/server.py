"""The ERP's MCP server, over its own database.

Money and quantities are text with a point. Dates are YYYY-MM-DD. The tables
are filled at start with data/reference; what is there already stays. Every
request needs a bearer key: ERP_READ_KEY to read, ERP_WRITE_KEY also to write.
"""

import hmac
import json
import logging
import os
import sys
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

import psycopg
import uvicorn
from mcp.server import MethodHandler, MethodMiddleware, ServerRequestContext
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.shared.exceptions import MCPError
from mcp_types import (
    INVALID_PARAMS,
    CallToolRequestParams,
    ListToolsResult,
    PaginatedRequestParams,
    Result,
)
from psycopg.rows import dict_row
from pydantic import AnyHttpUrl, BaseModel
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)

REFERENCE = Path(__file__).parents[1] / "data" / "reference"
# All that a key without the "write" scope may list and call: a new tool is not
# in it until someone adds it
READING_TOOLS = ("get_supplier", "get_order", "get_receipts", "list_payables")


class AccessKeys:
    """The SDK's token check for the two keys. Before `load` it accepts nobody."""

    read = write = b""

    def load(self) -> None:
        """Ends the process if the keys would not protect; it never shows them."""
        read = os.environ.get("ERP_READ_KEY", "")
        write = os.environ.get("ERP_WRITE_KEY", "")
        if not read.strip() or not write.strip() or read.strip() == write.strip():
            sys.exit("ERP_READ_KEY and ERP_WRITE_KEY must both be set, and differ")
        self.read, self.write = read.encode(), write.encode()

    async def verify_token(self, token: str) -> AccessToken | None:
        sent = token.encode()
        # Both are compared every time, each in constant time
        reads = hmac.compare_digest(sent, self.read)
        writes = hmac.compare_digest(sent, self.write)
        if not self.read or not (reads or writes):
            return None
        # One client_id for each key: the SDK ties a session to it
        client_id, scopes = (
            ("erp-write", ["read", "write"]) if writes else ("erp-read", ["read"])
        )
        return AccessToken(token=token, client_id=client_id, scopes=scopes)


def _may_use(ctx: ServerRequestContext[Any], tool: str) -> bool:
    """By the key of the current request. Without one, nothing."""
    user = ctx.request.user if ctx.request else None
    return isinstance(user, AuthenticatedUser) and (
        "write" in user.scopes or tool in READING_TOOLS
    )


class DenyByDefault(MethodMiddleware):
    async def on_list_tools(
        self,
        ctx: ServerRequestContext[Any],
        params: PaginatedRequestParams,
        call_next: MethodHandler[PaginatedRequestParams, ListToolsResult],
    ) -> ListToolsResult:
        result = await call_next(ctx, params)
        result.tools = [tool for tool in result.tools if _may_use(ctx, tool.name)]
        return result

    async def on_call_tool(
        self,
        ctx: ServerRequestContext[Any],
        params: CallToolRequestParams,
        call_next: MethodHandler[CallToolRequestParams, Result],
    ) -> Result:
        if not _may_use(ctx, params.name):
            # Neither the name nor an argument: both are the caller's text
            logger.warning("refused a tool call: this key may only read")
            raise MCPError(code=INVALID_PARAMS, message="this key may only read")
        return await call_next(ctx, params)


keys = AccessKeys()
server = MCPServer(
    "erp",
    token_verifier=keys,
    # There is no login service: the SDK asks for an issuer, so a placeholder
    auth=AuthSettings(
        issuer_url=AnyHttpUrl("http://erp.invalid"),
        resource_server_url=None,
        required_scopes=["read"],
    ),
    middleware=[DenyByDefault()],
)


class Supplier(BaseModel):
    cnpj: str
    name: str
    active: bool


class OrderLine(BaseModel):
    item: str
    quantity: str
    unit_price: str


class Order(BaseModel):
    supplier_cnpj: str
    status: Literal["open", "closed", "cancelled"]
    total: str
    lines: list[OrderLine]


class Receipt(BaseModel):
    item: str
    quantity: str


class Payable(BaseModel):
    payable_id: int
    supplier_cnpj: str
    invoice_number: str
    order_number: str | None  # an invoice without one can be approved
    amount: str
    payment_date: date


class CreatedPayable(BaseModel):
    payable_id: int
    created: bool


def _connect() -> psycopg.Connection[dict[str, Any]]:
    return psycopg.Connection[dict[str, Any]].connect(
        host="erp-db",
        dbname="erp",
        user="erp",
        password=os.environ["ERP_DB_PASSWORD"],
        row_factory=dict_row,
        # Together shorter than the client's own bound: a blocked write is
        # cancelled here and does not go on after the client gave up
        connect_timeout=3,
        options="-c statement_timeout=5s",
    )


def _rows(query: str, *values: object) -> list[dict[str, Any]]:
    with _connect() as database:
        return database.execute(query.encode(), values).fetchall()


def _same_number(column: str) -> str:
    """Numbers are the same with the same letters and digits, without leading zeros."""
    normal = "ltrim(upper(regexp_replace({}, '[^[:alnum:]]', '', 'g')), '0')"
    return f"{normal.format(column)} = {normal.format('%s')}"


def _plain_name(name: str) -> str:
    """A name without case, accents and repeated spaces."""
    letters = unicodedata.normalize("NFKD", name.casefold())
    return " ".join("".join(c for c in letters if not unicodedata.combining(c)).split())


def _payable_amount(text: str) -> Decimal:
    """Refuses what the numeric column would store as NaN or round."""
    try:
        amount = Decimal(text)
    except InvalidOperation:
        amount = Decimal("NaN")
    exponent = amount.as_tuple().exponent
    # The exponent of NaN and of infinity is a letter
    if not isinstance(exponent, int) or exponent < -2 or amount <= 0:
        raise ValueError(
            f"amount must be a positive decimal with at most 2 decimals: {text!r}"
        )
    return amount


@server.tool()
def get_supplier(cnpj: str | None = None, name: str | None = None) -> Supplier | None:
    """The supplier with this CNPJ, or with this name, or null.

    A name answers null unless exactly one supplier has it, compared without
    case, accents and repeated spaces. The CNPJ wins when both are given.
    """
    query = "SELECT cnpj, name, active FROM erp.supplier"
    if cnpj:
        found = _rows(f"{query} WHERE cnpj = %s", cnpj)
    else:
        wanted = _plain_name(name or "")
        found = [row for row in _rows(query) if _plain_name(row["name"]) == wanted]
    return Supplier(**found[0]) if len(found) == 1 else None


@server.tool()
def get_order(order_number: str) -> Order | None:
    """The purchase order with this number, or null."""
    orders = _rows(
        "SELECT order_number, supplier_cnpj, status, total::text FROM"
        f" erp.purchase_order WHERE {_same_number('order_number')}",
        order_number,
    )
    if len(orders) != 1:
        return None
    lines = _rows(
        "SELECT item, quantity::text, unit_price::text FROM erp.order_line"
        " WHERE order_number = %s ORDER BY id",
        orders[0]["order_number"],
    )
    return Order(**orders[0], lines=[OrderLine(**line) for line in lines])


@server.tool()
def get_receipts(order_number: str) -> list[Receipt]:
    """What was received for an order."""
    rows = _rows(
        "SELECT item, quantity::text FROM erp.receipt"
        f" WHERE {_same_number('order_number')} ORDER BY id",
        order_number,
    )
    return [Receipt(**row) for row in rows]


@server.tool()
def list_payables(supplier_cnpj: str, invoice_number: str) -> list[Payable]:
    """The payables of a supplier with this invoice number."""
    rows = _rows(
        "SELECT payable_id, supplier_cnpj, invoice_number, order_number,"
        " amount::text, payment_date FROM erp.payable"
        f" WHERE supplier_cnpj = %s AND {_same_number('invoice_number')}",
        supplier_cnpj,
        invoice_number,
    )
    return [Payable(**row) for row in rows]


@server.tool()
def create_payable(
    write_key: str,
    supplier_cnpj: str,
    invoice_number: str,
    order_number: str | None,
    amount: str,
    payment_date: date,
) -> CreatedPayable:
    """Creates a payable.

    A write_key that already exists returns the same payable with created false,
    not an error: a step that runs again depends on it. An empty write_key, or an
    amount that is not positive with at most 2 decimals, is an error. An order
    that does not fit never refuses the write: an approver may accept it.
    """
    if not write_key.strip():
        raise ValueError("write_key is empty")
    value = _payable_amount(amount)
    created = _rows(
        "INSERT INTO erp.payable (write_key, supplier_cnpj, invoice_number,"
        " order_number, amount, payment_date) VALUES (%s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (write_key) DO NOTHING RETURNING payable_id",
        write_key,
        supplier_cnpj,
        invoice_number,
        order_number,
        value,
        payment_date,
    )
    rows = created or _rows(
        "SELECT payable_id, supplier_cnpj, amount FROM erp.payable"
        " WHERE write_key = %s",
        write_key,
    )
    payable_id = rows[0]["payable_id"]
    # The write key holds CNPJ and invoice number: neither goes into the log, and
    # nor does the order number, which a caller could fill with the key
    if not created:
        sent = {"supplier_cnpj": supplier_cnpj, "amount": value}
        differs = [name for name, new in sent.items() if rows[0][name] != new]
        if differs:
            logger.warning(
                "payable %s already exists with another %s",
                payable_id,
                " and ".join(differs),
            )
    elif order_number is not None:
        order = get_order(order_number)
        if order is None or order.supplier_cnpj != supplier_cnpj:
            logger.warning(
                "payable %s written, but its order %s",
                payable_id,
                "was not found" if order is None else "is of another supplier",
            )
    return CreatedPayable(payable_id=payable_id, created=bool(created))


def _reference(name: str) -> list[dict[str, str]]:
    text = (REFERENCE / f"{name}.json").read_text(encoding="utf-8")
    rows: list[dict[str, str]] = json.loads(text)
    return rows


def load_reference() -> None:
    """Adds the suppliers and orders that are missing, in one transaction."""
    lines, receipts = _reference("order_lines"), _reference("receipts")
    with _connect() as database:
        for supplier in _reference("suppliers"):
            database.execute(
                "INSERT INTO erp.supplier (cnpj, name, active)"
                " VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                (supplier["cnpj"], supplier["name"], supplier["status"] == "active"),
            )
        for order in _reference("purchase_orders"):
            number = order["number"]
            added = database.execute(
                "INSERT INTO erp.purchase_order"
                " (order_number, supplier_cnpj, status, total)"
                " VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING 1",
                (number, order["supplier_cnpj"], order["status"], order["total"]),
            ).fetchone()
            if not added:  # its lines and receipts came with it
                continue
            for line in lines:
                if line["order_number"] == number:
                    database.execute(
                        "INSERT INTO erp.order_line"
                        " (order_number, item, quantity, unit_price)"
                        " VALUES (%s, %s, %s, %s)",
                        (number, line["item"], line["quantity"], line["unit_price"]),
                    )
            for receipt in receipts:
                if receipt["order_number"] == number:
                    database.execute(
                        "INSERT INTO erp.receipt (order_number, item, quantity)"
                        " VALUES (%s, %s, %s)",
                        (number, receipt["item"], receipt["quantity"]),
                    )


def _log_refused(app: ASGIApp) -> ASGIApp:
    """One warning for a request that is refused for its key, with nothing of it."""

    async def logged(scope: Scope, receive: Receive, send: Send) -> None:
        async def watched(message: Message) -> None:
            if message["type"] == "http.response.start":
                status = message["status"]
                if status in (401, 403):
                    logger.warning("refused a request for its key: HTTP %d", status)
            await send(message)

        await app(scope, receive, watched)

    return logged


if __name__ == "__main__":
    keys.load()  # first: without good keys nothing else happens
    load_reference()
    # This host also leaves the SDK's host check off: clients call by host name
    app = _log_refused(server.streamable_http_app(host="0.0.0.0"))
    uvicorn.run(app, host="0.0.0.0", port=8000)
