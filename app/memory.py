"""Factories for ADK short-term SessionService and long-term MemoryService."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from google.adk.memory import BaseMemoryService, InMemoryMemoryService, VertexAiMemoryBankService
from google.adk.sessions import BaseSessionService, InMemorySessionService, VertexAiSessionService

from app.config import Settings

logger = logging.getLogger(__name__)


def build_session_service(settings: Settings) -> BaseSessionService:
    """Create the configured ADK SessionService backend.

    Supported backends:
    - ``memory``: In-memory sessions (default for local dev and unit tests).
    - ``sqlite``: Persistent SQLite via SQLAlchemy async (requires ``greenlet``).
    - ``vertex``: Managed Vertex AI Session Service.
    """
    if settings.session_backend == "memory":
        return InMemorySessionService()

    if settings.session_backend == "sqlite":
        from google.adk.sessions import DatabaseSessionService

        Path("data").mkdir(parents=True, exist_ok=True)
        logger.info("Using SQLite DatabaseSessionService")
        return DatabaseSessionService(db_url=settings.session_db_url)

    if settings.session_backend == "vertex":
        if not settings.google_cloud_project or not settings.agent_engine_id:
            raise ValueError(
                "SESSION_BACKEND=vertex requires GOOGLE_CLOUD_PROJECT and AGENT_ENGINE_ID."
            )
        logger.info("Using VertexAiSessionService")
        return VertexAiSessionService(
            project=settings.google_cloud_project,
            location=settings.google_cloud_location,
            agent_engine_id=settings.agent_engine_id,
        )

    raise ValueError(f"Unsupported SESSION_BACKEND: {settings.session_backend}")


def build_memory_service(settings: Settings) -> BaseMemoryService:
    """Create the configured ADK cross-session MemoryService backend.

    Supported backends:
    - ``memory``: In-memory keyword memory service (default for local dev and tests).
    - ``vertex``: Managed Vertex AI Memory Bank.
    """
    if settings.memory_backend == "memory":
        return InMemoryMemoryService()

    if settings.memory_backend == "vertex":
        if not settings.google_cloud_project or not settings.agent_engine_id:
            raise ValueError(
                "MEMORY_BACKEND=vertex requires GOOGLE_CLOUD_PROJECT and AGENT_ENGINE_ID."
            )
        logger.info("Using VertexAiMemoryBankService")
        return VertexAiMemoryBankService(
            project=settings.google_cloud_project,
            location=settings.google_cloud_location,
            agent_engine_id=settings.agent_engine_id,
        )

    raise ValueError(f"Unsupported MEMORY_BACKEND: {settings.memory_backend}")


async def persist_session_to_memory(callback_context: Any) -> None:
    """ADK after_agent_callback that indexes completed sessions into MemoryService.

    Gracefully skips when running without a configured memory service (for example,
    during lightweight unit tests or standalone `adk run` invocations).
    """
    invocation = getattr(callback_context, "_invocation_context", None)
    if invocation is None:
        return
    memory_service = getattr(invocation, "memory_service", None)
    session = getattr(invocation, "session", None)
    if memory_service is None or session is None:
        return
    try:
        await memory_service.add_session_to_memory(session)
        logger.info(
            "Indexed session into long-term memory",
            extra={"extra_fields": {"session_id": getattr(session, "id", None)}},
        )
    except Exception:
        logger.warning("Failed to persist session to memory; continuing", exc_info=True)
