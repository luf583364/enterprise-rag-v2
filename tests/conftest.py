"""Keep repository-level regression tests isolated from the live local profile."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_API_ROOT = Path(__file__).resolve().parents[1] / "apps" / "api"
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from app.core import config  # noqa: E402
from app.core.config import FeatureFlags  # noqa: E402


@pytest.fixture(autouse=True)
def _hermetic_runtime(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("PERSISTENCE_BACKEND", "memory")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    for field_name in FeatureFlags.model_fields:
        # The resource-authorization runtime selector is an enum, not a
        # Boolean rollout switch. Keep repository-level regressions hermetic
        # without feeding an invalid Boolean string into the typed contract.
        value = "legacy" if field_name == "resource_authorization_runtime_mode" else "false"
        monkeypatch.setenv(f"FF_V2_{field_name.upper()}", value)

    config.get_settings.cache_clear()
    yield
    config.get_settings.cache_clear()
