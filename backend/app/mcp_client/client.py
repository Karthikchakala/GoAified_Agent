"""Async client talking to the standalone FastMCP server over Streamable HTTP.

All employee lookups and ticket mutations go through MCP — never directly from
the agent to Postgres — preserving clean least-privilege service boundaries.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from app.config import get_settings

logger = logging.getLogger("deskline.mcp_client")


def _extract_tool_result(result: Any) -> dict[str, Any]:
    """Normalize MCP CallToolResult across structuredContent and text content."""
    structured = getattr(result, "structuredContent", None)
    if isinstance(structured, dict):
        # FastMCP may wrap primitive/dict returns in {"result": ...}
        if "result" in structured and len(structured) == 1 and isinstance(structured["result"], dict):
            return structured["result"]
        return structured

    content = getattr(result, "content", None) or []
    texts: list[str] = []
    for item in content:
        text = getattr(item, "text", None)
        if text:
            texts.append(text)
    if texts:
        joined = "\n".join(texts).strip()
        try:
            parsed = json.loads(joined)
            if isinstance(parsed, dict):
                return parsed
            return {"result": parsed}
        except json.JSONDecodeError:
            return {"raw_text": joined}

    return {"ok": True}


async def call_mcp_tool(tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Invoke a typed tool on the remote FastMCP server."""
    settings = get_settings()
    url = settings.mcp_server_url
    try:
        async with streamablehttp_client(url, timeout=15) as (read_stream, write_stream, _):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                result = await session.call_tool(tool_name, arguments=arguments)
                if getattr(result, "isError", False):
                    err = _extract_tool_result(result)
                    logger.warning("MCP tool '%s' returned error: %s", tool_name, err)
                    return {"error": str(err)}
                return _extract_tool_result(result)
    except Exception as exc:
        logger.error("MCP tool call '%s' failed against %s: %s", tool_name, url, exc)
        return {
            "error": f"Unable to reach the HR/IT database service (MCP server) for '{tool_name}': {exc}"
        }


async def check_mcp_health() -> tuple[bool, list[str]]:
    """Return (is_connected, list_of_tool_names) from the FastMCP server."""
    settings = get_settings()
    try:
        async with streamablehttp_client(settings.mcp_server_url, timeout=5) as (
            read_stream,
            write_stream,
            _,
        ):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                tools_resp = await session.list_tools()
                names = sorted(t.name for t in tools_resp.tools)
                return True, names
    except Exception as exc:
        logger.warning("MCP health check failed: %s", exc)
        return False, []


async def fetch_tickets_via_mcp(
    employee_id: Optional[str] = None, limit: int = 20
) -> list[dict[str, Any]]:
    """Convenience wrapper for `/api/tickets` backed by MCP `list_tickets`."""
    args: dict[str, Any] = {"limit": limit}
    if employee_id:
        args["employee_id"] = employee_id
    data = await call_mcp_tool("list_tickets", args)
    tickets = data.get("tickets")
    if isinstance(tickets, list):
        return tickets
    return []
