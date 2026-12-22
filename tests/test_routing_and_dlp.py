"""Unit tests for strategic model routing and Google Cloud DLP redaction."""

from __future__ import annotations

from types import SimpleNamespace

from google.adk.models import LlmRequest
from google.genai import types

from app.agent import build_root_agent
from app.callbacks import before_model_guardrail
from app.config import Settings
from app.dlp import DlpRedactor
from app.routing import ModelRouter, ModelTier


def test_static_per_agent_model_tiers() -> None:
    settings = Settings(
        gemini_model_fast="gemini-2.5-flash-lite",
        gemini_model_standard="gemini-2.5-flash",
        gemini_model_reasoning="gemini-2.5-pro",
    )
    root = build_root_agent(settings)
    assert root.model == "gemini-2.5-flash-lite"
    assert root.sub_agents[0].model == "gemini-2.5-flash-lite"  # type: ignore[attr-defined]

    pipeline = root.sub_agents[1]
    enrichment = pipeline.sub_agents[0]
    classifier = pipeline.sub_agents[1]
    loop = pipeline.sub_agents[2]

    assert enrichment.sub_agents[0].model == "gemini-2.5-flash-lite"  # type: ignore[attr-defined]
    assert enrichment.sub_agents[1].model == "gemini-2.5-flash-lite"  # type: ignore[attr-defined]
    assert classifier.model == "gemini-2.5-flash"  # type: ignore[attr-defined]
    assert loop.sub_agents[0].model == "gemini-2.5-flash"  # type: ignore[attr-defined]
    assert loop.sub_agents[1].model == "gemini-2.5-pro"  # type: ignore[attr-defined]


def test_dynamic_model_escalation_on_p1_and_critique() -> None:
    router = ModelRouter(Settings())
    normal = router.resolve_runtime_route("draft_writer_agent", severity="P3", category="software")
    assert normal.tier == ModelTier.STANDARD
    assert normal.escalated is False

    p1 = router.resolve_runtime_route("draft_writer_agent", severity="P1", category="outage")
    assert p1.tier == ModelTier.REASONING
    assert p1.escalated is True

    retry = router.resolve_runtime_route(
        "draft_writer_agent", severity="P3", has_review_feedback=True
    )
    assert retry.tier == ModelTier.REASONING
    assert retry.escalated is True
    assert retry.reason == "escalated_after_reviewer_critique"


def test_before_model_callback_upgrades_request_model_on_p1() -> None:
    ctx = SimpleNamespace(
        agent_name="draft_writer_agent",
        state={"triage_result": {"severity": "P1", "category": "security"}},
    )
    req = LlmRequest(
        model="gemini-2.5-flash",
        contents=[types.Content(role="user", parts=[types.Part.from_text(text="Phishing alert")])],
    )
    resp = before_model_guardrail(ctx, req)  # type: ignore[arg-type]
    assert resp is None
    assert req.model == "gemini-2.5-pro"
    assert ctx.state["model_route:draft_writer_agent"]["escalated"] is True


class _FakeDlpClient:
    def __init__(self, *, should_fail: bool = False) -> None:
        self.should_fail = should_fail
        self.calls: list[dict[str, object]] = []

    def deidentify_content(self, *, request: dict[str, object]) -> SimpleNamespace:
        self.calls.append(request)
        if self.should_fail:
            raise RuntimeError("DLP API unavailable")
        text = str(request["item"]["value"])  # type: ignore[index]
        masked = text.replace("555-019-2834", "[PHONE_NUMBER]")
        return SimpleNamespace(item=SimpleNamespace(value=masked))


def test_dlp_redactor_calls_api_when_enabled() -> None:
    fake_client = _FakeDlpClient()
    redactor = DlpRedactor(
        Settings(enable_cloud_dlp=True, google_cloud_project="demo-proj"),
        client=fake_client,
    )
    assert redactor.enabled is True
    out = redactor.redact("Call me at 555-019-2834 about VPN.")
    assert out == "Call me at [PHONE_NUMBER] about VPN."
    assert len(fake_client.calls) == 1
    assert fake_client.calls[0]["parent"] == "projects/demo-proj/locations/global"


def test_dlp_redactor_falls_back_to_regex_on_error_or_disabled() -> None:
    failing_client = _FakeDlpClient(should_fail=True)
    redactor = DlpRedactor(
        Settings(enable_cloud_dlp=True, google_cloud_project="demo-proj"),
        client=failing_client,
    )
    out = redactor.redact("User pasted password=topsecret and phone 555-019-2834")
    assert "topsecret" not in out
    assert "password=[REDACTED]" in out

    disabled = DlpRedactor(Settings(enable_cloud_dlp=False), client=failing_client)
    assert disabled.enabled is False
