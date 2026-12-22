"""Context hygiene helpers for compact, bounded agent prompts."""

from __future__ import annotations

from app.observability import redact_secrets


def truncate_text(text: str, max_chars: int) -> str:
    """Truncate text cleanly at a character budget with an explicit marker."""
    if len(text) <= max_chars:
        return text
    suffix = " ... [truncated]"
    keep = max(0, max_chars - len(suffix))
    return text[:keep].rstrip() + suffix


def sanitize_and_bound(text: str, max_chars: int) -> str:
    """Redact potential credentials and bound length before inserting into context."""
    return truncate_text(redact_secrets(text), max_chars)
