"""Execution harness wrapping ADK Runner, sessions, memory, and tracing."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from google.adk.memory import BaseMemoryService
from google.adk.runners import Runner
from google.adk.sessions import BaseSessionService
from google.genai import types
from opentelemetry import trace

from app.agent import build_adk_app
from app.config import Settings, get_settings
from app.memory import build_memory_service, build_session_service
from app.observability import (
    get_current_trace_id,
    session_id_var,
    ticket_id_var,
    user_id_var,
)

logger = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)


class TicketAgentRuntime:
    """Manages an ADK Runner with session, memory, and telemetry instrumentation."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        session_service: BaseSessionService | None = None,
        memory_service: BaseMemoryService | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.adk_app = build_adk_app(self.settings, adk_app_name=self.settings.app_name)
        self.session_service = session_service or build_session_service(self.settings)
        self.memory_service = memory_service or build_memory_service(self.settings)
        self.runner = Runner(
            app=self.adk_app,
            session_service=self.session_service,
            memory_service=self.memory_service,
            auto_create_session=True,
        )

    async def run_turn(
        self,
        *,
        message: str,
        user_id: str,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        """Run one user turn through the multi-agent pipeline and return metadata."""
        sid = session_id or f"sess-{uuid.uuid4().hex[:12]}"
        tok_sid = session_id_var.set(sid)
        tok_uid = user_id_var.set(user_id)
        tok_tid = ticket_id_var.set(None)

        final_texts: list[str] = []
        try:
            with tracer.start_as_current_span("agent.run_turn") as span:
                span.set_attribute("app.session_id", sid)
                span.set_attribute("app.user_id", user_id)
                span.set_attribute("app.message_length", len(message))

                content = types.Content(role="user", parts=[types.Part.from_text(text=message)])
                async for event in self.runner.run_async(
                    user_id=user_id,
                    session_id=sid,
                    new_message=content,
                ):
                    if event.content and event.content.parts and event.is_final_response():
                        for part in event.content.parts:
                            if getattr(part, "text", None):
                                text = part.text.strip()
                                is_reviewer_ack = getattr(
                                    event, "author", None
                                ) == "quality_reviewer_agent" and text.upper().startswith(
                                    "APPROVED"
                                )
                                if text and not is_reviewer_ack:
                                    final_texts.append(text)

                session = await self.session_service.get_session(
                    app_name=self.settings.app_name,
                    user_id=user_id,
                    session_id=sid,
                )
                state = dict(session.state) if session else {}
                triage_result = state.get("triage_result")
                if hasattr(triage_result, "model_dump"):
                    triage_result = triage_result.model_dump()

                # Prefer the reviewed draft response when the refinement loop ran.
                draft = state.get("draft_response")
                reply = (
                    draft.strip()
                    if isinstance(draft, str) and draft.strip() and not final_texts
                    else (final_texts[-1] if final_texts else "No response generated.")
                )
                trace_id = get_current_trace_id()
                return {
                    "session_id": sid,
                    "user_id": user_id,
                    "response": reply,
                    "triage_result": triage_result if isinstance(triage_result, dict) else None,
                    "pending_approval": state.get("pending_approval"),
                    "trace_id": trace_id,
                }
        finally:
            session_id_var.reset(tok_sid)
            user_id_var.reset(tok_uid)
            ticket_id_var.reset(tok_tid)
