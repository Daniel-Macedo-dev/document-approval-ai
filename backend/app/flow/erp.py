"""The calls that code makes to the ERP, through its MCP server."""

import asyncio
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.core.config import settings

TIMEOUT_SECONDS = 10
WRITE_TOOLS = ("create_payable",)


class ErpUnavailable(Exception):
    """The ERP did not answer, or answered with an error."""


async def call(tool: str, /, **arguments: Any) -> Any:
    key = settings.ERP_WRITE_KEY if tool in WRITE_TOOLS else settings.ERP_READ_KEY
    try:
        async with (
            asyncio.timeout(TIMEOUT_SECONDS),
            httpx2.AsyncClient(
                headers={"Authorization": f"Bearer {key}"},
                timeout=TIMEOUT_SECONDS,  # its own default is shorter
            ) as http,
            Client(
                streamable_http_client(settings.ERP_URL, http_client=http)
            ) as client,
        ):
            result = await client.call_tool(tool, arguments)
    except Exception as error:
        raise ErpUnavailable(f"{tool}: {error}") from error
    if result.is_error or result.structured_content is None:
        raise ErpUnavailable(f"{tool}: {result.content}")
    # A list or a null arrives under "result"
    return result.structured_content.get("result", result.structured_content)
