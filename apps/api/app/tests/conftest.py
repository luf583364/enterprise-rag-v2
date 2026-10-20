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
from tempfile import TemporaryDirectory

import pytest


def pytest_configure(config):
    """Isolate configuration before collection imports application modules."""
    # Pytest creates basetemp itself, but clean nested runs need its parent.
    if config.option.basetemp:
        Path(config.option.basetemp).expanduser().parent.mkdir(parents=True, exist_ok=True)
    from app.core import app_config, config as runtime_config

    directory = TemporaryDirectory(prefix="enterprise-rag-test-runtime-")
    root = Path(directory.name)
    environment = root / "test.env"
    environment.write_text("", encoding="utf-8")
    application = root / "application.test.yaml"
    application.write_text("{}\n", encoding="utf-8")
    patch = pytest.MonkeyPatch()
    patch.setitem(runtime_config.Settings.model_config, "env_file", environment)
    patch.setitem(runtime_config.FeatureFlags.model_config, "env_file", environment)
    patch.setattr(app_config, "_DOTENV", environment)
    patch.setattr(app_config, "_LOCAL_CONFIG", application)
    patch.setenv("V2_CONFIG_FILE", str(application))
    patch.setenv("APP_ENV", "test")
    patch.setenv("PERSISTENCE_BACKEND", "memory")
    patch.setenv("DATABASE_URL", "sqlite:///:memory:")
    for name in runtime_config.FeatureFlags.model_fields:
        patch.setenv(
            f"FF_V2_{name.upper()}",
            "legacy" if name == "resource_authorization_runtime_mode" else "false",
        )
    config._hermetic_configuration = (patch, directory, application)
    runtime_config.get_settings.cache_clear()
    app_config.get_app_config.cache_clear()


def pytest_unconfigure(config):
    state = getattr(config, "_hermetic_configuration", None)
    if state is not None:
        from app.core.app_config import get_app_config
        from app.core.config import get_settings
        from app.tests._configuration_surface_fixtures import cleanup_configuration_surfaces

        patch, directory, _ = state
        get_settings.cache_clear()
        get_app_config.cache_clear()
        cleanup_configuration_surfaces()
        patch.undo()
        directory.cleanup()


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
def _hermetic_env(monkeypatch: pytest.MonkeyPatch, request):
    monkeypatch.setenv("APP_ENV", "test")  # never build a real LLM generator in tests
    monkeypatch.setenv("PERSISTENCE_BACKEND", "memory")  # never touch data/app.db in tests
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    from app.core import config
    from app.core.config import FeatureFlags
    from app.core.app_config import get_app_config

    monkeypatch.setenv("V2_CONFIG_FILE", str(request.config._hermetic_configuration[2]))

    # Keep this future-proof: every typed runtime flag is default-off in the
    # hermetic suite, including newly added rollout boundaries.
    for field_name in FeatureFlags.model_fields:
        # The Batch 5 selector is an enum, not a Boolean rollout switch.
        # A deterministic legacy value keeps the full suite independent from
        # the developer's real `.env=shadow` profile; focused shadow/enforce
        # tests must override it explicitly.
        value = "legacy" if field_name == "resource_authorization_runtime_mode" else "false"
        monkeypatch.setenv(f"FF_V2_{field_name.upper()}", value)

    config.get_settings.cache_clear()
    get_app_config.cache_clear()
    from app.api.authorization_reviews import _access_review_service
    from app.api.effective_access_explain import _effective_access_explain_service

    _access_review_service.cache_clear()
    _effective_access_explain_service.cache_clear()
    yield
    _access_review_service.cache_clear()
    _effective_access_explain_service.cache_clear()
    config.get_settings.cache_clear()
    get_app_config.cache_clear()
