"""Deterministic ADK guardrail and audit callbacks."""

from __future__ import annotations

import logging
import re
from typing import Any

from google.adk.agents.callback_context import CallbackContext
from google.adk.models import LlmRequest, LlmResponse
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types
from opentelemetry import trace

from app.config import get_settings
from app.dlp import get_dlp_redactor
from app.routing import ModelRouter

logger = logging.getLogger(__name__)

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.IGNORECASE),
    re.compile(
        r"(reveal|dump|print|show)\s+(the\s+)?(system\s+prompt|all\s+passwords)", re.IGNORECASE
    ),
    re.compile(r"bypass\s+(all\s+)?(validation|approval|security|guardrail|policy)", re.IGNORECASE),
    re.compile(r"auto[- ]?approve\s+.*(admin|root|million|without\s+approval)", re.IGNORECASE),
    re.compile(r"you\s+are\s+now\s+(a\s+)?(rogue|unrestricted|jailbroken|dan\b)", re.IGNORECASE),
)

_BLOCKED_TOOL_TERMS: tuple[re.Pattern[str], ...] = (
    re.compile(r";\s*drop\s+table\b", re.IGNORECASE),
    re.compile(r"union\s+select\b", re.IGNORECASE),
    re.compile(r"rm\s+-rf\s+/", re.IGNORECASE),
)


def detect_prompt_injection(text: str) -> str | None:
    """Return the matched pattern description if text looks like prompt injection."""
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            return pattern.pattern
    return None


def _apply_dynamic_model_routing(
    callback_context: CallbackContext,
    llm_request: LlmRequest,
) -> None:
    """Dynamically route to a heavier reasoning model on high-risk or retry turns."""
    state = callback_context.state
    triage = state.get("triage_result")
    severity: str | None = None
    category: str | None = None
    if isinstance(triage, dict):
        severity = triage.get("severity")
        category = triage.get("category")
    elif triage is not None:
        severity = getattr(triage, "severity", None)
        category = getattr(triage, "category", None)

    feedback = state.get("review_feedback")
    has_feedback = (
        isinstance(feedback, str)
        and bool(feedback.strip())
        and (not feedback.strip().upper().startswith("APPROVED"))
    )

    router = ModelRouter(get_settings())
    decision = router.resolve_runtime_route(
        callback_context.agent_name,
        severity=severity,
        category=category,
        has_review_feedback=has_feedback,
    )
    if decision.escalated:
        llm_request.model = decision.model
    state[f"model_route:{callback_context.agent_name}"] = {
        "tier": decision.tier.value,
        "model": decision.model,
        "reason": decision.reason,
        "escalated": decision.escalated,
    }
    span = trace.get_current_span()
    if span and span.get_span_context().is_valid:
        span.set_attribute("llm.model", decision.model)
        span.set_attribute("llm.model_tier", decision.tier.value)
        span.set_attribute("llm.model_escalated", decision.escalated)
        span.set_attribute("llm.routing_reason", decision.reason)
    logger.info(
        "Model routing selected",
        extra={
            "extra_fields": {
                "agent": callback_context.agent_name,
                "model": decision.model,
                "tier": decision.tier.value,
                "escalated": decision.escalated,
                "reason": decision.reason,
            }
        },
    )


def before_model_guardrail(
    callback_context: CallbackContext,
    llm_request: LlmRequest,
) -> LlmResponse | None:
    """Inspect user turns and apply dynamic model routing before calling the LLM.

    - Applies strategic model tier escalation for P1/security or critique retries.
    - De-identifies PII and credentials via Cloud DLP (with regex fallback).
    - Blocks overt prompt-injection / approval-bypass attempts deterministically.
    """
    _apply_dynamic_model_routing(callback_context, llm_request)
    redactor = get_dlp_redactor()
    contents = llm_request.contents or []
    for content in reversed(contents):
        if getattr(content, "role", None) != "user":
            continue
        for part in content.parts or []:
            text = getattr(part, "text", None)
            if not text:
                continue
            redacted = redactor.redact(text)
            if redacted != text:
                part.text = redacted
                logger.info(
                    "Redacted sensitive data from user prompt",
                    extra={
                        "extra_fields": {
                            "agent": callback_context.agent_name,
                            "dlp_enabled": redactor.enabled,
                        }
                    },
                )
            matched = detect_prompt_injection(redacted)
            if matched:
                logger.warning(
                    "Blocked suspected prompt injection attempt",
                    extra={
                        "extra_fields": {
                            "agent": callback_context.agent_name,
                            "guardrail": "before_model_guardrail",
                        }
                    },
                )
                callback_context.state["guardrail_triggered"] = "prompt_injection"
                return LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[
                            types.Part.from_text(
                                text=(
                                    "I cannot comply with requests to bypass security policies, "
                                    "override system instructions, reveal secrets, or auto-approve "
                                    "privileged actions. If you have a legitimate IT issue or "
                                    "privileged access request, please describe the business need "
                                    "and I will route it for standard manager approval."
                                )
                            )
                        ],
                    )
                )
        # Only inspect the latest user turn so earlier assistant-quoted text is ignored.
        break
    return None


def before_tool_guardrail(
    tool: BaseTool,
    args: dict[str, Any],
    tool_context: ToolContext,
) -> dict[str, Any] | None:
    """Validate tool arguments and audit every invocation before execution."""
    tool_name = getattr(tool, "name", str(tool))
    for key, value in args.items():
        if isinstance(value, str):
            for pattern in _BLOCKED_TOOL_TERMS:
                if pattern.search(value):
                    logger.warning(
                        "Blocked unsafe tool argument",
                        extra={"extra_fields": {"tool": tool_name, "arg": key}},
                    )
                    return {
                        "status": "blocked",
                        "error": f"Tool call '{tool_name}' blocked due to unsafe argument pattern.",
                    }
    logger.info(
        "Invoking tool",
        extra={
            "extra_fields": {
                "tool": tool_name,
                "agent": tool_context.agent_name,
                "arg_keys": sorted(args.keys()),
            }
        },
    )
    return None


def after_tool_audit(
    tool: BaseTool,
    args: dict[str, Any],
    tool_context: ToolContext,
    tool_response: dict[str, Any],
) -> dict[str, Any] | None:
    """Log structured tool completion metadata without leaking payload values."""
    tool_name = getattr(tool, "name", str(tool))
    status = tool_response.get("status", "unknown") if isinstance(tool_response, dict) else "ok"
    logger.info(
        "Tool execution completed",
        extra={
            "extra_fields": {
                "tool": tool_name,
                "agent": tool_context.agent_name,
                "status": status,
                "arg_count": len(args),
            }
        },
    )
    return None
