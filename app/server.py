"""FastAPI service exposing the IT Ticket Triage Agent and HITL approval endpoints."""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from opentelemetry import trace

from app.config import Settings, get_settings
from app.models import (
    ApprovalDecisionRequest,
    HealthResponse,
    TriageRequest,
    TriageResponse,
)
from app.observability import configure_logging, configure_tracing
from app.runtime import TicketAgentRuntime
from app.tools import get_store

logger = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    runtime: TicketAgentRuntime | None = None,
) -> FastAPI:
    """Build and configure the FastAPI application."""
    cfg = settings or get_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        configure_logging(cfg)
        configure_tracing(cfg)
        application.state.settings = cfg
        application.state.runtime = runtime or TicketAgentRuntime(cfg)
        logger.info("Service started", extra={"extra_fields": {"env": cfg.app_env}})
        yield
        logger.info("Service shutting down")

    application = FastAPI(
        title="Northstar Gadgets IT Ticket Triage Agent",
        version=cfg.app_version,
        description="Enterprise multi-agent IT support triage and resolution API powered by ADK.",
        lifespan=lifespan,
    )

    @application.middleware("http")
    async def observability_middleware(request: Request, call_next: Any) -> Response:
        start = time.perf_counter()
        with tracer.start_as_current_span(f"http.{request.method} {request.url.path}") as span:
            response: Response = await call_next(request)
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            span.set_attribute("http.status_code", response.status_code)
            span.set_attribute("http.duration_ms", duration_ms)
            logger.info(
                "HTTP request handled",
                extra={
                    "extra_fields": {
                        "method": request.method,
                        "path": request.url.path,
                        "status_code": response.status_code,
                        "duration_ms": duration_ms,
                    }
                },
            )
            return response

    @application.get("/health", response_model=HealthResponse, tags=["system"])
    async def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            app_name=cfg.app_name,
            version=cfg.app_version,
            environment=cfg.app_env,
        )

    @application.post("/api/v1/triage", response_model=TriageResponse, tags=["agent"])
    async def triage(payload: TriageRequest, request: Request) -> TriageResponse:
        rt: TicketAgentRuntime = request.app.state.runtime
        result = await rt.run_turn(
            message=payload.message,
            user_id=payload.user_id,
            session_id=payload.session_id,
        )
        return TriageResponse(**result)

    @application.get("/api/v1/tickets", tags=["tickets"])
    async def list_tickets(status: str | None = None) -> dict[str, Any]:
        tickets = get_store().list_tickets(status=status)
        return {"count": len(tickets), "tickets": tickets}

    @application.get("/api/v1/tickets/{ticket_id}", tags=["tickets"])
    async def get_ticket(ticket_id: str) -> dict[str, Any]:
        ticket = get_store().get_ticket(ticket_id)
        if not ticket:
            raise HTTPException(status_code=404, detail=f"Ticket '{ticket_id}' not found.")
        return {"ticket": ticket}

    @application.post("/api/v1/tickets/{ticket_id}/decision", tags=["approvals"])
    async def decide_approval(ticket_id: str, body: ApprovalDecisionRequest) -> dict[str, Any]:
        """Record a human manager's approve/reject decision for a pending escalation."""
        resolved = get_store().resolve_latest_approval(
            ticket_id,
            approved=body.approved,
            reviewer=body.reviewer,
            comment=body.comment,
        )
        if not resolved:
            raise HTTPException(
                status_code=404,
                detail=f"No pending approval found for ticket '{ticket_id}'.",
            )
        logger.info(
            "Human approval decision recorded",
            extra={
                "extra_fields": {
                    "ticket_id": resolved["ticket_id"],
                    "approval_id": resolved["approval_id"],
                    "decision": resolved["status"],
                    "reviewer": body.reviewer,
                }
            },
        )
        return {"approval": resolved, "ticket": get_store().get_ticket(resolved["ticket_id"])}

    return application


api = create_app()
