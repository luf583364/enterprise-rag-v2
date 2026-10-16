"""Environment display follows the answer factory without credentials or I/O."""

from types import SimpleNamespace

import pytest

from app.core.app_config import AppConfig, load_app_config
from app.core.config import FeatureFlags
from app.infrastructure.llm.factory import (
    build_llm_generator,
    environment_model_configuration,
)


def settings(**flags):
    return SimpleNamespace(
        app_env="dev",
        flags=FeatureFlags(_env_file=None, **{"model_environment_sync_v1": True, **flags}),
    )


def config(**overrides):
    return AppConfig(
        llm={
            "provider_order": ["glm", "ollama"],
            "glm": {"api_key": "synthetic-private-key", "model": "glm-test"},
            "ollama": {"model": "local-test"},
            **overrides,
        }
    )


def test_projection_matches_answer_factory_and_hides_secret_endpoints():
    s, c = settings(), config()
    snapshot = environment_model_configuration(s, c)
    generator = build_llm_generator(s, c)
    assert snapshot.enabled and snapshot.runtime_mode == "compatibility"
    assert [(m.provider_key, m.model_id, m.role) for m in snapshot.models] == [
        ("glm", generator.legacy._primary._config.model, "primary"),
        ("ollama", generator.legacy._fallback._config.model, "fallback"),
    ]
    public = snapshot.model_dump_json()
    assert "synthetic-private-key" not in public
    assert "api_key" not in public and "base_url" not in public


@pytest.mark.parametrize(
    "llm",
    [
        {"glm": {"api_key": "   "}},
        {"provider_order": ["ollama"]},
    ],
)
def test_missing_primary_key_or_provider_does_not_invent_usable_models(llm):
    s, c = settings(), config(**llm)
    assert not environment_model_configuration(s, c).models
    assert build_llm_generator(s, c) is None


def test_fallback_defaults_and_runtime_modes_follow_existing_configuration():
    c = config(glm={"api_key": "synthetic-key"}, enable_fallback=False)
    snapshot = environment_model_configuration(settings(), c)
    generator = build_llm_generator(settings(), c)
    assert len(snapshot.models) == 1
    assert snapshot.models[0].model_id == generator.legacy._config.model
    assert (
        environment_model_configuration(
            settings(network_modes_v1=True),
            c,
        ).runtime_mode
        == "managed"
    )
    assert (
        environment_model_configuration(
            SimpleNamespace(app_env="test", flags=settings().flags),
            c,
        ).runtime_mode
        == "test"
    )


def test_disabled_sync_does_not_read_configuration_or_change_generator():
    disabled = settings(model_environment_sync_v1=False)
    assert not environment_model_configuration(disabled, None).enabled
    assert build_llm_generator(disabled, config()).legacy._primary._config.model == "glm-test"


def test_environment_reload_updates_projection_without_importing_credentials(tmp_path, monkeypatch):
    from app.core import app_config

    env = tmp_path / "test.env"
    yaml = tmp_path / "config.yaml"
    monkeypatch.setattr(app_config, "_DOTENV", env)
    monkeypatch.delenv("SYNTHETIC_MODEL_KEY", raising=False)
    monkeypatch.delenv("SYNTHETIC_MODEL_ID", raising=False)
    yaml.write_text(
        "llm:\n  provider_order: [glm]\n  glm:\n    api_key: ${SYNTHETIC_MODEL_KEY}\n    model: ${SYNTHETIC_MODEL_ID}\n"
    )
    for model in ("model-before-restart", "model-after-restart"):
        env.write_text(f"SYNTHETIC_MODEL_KEY=synthetic-only\nSYNTHETIC_MODEL_ID={model}\n")
        snapshot = environment_model_configuration(settings(), load_app_config(yaml))
        assert snapshot.models[0].model_id == model
        assert "synthetic-only" not in snapshot.model_dump_json()
