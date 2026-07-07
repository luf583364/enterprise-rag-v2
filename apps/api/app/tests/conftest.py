"""Suite-wide hermeticity guard.

The repo-root `.env` is developer runtime config — the live dev stack flips
feature flags and carries real model API keys there. Tests must not inherit
that state: "disabled by default" tests would fail the moment someone runs
the dev server, and any test building a fresh Container() could construct a
REAL network-calling LLM generator (app_env != "test").

Environment variables outrank the `.env` file in pydantic-settings
precedence, so pinning them here restores the documented defaults for every
test. Tests that need a flag on (or a specific key) already set it explicitly
via monkeypatch/dependency overrides — those still win because they run after
this autouse fixture inside the same test.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _hermetic_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "test")  # never build a real LLM generator in tests
    monkeypatch.setenv("PERSISTENCE_BACKEND", "memory")  # never touch data/app.db in tests
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    for flag in ("CHAT_API", "CONTEXT", "TABLE_FACTS", "DB", "OBSERVABILITY", "UI"):
        monkeypatch.setenv(f"FF_V2_{flag}", "false")

    from app.core import config

    config.get_settings.cache_clear()
    yield
    config.get_settings.cache_clear()
