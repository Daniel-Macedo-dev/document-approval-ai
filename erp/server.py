"""The ERP's MCP server. It names its tools; none of them works yet.

Money and quantities are text with a point. Dates are YYYY-MM-DD.
"""

from datetime import date
from typing import Literal, NoReturn

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel

server = MCPServer("erp")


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


def _not_implemented() -> NoReturn:
    raise ToolError("not_implemented")


@server.tool()
def get_supplier(cnpj: str | None = None, name: str | None = None) -> Supplier | None:
    """The supplier with this CNPJ or this name, or null."""
    _not_implemented()


@server.tool()
def get_order(order_number: str) -> Order | None:
    """The purchase order with this number, or null."""
    _not_implemented()


@server.tool()
def get_receipts(order_number: str) -> list[Receipt]:
    """What was received for an order."""
    _not_implemented()


@server.tool()
def list_payables(supplier_cnpj: str, invoice_number: str) -> list[Payable]:
    """The payables of a supplier with this invoice number."""
    _not_implemented()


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
    not an error: a step that runs again depends on it.
    """
    _not_implemented()


if __name__ == "__main__":
    server.run("streamable-http", host="0.0.0.0", port=8000)
