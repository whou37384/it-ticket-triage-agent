"""Structured JSON logging with secret redaction and OpenTelemetry tracing."""

from __future__ import annotations

import json
import logging
import re
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
)

from app.config import Settings

session_id_var: ContextVar[str | None] = ContextVar("session_id", default=None)
user_id_var: ContextVar[str | None] = ContextVar("user_id", default=None)
ticket_id_var: ContextVar[str | None] = ContextVar("ticket_id", default=None)

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"AIza[0-9A-Za-z\-_]{20,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"sk-[0-9A-Za-z]{20,}"), "[REDACTED_TOKEN]"),
    (re.compile(r"Bearer\s+[0-9A-Za-z\-._~+/]+=*", re.IGNORECASE), "Bearer [REDACTED]"),
    (
        re.compile(r"(password|passwd|secret|api[_-]?key)\s*[:=]\s*\S+", re.IGNORECASE),
        r"\1=[REDACTED]",
    ),
    (re.compile(r"\b(?:\d[ -]*?){13,16}\b"), "[REDACTED_NUMBER]"),
)

_tracing_configured = False


def redact_secrets(text: str) -> str:
    """Mask common credential and sensitive numeric patterns in free text."""
    redacted = text
    for pattern, replacement in _SECRET_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


class JsonLogFormatter(logging.Formatter):
    """Emit structured JSON log records enriched with trace and request context."""

    def format(self, record: logging.LogRecord) -> str:
        span = trace.get_current_span()
        span_ctx = span.get_span_context() if span else None
        trace_id = format(span_ctx.trace_id, "032x") if span_ctx and span_ctx.is_valid else None
        span_id = format(span_ctx.span_id, "016x") if span_ctx and span_ctx.is_valid else None

        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_secrets(record.getMessage()),
        }
        if trace_id:
            payload["trace_id"] = trace_id
            payload["span_id"] = span_id
        if sid := session_id_var.get():
            payload["session_id"] = sid
        if uid := user_id_var.get():
            payload["user_id"] = uid
        if tid := ticket_id_var.get():
            payload["ticket_id"] = tid

        extra_fields = getattr(record, "extra_fields", None)
        if isinstance(extra_fields, dict):
            for key, value in extra_fields.items():
                payload[key] = redact_secrets(str(value)) if isinstance(value, str) else value

        if record.exc_info:
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def configure_logging(settings: Settings) -> None:
    """Configure root logger according to application settings."""
    root = logging.getLogger()
    root.setLevel(getattr(logging, settings.log_level.upper(), logging.INFO))
    root.handlers.clear()

    handler = logging.StreamHandler()
    if settings.log_format == "json":
        handler.setFormatter(JsonLogFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
    root.addHandler(handler)


def configure_tracing(settings: Settings) -> trace.Tracer:
    """Initialize OpenTelemetry tracing once per process and return the app tracer."""
    global _tracing_configured
    if not _tracing_configured:
        resource = Resource.create(
            {
                "service.name": settings.app_name,
                "service.version": settings.app_version,
                "deployment.environment": settings.app_env,
            }
        )
        provider = TracerProvider(resource=resource)
        if settings.otel_exporter == "console":
            provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
        elif settings.otel_exporter == "otlp" and settings.otel_exporter_otlp_endpoint:
            exporter = OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_endpoint)
            provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)
        _tracing_configured = True
    return trace.get_tracer(settings.app_name, settings.app_version)


def get_current_trace_id() -> str | None:
    """Return the active OpenTelemetry trace ID as a 32-char hex string, if valid."""
    span = trace.get_current_span()
    ctx = span.get_span_context() if span else None
    if ctx and ctx.is_valid:
        return format(ctx.trace_id, "032x")
    return None
