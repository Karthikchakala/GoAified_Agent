"""Standalone FastMCP server exposing least-privilege Postgres HR & IT tools.

Security boundaries:
- Employee / leave / asset reads run strictly as the `mcp_readonly` Postgres role
  (SELECT only on hr_it.employees, hr_it.leave_balances, hr_it.it_assets).
- Ticket creation / listing run strictly as the `ticket_writer` Postgres role
  (SELECT/INSERT only on hr_it.tickets).
- NO raw SQL execution tool is exposed.
- All queries are parameterized and validated against strict schemas.
"""

from __future__ import annotations

import logging
import os
import re
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Iterator, Literal, Optional

import psycopg
from psycopg.rows import dict_row
from starlette.requests import Request
from starlette.responses import JSONResponse
from mcp.server.fastmcp import FastMCP

# Configure DNS-rebinding protection gracefully for Docker internal hostnames
try:
    from mcp.server.transport_security import TransportSecuritySettings

    _TRANSPORT_SECURITY = TransportSecuritySettings(
        enable_dns_rebinding_protection=False,
    )
except Exception:
    _TRANSPORT_SECURITY = None

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s | %(levelname)s | deskline-mcp | %(message)s",
)
logger = logging.getLogger("deskline-mcp")

MCP_READONLY_DB_URL = os.getenv(
    "MCP_READONLY_DB_URL",
    "postgresql://mcp_readonly:mcp_readonly_change_me@postgres:5432/deskline",
)
TICKET_WRITER_DB_URL = os.getenv(
    "TICKET_WRITER_DB_URL",
    "postgresql://ticket_writer:ticket_writer_change_me@postgres:5432/deskline",
)
MCP_HOST = os.getenv("MCP_SERVER_HOST", "0.0.0.0")
MCP_PORT = int(os.getenv("MCP_SERVER_PORT", "8001"))

_EMPLOYEE_ID_RE = re.compile(r"^E\d{3,6}$")
_EMPLOYEE_ID_LOOSE_RE = re.compile(r"^E[\s\-]+(\d{3,6})$")


def _build_mcp() -> FastMCP:
    kwargs: dict[str, Any] = {
        "name": "deskline-hr-it-mcp",
        "host": MCP_HOST,
        "port": MCP_PORT,
        "stateless_http": True,
        "json_response": True,
    }
    if _TRANSPORT_SECURITY is not None:
        kwargs["transport_security"] = _TRANSPORT_SECURITY
    try:
        return FastMCP(**kwargs)
    except TypeError:
        # Compatibility fallback for older FastMCP signatures
        kwargs.pop("transport_security", None)
        kwargs.pop("stateless_http", None)
        kwargs.pop("json_response", None)
        return FastMCP(**kwargs)


mcp = _build_mcp()


def _serialize_value(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def _serialize_row(row: dict[str, Any]) -> dict[str, Any]:
    return {k: _serialize_value(v) for k, v in row.items()}


def _normalize_employee_id(employee_id: str) -> str:
    emp_id = (employee_id or "").strip().upper()
    # Normalize benign voice/typo spacing or hyphenation (e.g. "E 102", "E-102" -> "E102")
    loose_match = _EMPLOYEE_ID_LOOSE_RE.match(emp_id)
    if loose_match:
        emp_id = f"E{loose_match.group(1)}"
    if not _EMPLOYEE_ID_RE.match(emp_id):
        raise ValueError(
            f"Invalid employee_id '{employee_id}'. Expected format like 'E102'."
        )
    return emp_id


@contextmanager
def _readonly_conn() -> Iterator[psycopg.Connection]:
    with psycopg.connect(MCP_READONLY_DB_URL, row_factory=dict_row, connect_timeout=5) as conn:
        yield conn


@contextmanager
def _ticket_conn() -> Iterator[psycopg.Connection]:
    with psycopg.connect(TICKET_WRITER_DB_URL, row_factory=dict_row, connect_timeout=5) as conn:
        yield conn


@mcp.custom_route("/health", methods=["GET"])
async def health_check(_request: Request) -> JSONResponse:
    """Lightweight container health check verifying both DB roles can connect."""
    try:
        with _readonly_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 AS ok")
                cur.fetchone()
        with _ticket_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 AS ok")
                cur.fetchone()
        return JSONResponse({"status": "ok", "service": "deskline-mcp-server"})
    except Exception as exc:
        logger.warning("Health check failed: %s", exc)
        return JSONResponse(
            {"status": "degraded", "service": "deskline-mcp-server", "error": str(exc)},
            status_code=503,
        )


@mcp.tool()
def get_employee_leave_balance(employee_id: str) -> dict[str, Any]:
    """Fetch the current leave balance (annual, sick, casual, carry-forward) for an employee.

    Args:
        employee_id: Company employee ID, e.g. "E102".
    """
    try:
        emp_id = _normalize_employee_id(employee_id)
    except ValueError as exc:
        return {"found": False, "error": str(exc)}

    logger.info("Tool get_employee_leave_balance called for %s", emp_id)
    with _readonly_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    e.employee_id,
                    e.full_name,
                    e.department,
                    lb.leave_year,
                    lb.annual_total,
                    lb.annual_used,
                    (lb.annual_total + lb.carry_forward - lb.annual_used) AS annual_remaining,
                    lb.carry_forward,
                    lb.sick_total,
                    lb.sick_used,
                    (lb.sick_total - lb.sick_used) AS sick_remaining,
                    lb.casual_total,
                    lb.casual_used,
                    (lb.casual_total - lb.casual_used) AS casual_remaining,
                    lb.updated_at
                FROM hr_it.employees e
                JOIN hr_it.leave_balances lb ON lb.employee_id = e.employee_id
                WHERE e.employee_id = %s
                ORDER BY lb.leave_year DESC
                LIMIT 1
                """,
                (emp_id,),
            )
            row = cur.fetchone()

    if not row:
        return {"found": False, "employee_id": emp_id, "message": f"No leave record found for employee {emp_id}."}

    data = _serialize_row(row)
    return {
        "found": True,
        "employee_id": data["employee_id"],
        "full_name": data["full_name"],
        "department": data["department"],
        "leave_year": data["leave_year"],
        "annual": {
            "total": data["annual_total"],
            "carry_forward": data["carry_forward"],
            "used": data["annual_used"],
            "remaining": data["annual_remaining"],
        },
        "sick": {
            "total": data["sick_total"],
            "used": data["sick_used"],
            "remaining": data["sick_remaining"],
        },
        "casual": {
            "total": data["casual_total"],
            "used": data["casual_used"],
            "remaining": data["casual_remaining"],
        },
        "total_remaining_all_types": round(
            data["annual_remaining"] + data["sick_remaining"] + data["casual_remaining"], 1
        ),
        "updated_at": data["updated_at"],
    }


@mcp.tool()
def get_employee_it_assets(employee_id: str) -> dict[str, Any]:
    """List IT hardware assets assigned to an employee (laptops, monitors, serial numbers, warranties).

    Args:
        employee_id: Company employee ID, e.g. "E102".
    """
    try:
        emp_id = _normalize_employee_id(employee_id)
    except ValueError as exc:
        return {"found": False, "error": str(exc)}

    logger.info("Tool get_employee_it_assets called for %s", emp_id)
    with _readonly_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT employee_id, full_name, department
                FROM hr_it.employees
                WHERE employee_id = %s
                """,
                (emp_id,),
            )
            emp = cur.fetchone()
            if not emp:
                return {"found": False, "employee_id": emp_id, "message": f"Employee {emp_id} not found."}

            cur.execute(
                """
                SELECT
                    asset_id,
                    asset_type,
                    manufacturer,
                    model,
                    serial_number,
                    assigned_date,
                    warranty_expiry,
                    condition
                FROM hr_it.it_assets
                WHERE employee_id = %s
                ORDER BY asset_type, asset_id
                """,
                (emp_id,),
            )
            assets = [_serialize_row(r) for r in cur.fetchall()]

    return {
        "found": True,
        "employee_id": emp["employee_id"],
        "full_name": emp["full_name"],
        "department": emp["department"],
        "asset_count": len(assets),
        "assets": assets,
    }


@mcp.tool()
def get_employee_profile(employee_id: str) -> dict[str, Any]:
    """Fetch non-sensitive work profile info for an employee (never returns salary, SSN, PAN, or private IDs).

    Args:
        employee_id: Company employee ID, e.g. "E102".
    """
    try:
        emp_id = _normalize_employee_id(employee_id)
    except ValueError as exc:
        return {"found": False, "error": str(exc)}

    logger.info("Tool get_employee_profile called for %s", emp_id)
    with _readonly_conn() as conn:
        with conn.cursor() as cur:
            # Explicitly project ONLY non-sensitive work fields
            cur.execute(
                """
                SELECT
                    e.employee_id,
                    e.full_name,
                    e.department,
                    e.role_title,
                    e.manager_id,
                    m.full_name AS manager_name,
                    e.location,
                    e.work_mode,
                    e.hire_date,
                    e.status
                FROM hr_it.employees e
                LEFT JOIN hr_it.employees m ON m.employee_id = e.manager_id
                WHERE e.employee_id = %s
                """,
                (emp_id,),
            )
            row = cur.fetchone()

    if not row:
        return {"found": False, "employee_id": emp_id, "message": f"Employee {emp_id} not found."}

    return {"found": True, **_serialize_row(row)}


@mcp.tool()
def create_ticket(
    employee_id: str,
    category: Literal["HR", "IT"],
    priority: Literal["Low", "Medium", "High"],
    subject: str,
    description: str,
) -> dict[str, Any]:
    """Create a real HR or IT support ticket in Postgres and return its ticket ID (e.g. HD-1003).

    Args:
        employee_id: Company employee ID raising the ticket, e.g. "E102".
        category: Ticket department — must be "HR" or "IT".
        priority: Urgency level — must be "Low", "Medium", or "High".
        subject: Concise ticket title (max 160 chars).
        description: Detailed description of the request or issue.
    """
    try:
        emp_id = _normalize_employee_id(employee_id)
    except ValueError as exc:
        return {"created": False, "error": str(exc)}

    cat = (category or "").strip().upper()
    if cat not in {"HR", "IT"}:
        return {"created": False, "error": "category must be 'HR' or 'IT'."}

    prio = (priority or "").strip().title()
    if prio not in {"Low", "Medium", "High"}:
        return {"created": False, "error": "priority must be 'Low', 'Medium', or 'High'."}

    clean_subject = (subject or "").strip()[:160]
    clean_description = (description or "").strip()[:2000]
    if not clean_subject or not clean_description:
        return {"created": False, "error": "Both subject and description are required."}

    logger.info("Tool create_ticket called: emp=%s cat=%s prio=%s", emp_id, cat, prio)
    with _ticket_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT employee_id FROM hr_it.employees WHERE employee_id = %s", (emp_id,))
            if not cur.fetchone():
                return {
                    "created": False,
                    "error": f"Employee {emp_id} does not exist in directory. Please provide a valid employee ID (e.g. E102).",
                }
            cur.execute(
                """
                INSERT INTO hr_it.tickets (employee_id, category, priority, subject, description, status)
                VALUES (%s, %s, %s, %s, %s, 'Open')
                RETURNING ticket_id, employee_id, category, priority, subject, description, status, created_at
                """,
                (emp_id, cat, prio, clean_subject, clean_description),
            )
            row = cur.fetchone()
            conn.commit()

    ticket = _serialize_row(row)
    return {"created": True, **ticket}


@mcp.tool()
def list_tickets(employee_id: Optional[str] = None, limit: int = 20) -> dict[str, Any]:
    """List recent HR & IT support tickets, optionally filtered by employee_id.

    Args:
        employee_id: Optional employee ID filter, e.g. "E102". Omit to list all recent tickets.
        limit: Maximum number of tickets to return (1-50, default 20).
    """
    safe_limit = max(1, min(int(limit or 20), 50))
    emp_id: Optional[str] = None
    if employee_id:
        try:
            emp_id = _normalize_employee_id(employee_id)
        except ValueError as exc:
            return {"count": 0, "tickets": [], "error": str(exc)}

    logger.info("Tool list_tickets called: emp=%s limit=%s", emp_id, safe_limit)
    with _ticket_conn() as conn:
        with conn.cursor() as cur:
            if emp_id:
                cur.execute(
                    """
                    SELECT ticket_id, employee_id, category, priority, subject, description, status, created_at
                    FROM hr_it.tickets
                    WHERE employee_id = %s
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    (emp_id, safe_limit),
                )
            else:
                cur.execute(
                    """
                    SELECT ticket_id, employee_id, category, priority, subject, description, status, created_at
                    FROM hr_it.tickets
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    (safe_limit,),
                )
            tickets = [_serialize_row(r) for r in cur.fetchall()]

    return {"count": len(tickets), "tickets": tickets}


if __name__ == "__main__":
    logger.info("Starting Deskline FastMCP server on %s:%s/mcp (streamable-http)", MCP_HOST, MCP_PORT)
    mcp.run(transport="streamable-http")
