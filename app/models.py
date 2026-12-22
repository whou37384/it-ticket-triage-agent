"""Typed domain and API schemas for the IT Ticket Triage Agent."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class Severity(StrEnum):
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"
    P4 = "P4"


class TicketCategory(StrEnum):
    NETWORK_VPN = "network_vpn"
    IDENTITY_ACCESS = "identity_access"
    HARDWARE = "hardware"
    SOFTWARE = "software"
    SECURITY = "security"
    OUTAGE = "outage"
    OTHER = "other"


class TicketStatus(StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    AWAITING_APPROVAL = "awaiting_approval"
    RESOLVED = "resolved"
    REJECTED = "rejected"


SLA_HOURS_BY_SEVERITY: dict[Severity, int] = {
    Severity.P1: 1,
    Severity.P2: 4,
    Severity.P3: 24,
    Severity.P4: 72,
}

DEFAULT_ASSIGNEE_BY_CATEGORY: dict[TicketCategory, str] = {
    TicketCategory.NETWORK_VPN: "netops-queue@northstargadgets.example",
    TicketCategory.IDENTITY_ACCESS: "iam-ops-queue@northstargadgets.example",
    TicketCategory.HARDWARE: "endpoint-ops-queue@northstargadgets.example",
    TicketCategory.SOFTWARE: "workplace-apps-queue@northstargadgets.example",
    TicketCategory.SECURITY: "secops-queue@northstargadgets.example",
    TicketCategory.OUTAGE: "sre-oncall-queue@northstargadgets.example",
    TicketCategory.OTHER: "servicedesk-queue@northstargadgets.example",
}


class TriageClassification(BaseModel):
    """Structured output produced by the triage classifier sub-agent."""

    severity: Severity = Field(description="Assigned incident severity (P1 critical to P4 low).")
    category: TicketCategory = Field(description="Normalized IT support category.")
    sla_hours: int = Field(description="Target response SLA in hours.")
    requires_human_approval: bool = Field(
        description=(
            "True for P1 incidents, security events, or privileged access/admin elevation."
        )
    )
    suggested_assignee: str = Field(description="Target synthetic support queue email.")
    rationale: str = Field(description="Concise explanation referencing facts from context.")


class TriageRequest(BaseModel):
    """HTTP payload to submit a message or ticket to the agent."""

    message: str = Field(min_length=1, max_length=4000, description="User or ticket text.")
    user_id: str = Field(
        default="alex.rivera@northstargadgets.example",
        min_length=1,
        max_length=200,
    )
    session_id: str | None = Field(default=None, max_length=200)


class TriageResponse(BaseModel):
    """HTTP response returned after running the agent pipeline."""

    session_id: str
    user_id: str
    response: str
    triage_result: dict[str, Any] | None = None
    pending_approval: dict[str, Any] | None = None
    trace_id: str | None = None


class ApprovalDecisionRequest(BaseModel):
    """Manager decision for a pending escalation approval."""

    approved: bool
    reviewer: str = Field(min_length=1, max_length=200)
    comment: str = Field(default="", max_length=1000)


class HealthResponse(BaseModel):
    """Service liveness/readiness response."""

    status: str
    app_name: str
    version: str
    environment: str
