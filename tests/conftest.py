"""Shared pytest fixtures using isolated temporary SQLite databases."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from app.config import reset_settings_cache
from app.data.store import TicketStore
from app.dlp import reset_dlp_redactor_cache
from app.tools import set_store_for_tests


@pytest.fixture()
def isolated_store(tmp_path: Path) -> Iterator[TicketStore]:
    """Provide a fresh seeded TicketStore for each test."""
    store = TicketStore(str(tmp_path / "test_tickets.db"))
    set_store_for_tests(store)
    reset_settings_cache()
    reset_dlp_redactor_cache()
    try:
        yield store
    finally:
        set_store_for_tests(None)
        reset_settings_cache()
        reset_dlp_redactor_cache()
