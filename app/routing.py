"""Strategic model routing for balancing cost, latency, and reasoning quality.

Assigns lighter models to high-frequency, simple tasks (routing, lookup, context
fetching), balanced models to standard triage/drafting, and heavier reasoning
models to complex policy auditing, P1/security escalations, and revision loops.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from app.config import Settings


class ModelTier(StrEnum):
    FAST = "fast"
    STANDARD = "standard"
    REASONING = "reasoning"


DEFAULT_AGENT_TIERS: dict[str, ModelTier] = {
    "intake_coordinator": ModelTier.FAST,
    "status_lookup_agent": ModelTier.FAST,
    "employee_context_agent": ModelTier.FAST,
    "kb_research_agent": ModelTier.FAST,
    "triage_classifier_agent": ModelTier.STANDARD,
    "draft_writer_agent": ModelTier.STANDARD,
    "quality_reviewer_agent": ModelTier.REASONING,
}

_HIGH_RISK_SEVERITIES = {"P1"}
_HIGH_RISK_CATEGORIES = {"security", "outage"}


@dataclass(frozen=True)
class RoutingDecision:
    """Selected model, tier, and auditable justification."""

    tier: ModelTier
    model: str
    reason: str
    escalated: bool = False


class ModelRouter:
    """Resolves static per-agent models and dynamic runtime tier escalations."""

    def __init__(self, settings: Settings) -> None:
        self._models_by_tier: dict[ModelTier, str] = {
            ModelTier.FAST: settings.gemini_model_fast,
            ModelTier.STANDARD: settings.gemini_model_standard or settings.gemini_model,
            ModelTier.REASONING: settings.gemini_model_reasoning,
        }

    def model_for_tier(self, tier: ModelTier) -> str:
        return self._models_by_tier[tier]

    def model_for_agent(self, agent_name: str) -> str:
        tier = DEFAULT_AGENT_TIERS.get(agent_name, ModelTier.STANDARD)
        return self._models_by_tier[tier]

    def resolve_runtime_route(
        self,
        agent_name: str,
        *,
        severity: str | None = None,
        category: str | None = None,
        has_review_feedback: bool = False,
    ) -> RoutingDecision:
        """Select a model for an invocation, upgrading tier when complexity spikes.

        Escalation rules:
        - P1 severity or security/outage category on drafting/classification -> REASONING.
        - A prior quality-reviewer critique (retry iteration) -> REASONING.
        """
        base_tier = DEFAULT_AGENT_TIERS.get(agent_name, ModelTier.STANDARD)
        sev = (severity or "").upper()
        cat = (category or "").lower()

        if agent_name in {"triage_classifier_agent", "draft_writer_agent"}:
            if sev in _HIGH_RISK_SEVERITIES or cat in _HIGH_RISK_CATEGORIES:
                return RoutingDecision(
                    tier=ModelTier.REASONING,
                    model=self._models_by_tier[ModelTier.REASONING],
                    reason=(
                        f"escalated_high_risk(severity={sev or 'unknown'},"
                        f"category={cat or 'unknown'})"
                    ),
                    escalated=True,
                )
            if has_review_feedback:
                return RoutingDecision(
                    tier=ModelTier.REASONING,
                    model=self._models_by_tier[ModelTier.REASONING],
                    reason="escalated_after_reviewer_critique",
                    escalated=True,
                )

        return RoutingDecision(
            tier=base_tier,
            model=self._models_by_tier[base_tier],
            reason=f"default_agent_tier({base_tier.value})",
            escalated=False,
        )
