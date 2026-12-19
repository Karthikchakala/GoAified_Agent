"""LangChain tool definitions combining RAG (pgvector) and remote MCP tools."""

from __future__ import annotations

import asyncio
from typing import Any, Literal, Optional

from langchain_core.tools import BaseTool, tool

from app.mcp_client.client import call_mcp_tool
from app.rag.retriever import search_policies


@tool
async def search_policy_docs(query: str) -> dict[str, Any]:
    """Search official Deskline HR & IT policy documents (leave, WFH/hybrid, IT security/passwords/VPN/MFA/USB, hardware/laptops, expenses/reimbursements).

    Always call this tool for any policy question before answering. Returns
    only sections above the similarity threshold with exact citation labels.
    """
    return await asyncio.to_thread(search_policies, query)


@tool
async def get_employee_leave_balance(employee_id: str) -> dict[str, Any]:
    """Look up live leave balances (annual, sick, casual, carry-forward) for an employee ID such as E102."""
    return await call_mcp_tool(
        "get_employee_leave_balance", {"employee_id": employee_id}
    )


@tool
async def get_employee_it_assets(employee_id: str) -> dict[str, Any]:
    """List IT assets (laptops, monitors, docks, serial numbers, warranties) assigned to an employee ID such as E102."""
    return await call_mcp_tool(
        "get_employee_it_assets", {"employee_id": employee_id}
    )


@tool
async def get_employee_profile(employee_id: str) -> dict[str, Any]:
    """Look up non-sensitive employee work profile (name, department, role, manager, location, work mode)."""
    return await call_mcp_tool(
        "get_employee_profile", {"employee_id": employee_id}
    )


@tool
async def create_ticket(
    employee_id: str,
    category: Literal["HR", "IT"],
    priority: Literal["Low", "Medium", "High"],
    subject: str,
    description: str,
) -> dict[str, Any]:
    """Create a real HR or IT support ticket in Postgres and return its ticket ID (e.g., HD-1003)."""
    return await call_mcp_tool(
        "create_ticket",
        {
            "employee_id": employee_id,
            "category": category,
            "priority": priority,
            "subject": subject,
            "description": description,
        },
    )


@tool
async def list_tickets(
    employee_id: Optional[str] = None, limit: int = 20
) -> dict[str, Any]:
    """List recent HR & IT support tickets, optionally filtered by employee_id."""
    args: dict[str, Any] = {"limit": limit}
    if employee_id:
        args["employee_id"] = employee_id
    return await call_mcp_tool("list_tickets", args)


AGENT_TOOLS: list[BaseTool] = [
    search_policy_docs,
    get_employee_leave_balance,
    get_employee_it_assets,
    get_employee_profile,
    create_ticket,
    list_tickets,
]

TOOLS_BY_NAME: dict[str, BaseTool] = {t.name: t for t in AGENT_TOOLS}

RAG_TOOL_NAMES = {"search_policy_docs"}
MCP_TOOL_NAMES = {
    "get_employee_leave_balance",
    "get_employee_it_assets",
    "get_employee_profile",
    "create_ticket",
    "list_tickets",
}
