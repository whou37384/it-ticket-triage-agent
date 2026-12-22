"""Tests for the multi-agent topology, memory factories, and FastAPI endpoints."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.agent import build_adk_app, build_root_agent
from app.config import Settings
from app.data.store import TicketStore
from app.memory import build_memory_service, build_session_service
from app.server import create_app


class _StubRuntime:
    """Deterministic stub replacing TicketAgentRuntime so API tests stay offline."""

    async def run_turn(
        self, *, message: str, user_id: str, session_id: str | None = None
    ) -> dict[str, Any]:
        return {
            "session_id": session_id or "sess-stub-001",
            "user_id": user_id,
            "response": f"Triaged: {message}",
            "triage_result": {"severity": "P3", "category": "network_vpn"},
            "pending_approval": None,
            "trace_id": "0" * 32,
        }


def test_agent_graph_topology() -> None:
    root = build_root_agent(Settings(app_env="test"))
    assert root.name == "intake_coordinator"
    sub_names = [a.name for a in root.sub_agents]
    assert sub_names == ["status_lookup_agent", "ticket_resolution_pipeline"]

    pipeline = root.sub_agents[1]
    assert [a.name for a in pipeline.sub_agents] == [
        "context_enrichment_stage",
        "triage_classifier_agent",
        "response_refinement_loop",
    ]
    adk_app = build_adk_app(Settings(app_env="test"))
    assert adk_app.events_compaction_config is not None


def test_memory_and_session_factories_validate_vertex_config() -> None:
    assert build_session_service(Settings(session_backend="memory")) is not None
    assert build_memory_service(Settings(memory_backend="memory")) is not None

    with pytest.raises(ValueError, match="GOOGLE_CLOUD_PROJECT"):
        build_session_service(Settings(session_backend="vertex", google_cloud_project=None))
    with pytest.raises(ValueError, match="AGENT_ENGINE_ID"):
        build_memory_service(
            Settings(memory_backend="vertex", google_cloud_project="demo", agent_engine_id=None)
        )


def test_fastapi_endpoints_end_to_end(isolated_store: TicketStore) -> None:
    settings = Settings(app_env="test", otel_exporter="none", log_format="json")
    application = create_app(settings, runtime=_StubRuntime())  # type: ignore[arg-type]

    with TestClient(application) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        triage = client.post(
            "/api/v1/triage",
            json={"message": "CorpVPN timeout", "user_id": "alex.rivera@northstargadgets.example"},
        )
        assert triage.status_code == 200
        assert triage.json()["session_id"] == "sess-stub-001"

        listing = client.get("/api/v1/tickets")
        assert listing.status_code == 200
        assert listing.json()["count"] == 2

        missing = client.get("/api/v1/tickets/INC-9999")
        assert missing.status_code == 404

        isolated_store.create_approval("INC-1001", "P1", "Needs approval")
        decision = client.post(
            "/api/v1/tickets/INC-1001/decision",
            json={
                "approved": False,
                "reviewer": "sec.lead@northstargadgets.example",
                "comment": "False alarm.",
            },
        )
        assert decision.status_code == 200
        assert decision.json()["approval"]["status"] == "rejected"
        assert decision.json()["ticket"]["status"] == "rejected"
