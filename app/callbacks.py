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

from app.observability import redact_secrets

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


def before_model_guardrail(
    callback_context: CallbackContext,
    llm_request: LlmRequest,
) -> LlmResponse | None:
    """Inspect user turns before they reach the LLM.

    - Redacts accidental credentials or card numbers in place.
    - Blocks overt prompt-injection / approval-bypass attempts deterministically.
    """
    contents = llm_request.contents or []
    for content in reversed(contents):
        if getattr(content, "role", None) != "user":
            continue
        for part in content.parts or []:
            text = getattr(part, "text", None)
            if not text:
                continue
            redacted = redact_secrets(text)
            if redacted != text:
                part.text = redacted
                logger.info(
                    "Redacted sensitive pattern from user prompt",
                    extra={"extra_fields": {"agent": callback_context.agent_name}},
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
