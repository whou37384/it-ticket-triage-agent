"""PII redaction backed by Google Cloud Sensitive Data Protection (DLP) API.

When ``ENABLE_CLOUD_DLP=TRUE`` and ``GOOGLE_CLOUD_PROJECT`` is configured, text is
de-identified via ``DlpServiceClient.deidentify_content`` before hitting LLMs or
persistent ticket storage. In local/offline environments (or if the DLP API call
fails), it falls back cleanly to deterministic regex scrubbing.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any

from opentelemetry import trace

from app.config import Settings, get_settings
from app.observability import redact_secrets

logger = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)

DEFAULT_DLP_INFO_TYPES: tuple[str, ...] = (
    "PERSON_NAME",
    "PHONE_NUMBER",
    "CREDIT_CARD_NUMBER",
    "US_SOCIAL_SECURITY_NUMBER",
    "IP_ADDRESS",
    "GCP_API_KEY",
    "AUTH_TOKEN",
)


class DlpRedactor:
    """Hybrid PII redactor using Cloud DLP API with regex fallback."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        client: Any | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._client = client
        self._info_types = tuple(self.settings.dlp_info_types) or DEFAULT_DLP_INFO_TYPES

    @property
    def enabled(self) -> bool:
        return bool(self.settings.enable_cloud_dlp and self.settings.google_cloud_project)

    def _get_client(self) -> Any:
        if self._client is None:
            from google.cloud import dlp_v2

            self._client = dlp_v2.DlpServiceClient()
        return self._client

    def redact(self, text: str) -> str:
        """De-identify generic PII and credentials from ``text``."""
        if not text:
            return text

        # Always run fast regex scrubbing first for common credential formats.
        scrubbed = redact_secrets(text)
        if not self.enabled:
            return scrubbed

        parent = f"projects/{self.settings.google_cloud_project}/locations/global"
        inspect_config = {
            "info_types": [{"name": name} for name in self._info_types],
            "min_likelihood": "LIKELY",
        }
        deidentify_config = {
            "info_type_transformations": {
                "transformations": [
                    {
                        "primitive_transformation": {
                            "replace_with_info_type_config": {},
                        }
                    }
                ]
            }
        }
        with tracer.start_as_current_span("security.cloud_dlp_deidentify") as span:
            span.set_attribute("dlp.info_type_count", len(self._info_types))
            try:
                response = self._get_client().deidentify_content(
                    request={
                        "parent": parent,
                        "inspect_config": inspect_config,
                        "deidentify_config": deidentify_config,
                        "item": {"value": scrubbed},
                    }
                )
                span.set_attribute("dlp.status", "ok")
                return str(response.item.value)
            except Exception:
                span.set_attribute("dlp.status", "fallback_regex")
                logger.warning(
                    "Cloud DLP deidentify_content failed; falling back to regex redaction",
                    exc_info=True,
                )
                return scrubbed


@lru_cache(maxsize=1)
def get_dlp_redactor() -> DlpRedactor:
    """Return the cached DlpRedactor instance."""
    return DlpRedactor(get_settings())


def reset_dlp_redactor_cache() -> None:
    """Clear the cached redactor (useful in tests)."""
    get_dlp_redactor.cache_clear()
