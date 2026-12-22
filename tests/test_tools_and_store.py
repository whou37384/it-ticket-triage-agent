"""Unit tests for the SQLite TicketStore and ADK function tools."""

from __future__ import annotations

from types import SimpleNamespace

from app.data.store import TicketStore
from app.tools import (
    create_or_update_ticket,
    get_employee_profile,
    list_employee_tickets,
    lookup_ticket,
    request_escalation_approval,
    search_knowledge_base,
)


def _fake_tool_context() -> SimpleNamespace:
    return SimpleNamespace(state={}, agent_name="test_agent")


def test_lookup_seeded_ticket(isolated_store: TicketStore) -> None:
    res = lookup_ticket("inc-1001")
    assert res["status"] == "ok"
    assert res["ticket"]["ticket_id"] == "INC-1001"
    assert res["ticket"]["category"] == "hardware"


def test_lookup_invalid_and_missing_ticket(isolated_store: TicketStore) -> None:
    assert lookup_ticket("BAD-999")["status"] == "error"
    assert lookup_ticket("INC-9999")["status"] == "not_found"


def test_list_employee_tickets(isolated_store: TicketStore) -> None:
    res = list_employee_tickets("alex.rivera@northstargadgets.example")
    assert res["status"] == "ok"
    assert res["count"] >= 1
    assert list_employee_tickets("not-an-email")["status"] == "error"


def test_get_employee_profile_populates_state(isolated_store: TicketStore) -> None:
    ctx = _fake_tool_context()
    res = get_employee_profile("priya.nair@northstargadgets.example", tool_context=ctx)  # type: ignore[arg-type]
    assert res["status"] == "ok"
    assert res["employee"]["sla_tier"] == "priority"
    assert ctx.state["requester_sla_tier"] == "priority"

    missing = get_employee_profile("nobody@northstargadgets.example")
    assert missing["status"] == "not_found"
    assert missing["employee"]["sla_tier"] == "standard"


def test_search_knowledge_base_ranks_relevant_article(isolated_store: TicketStore) -> None:
    res = search_knowledge_base("CorpVPN timeout error 408", category="network_vpn")
    assert res["status"] == "ok"
    assert res["articles"][0]["article_id"] == "KB-101"


def test_create_ticket_derives_sla_and_queue(isolated_store: TicketStore) -> None:
    ctx = _fake_tool_context()
    res = create_or_update_ticket(
        title="Need Figma Pro license",
        description="Joining new design sprint.",
        reporter="sam.chen@northstargadgets.example",
        category="software",
        severity="P4",
        tool_context=ctx,  # type: ignore[arg-type]
    )
    assert res["status"] == "ok"
    ticket = res["ticket"]
    assert ticket["ticket_id"] == "INC-1003"
    assert ticket["sla_hours"] == 72
    assert ticket["assignee"] == "workplace-apps-queue@northstargadgets.example"
    assert ctx.state["active_ticket_id"] == "INC-1003"


def test_p1_and_security_cannot_auto_resolve(isolated_store: TicketStore) -> None:
    res = create_or_update_ticket(
        title="Entered password on phishing site",
        description="Clicked suspicious link.",
        reporter="jordan.kim@northstargadgets.example",
        category="security",
        severity="P1",
        status="resolved",
    )
    assert res["ticket"]["status"] == "awaiting_approval"
    assert res["ticket"]["sla_hours"] == 1


def test_request_escalation_approval_and_decision(isolated_store: TicketStore) -> None:
    ctx = _fake_tool_context()
    esc = request_escalation_approval(
        ticket_id="INC-1001",
        severity="P1",
        reason="Whole floor affected by dock power fault.",
        tool_context=ctx,  # type: ignore[arg-type]
    )
    assert esc["status"] == "awaiting_human_approval"
    assert esc["approval"]["status"] == "pending"
    assert ctx.state["pending_approval"]["ticket_id"] == "INC-1001"

    ticket = isolated_store.get_ticket("INC-1001")
    assert ticket is not None and ticket["status"] == "awaiting_approval"

    decision = isolated_store.resolve_latest_approval(
        "INC-1001",
        approved=True,
        reviewer="mgr.lee@northstargadgets.example",
        comment="Approved for emergency swap.",
    )
    assert decision is not None and decision["status"] == "approved"
    updated = isolated_store.get_ticket("INC-1001")
    assert updated is not None and updated["status"] == "in_progress"
