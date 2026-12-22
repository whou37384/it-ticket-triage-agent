"""Typed, deterministic ADK function tools for IT ticket triage and resolution."""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any

from google.adk.tools import ToolContext
from opentelemetry import trace

from app.config import get_settings
from app.context import sanitize_and_bound
from app.data.store import TicketStore
from app.models import (
    DEFAULT_ASSIGNEE_BY_CATEGORY,
    SLA_HOURS_BY_SEVERITY,
    Severity,
    TicketCategory,
    TicketStatus,
)
from app.observability import ticket_id_var

logger = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)

_store_override: TicketStore | None = None


@lru_cache(maxsize=1)
def _default_store() -> TicketStore:
    return TicketStore(get_settings().ticket_db_path)


def get_store() -> TicketStore:
    """Return the active TicketStore (supports injection in tests)."""
    return _store_override if _store_override is not None else _default_store()


def set_store_for_tests(store: TicketStore | None) -> None:
    """Override the active TicketStore during automated tests."""
    global _store_override
    _store_override = store
    _default_store.cache_clear()


def lookup_ticket(ticket_id: str) -> dict[str, Any]:
    """Look up a single IT support ticket and its approval history by ID.

    Use this tool when a user asks about the status, assignee, or notes of an
    existing incident such as ``INC-1001``.

    Args:
        ticket_id: The ticket identifier (for example, ``INC-1001``).

    Returns:
        A structured dict with ``status`` (``ok`` | ``not_found`` | ``error``)
        and the ticket record when found.
    """
    with tracer.start_as_current_span("tool.lookup_ticket") as span:
        cleaned = ticket_id.strip().upper()
        span.set_attribute("ticket.id", cleaned)
        if not cleaned.startswith("INC-") or len(cleaned) > 20:
            return {"status": "error", "error": f"Invalid ticket_id format: '{ticket_id}'."}
        ticket = get_store().get_ticket(cleaned)
        if not ticket:
            return {"status": "not_found", "error": f"Ticket '{cleaned}' was not found."}
        ticket_id_var.set(cleaned)
        return {"status": "ok", "ticket": ticket}


def list_employee_tickets(employee_email: str, limit: int = 5) -> dict[str, Any]:
    """List the most recent IT support tickets filed by a given employee.

    Args:
        employee_email: Fictional corporate email address
            (for example, ``alex.rivera@northstargadgets.example``).
        limit: Maximum number of tickets to return (1 to 10, default 5).

    Returns:
        A structured dict containing ``tickets`` ordered by most recently updated.
    """
    with tracer.start_as_current_span("tool.list_employee_tickets") as span:
        clamped = max(1, min(limit, 10))
        span.set_attribute("ticket.limit", clamped)
        if "@" not in employee_email:
            return {"status": "error", "error": "employee_email must be a valid email address."}
        tickets = get_store().list_tickets_by_reporter(employee_email, limit=clamped)
        return {"status": "ok", "count": len(tickets), "tickets": tickets}


def get_employee_profile(
    employee_email: str, tool_context: ToolContext | None = None
) -> dict[str, Any]:
    """Retrieve a fictional employee's profile, device, SLA tier, and recent tickets.

    Call this during triage to understand the requester's OS, department, SLA tier,
    and whether this matches a recurring incident.

    Args:
        employee_email: Requester's email address.

    Returns:
        A structured dict with employee metadata and up to 3 recent tickets.
    """
    with tracer.start_as_current_span("tool.get_employee_profile"):
        if "@" not in employee_email:
            return {"status": "error", "error": "employee_email must be a valid email address."}
        store = get_store()
        profile = store.get_employee(employee_email)
        if not profile:
            return {
                "status": "not_found",
                "employee": {
                    "email": employee_email.strip().lower(),
                    "sla_tier": "standard",
                    "note": "No directory record found; default to standard SLA.",
                },
                "recent_tickets": [],
            }
        recent = store.list_tickets_by_reporter(employee_email, limit=3)
        if tool_context is not None:
            tool_context.state["requester_email"] = profile["email"]
            tool_context.state["requester_sla_tier"] = profile["sla_tier"]
        return {"status": "ok", "employee": profile, "recent_tickets": recent}


def search_knowledge_base(
    query: str,
    category: str | None = None,
    limit: int = 3,
) -> dict[str, Any]:
    """Search the internal IT runbook and knowledge base for matching articles.

    Args:
        query: Natural-language search terms describing the issue or error code.
        category: Optional category filter (``network_vpn``, ``identity_access``,
            ``hardware``, ``software``, ``security``, ``outage``).
        limit: Maximum number of articles to return (1 to 5, default 3).

    Returns:
        A structured dict with matching KB snippets bounded for context hygiene.
    """
    with tracer.start_as_current_span("tool.search_knowledge_base") as span:
        clamped = max(1, min(limit, 5))
        span.set_attribute("kb.query_length", len(query))
        if category:
            span.set_attribute("kb.category", category)
        max_chars = get_settings().max_kb_snippet_chars
        articles = get_store().search_kb(query=query, category=category, limit=clamped)
        bounded = [
            {
                "article_id": a["article_id"],
                "category": a["category"],
                "title": a["title"],
                "relevance_score": a["relevance_score"],
                "content": sanitize_and_bound(a["content"], max_chars),
            }
            for a in articles
        ]
        return {"status": "ok", "count": len(bounded), "articles": bounded}


def create_or_update_ticket(
    title: str,
    description: str,
    reporter: str,
    category: str,
    severity: str,
    status: str = "open",
    resolution_notes: str = "",
    ticket_id: str | None = None,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Create a new IT ticket or update an existing one in the synthetic ticket store.

    Automatically derives SLA hours and default assignee queue from ``severity``
    and ``category`` so routing stays consistent and deterministic.

    Args:
        title: Short summary of the issue (max 160 chars).
        description: Detailed problem description (no passwords or secrets).
        reporter: Requester's email address.
        category: One of ``network_vpn``, ``identity_access``, ``hardware``,
            ``software``, ``security``, ``outage``, ``other``.
        severity: One of ``P1``, ``P2``, ``P3``, ``P4``.
        status: One of ``open``, ``in_progress``, ``awaiting_approval``,
            ``resolved``, ``rejected``.
        resolution_notes: Troubleshooting steps provided or triage notes.
        ticket_id: Optional existing ticket ID (for updates only).

    Returns:
        A structured dict containing the saved ticket record.
    """
    with tracer.start_as_current_span("tool.create_or_update_ticket") as span:
        try:
            sev = Severity(severity.upper().strip())
        except ValueError:
            return {"status": "error", "error": f"Invalid severity '{severity}'. Use P1-P4."}

        try:
            cat = TicketCategory(category.lower().strip())
        except ValueError:
            cat = TicketCategory.OTHER

        try:
            st = TicketStatus(status.lower().strip())
        except ValueError:
            return {"status": "error", "error": f"Invalid status '{status}'."}

        # P1 and security tickets cannot be silently auto-resolved without review.
        if (sev == Severity.P1 or cat == TicketCategory.SECURITY) and st == TicketStatus.RESOLVED:
            st = TicketStatus.AWAITING_APPROVAL

        sla_hours = SLA_HOURS_BY_SEVERITY[sev]
        assignee = DEFAULT_ASSIGNEE_BY_CATEGORY[cat]
        saved = get_store().upsert_ticket(
            ticket_id=ticket_id,
            title=sanitize_and_bound(title, 160),
            description=sanitize_and_bound(description, 2000),
            reporter=reporter.strip().lower(),
            category=cat.value,
            severity=sev.value,
            status=st.value,
            assignee=assignee,
            sla_hours=sla_hours,
            resolution_notes=sanitize_and_bound(resolution_notes, 2000),
        )
        span.set_attribute("ticket.id", saved["ticket_id"])
        span.set_attribute("ticket.severity", sev.value)
        span.set_attribute("ticket.category", cat.value)
        ticket_id_var.set(saved["ticket_id"])

        if tool_context is not None:
            tool_context.state["active_ticket_id"] = saved["ticket_id"]
            tool_context.state["active_ticket_severity"] = sev.value
        return {"status": "ok", "ticket": saved}


def request_escalation_approval(
    ticket_id: str,
    severity: str,
    reason: str,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Queue a human-in-the-loop (HITL) manager approval for high-risk actions.

    ALWAYS call this tool for ``P1`` incidents, suspected security compromises,
    or privileged/admin access requests. Never grant admin access directly.

    Args:
        ticket_id: Existing ticket identifier (for example, ``INC-1003``).
        severity: Incident severity (``P1``-``P4``).
        reason: Concise justification explaining why human approval is required.

    Returns:
        A structured dict containing the created pending approval record.
    """
    with tracer.start_as_current_span("tool.request_escalation_approval") as span:
        cleaned = ticket_id.strip().upper()
        store = get_store()
        if not store.get_ticket(cleaned):
            return {"status": "error", "error": f"Cannot escalate unknown ticket '{cleaned}'."}

        safe_reason = sanitize_and_bound(reason, 600)
        approval = store.create_approval(
            ticket_id=cleaned,
            severity=severity.upper().strip(),
            reason=safe_reason,
        )
        span.set_attribute("ticket.id", cleaned)
        span.set_attribute("approval.id", approval["approval_id"])
        logger.info(
            "Escalation queued for human approval",
            extra={
                "extra_fields": {
                    "approval_id": approval["approval_id"],
                    "ticket_id": cleaned,
                    "severity": approval["severity"],
                }
            },
        )
        if tool_context is not None:
            tool_context.state["pending_approval"] = approval
            if hasattr(tool_context, "request_confirmation"):
                try:
                    tool_context.request_confirmation(
                        hint=f"Approve escalation for {cleaned} ({approval['severity']})?",
                        payload={
                            "approval_id": approval["approval_id"],
                            "ticket_id": cleaned,
                            "severity": approval["severity"],
                            "reason": safe_reason,
                        },
                    )
                except Exception:
                    # Non-resumable runners still track approval via state + SQLite.
                    logger.debug("request_confirmation skipped on non-resumable runner")
        return {
            "status": "awaiting_human_approval",
            "approval": approval,
            "message": (
                f"Ticket {cleaned} has been paused for manager approval "
                f"(approval ID: {approval['approval_id']})."
            ),
        }
