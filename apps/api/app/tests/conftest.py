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

from pathlib import Path

import pytest


@pytest.fixture
def anyio_backend() -> str:
    """The API runtime and declared dev dependencies support asyncio only."""

    return "asyncio"


@pytest.fixture
def lf_ceshi_database_path() -> Path:
    """Expose the private validation snapshot only where it is available."""

    path = Path(__file__).resolve().parents[2] / "data" / "lf_ceshi_analytics.db"
    if not path.is_file():
        pytest.skip("private LF_CESHI validation snapshot is not available in this environment")
    return path


@pytest.fixture(autouse=True)
def _hermetic_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "test")  # never build a real LLM generator in tests
    monkeypatch.setenv("PERSISTENCE_BACKEND", "memory")  # never touch data/app.db in tests
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    from app.core import config
    from app.core.config import FeatureFlags

    # Keep this future-proof: every typed runtime flag is default-off in the
    # hermetic suite, including newly added rollout boundaries.
    for field_name in FeatureFlags.model_fields:
        monkeypatch.setenv(f"FF_V2_{field_name.upper()}", "false")

    config.get_settings.cache_clear()
    yield
    config.get_settings.cache_clear()
