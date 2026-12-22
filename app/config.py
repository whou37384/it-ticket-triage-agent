"""Application configuration loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the IT Ticket Triage Agent."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = Field(default="it_ticket_triage_agent")
    app_version: str = Field(default="0.1.0")
    app_env: str = Field(default="development")

    # Model / provider (tiered strategic model routing)
    gemini_model: str = Field(default="gemini-2.5-flash")
    gemini_model_fast: str = Field(default="gemini-2.5-flash-lite")
    gemini_model_standard: str = Field(default="gemini-2.5-flash")
    gemini_model_reasoning: str = Field(default="gemini-2.5-pro")
    google_genai_use_vertexai: bool = Field(default=False)
    google_api_key: str | None = Field(default=None)
    google_cloud_project: str | None = Field(default=None)
    google_cloud_location: str = Field(default="us-central1")

    # Persistence & memory
    ticket_db_path: str = Field(default="data/tickets.db")
    session_backend: Literal["memory", "sqlite", "vertex"] = Field(default="memory")
    session_db_url: str = Field(default="sqlite+aiosqlite:///./data/sessions.db")
    memory_backend: Literal["memory", "vertex"] = Field(default="memory")
    agent_engine_id: str | None = Field(default=None)

    # Context & safety budgets
    max_kb_snippet_chars: int = Field(default=900, ge=200, le=5000)
    max_tool_output_chars: int = Field(default=4000, ge=500, le=20000)
    max_review_iterations: int = Field(default=2, ge=1, le=5)

    # Observability & Sensitive Data Protection (Cloud DLP)
    log_level: str = Field(default="INFO")
    log_format: Literal["json", "text"] = Field(default="json")
    otel_exporter: Literal["none", "console", "otlp"] = Field(default="none")
    otel_exporter_otlp_endpoint: str | None = Field(default=None)
    enable_cloud_dlp: bool = Field(default=False)
    dlp_info_types: list[str] = Field(
        default_factory=lambda: [
            "PERSON_NAME",
            "PHONE_NUMBER",
            "CREDIT_CARD_NUMBER",
            "US_SOCIAL_SECURITY_NUMBER",
            "IP_ADDRESS",
            "GCP_API_KEY",
            "AUTH_TOKEN",
        ]
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()


def reset_settings_cache() -> None:
    """Clear the cached settings (useful in tests)."""
    get_settings.cache_clear()
