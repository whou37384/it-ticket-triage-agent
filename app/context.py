"""Context hygiene helpers for compact, bounded agent prompts."""

from __future__ import annotations

from app.dlp import get_dlp_redactor


def truncate_text(text: str, max_chars: int) -> str:
    """Truncate text cleanly at a character budget with an explicit marker."""
    if len(text) <= max_chars:
        return text
    suffix = " ... [truncated]"
    keep = max(0, max_chars - len(suffix))
    return text[:keep].rstrip() + suffix


def sanitize_and_bound(text: str, max_chars: int) -> str:
    """De-identify PII/credentials (Cloud DLP + regex) and bound context length."""
    return truncate_text(get_dlp_redactor().redact(text), max_chars)
