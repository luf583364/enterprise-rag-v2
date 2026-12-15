"""Startup warms only the live local model, without external data or model loading."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.domain.retrieval.evidence import EvidenceItem
from app.infrastructure.rerank.cross_encoder import CrossEncoderConfig, CrossEncoderReranker


@pytest.mark.parametrize("local", [True, False])
def test_preview_reuses_only_the_live_local_reranker(monkeypatch, tmp_path, local):
    from app.application.bootstrap import container as wiring
    from app.infrastructure.storage.file_store import FileStore
    from app.infrastructure.llm.model_runtime_scope import PurposeRerankProxy

    configured = wiring.get_app_config().model_copy(
        update={
            "retrieval": {"reranker": {"enabled": True, "shadow": False}},
        }
    )
    reranker = (
        CrossEncoderReranker(CrossEncoderConfig(model_path="unused"), scorer=lambda _: [])
        if local
        else PurposeRerankProxy()
    )
    monkeypatch.setattr(wiring, "get_app_config", lambda: configured)
    monkeypatch.setattr(wiring, "build_reranker", lambda *_: reranker)
    monkeypatch.setattr(wiring, "FileStore", lambda: FileStore(tmp_path / "raw"))
    container = wiring.Container()
    assert container.live_reranker is reranker
    assert container.local_retrieval_preview_reranker is (reranker if local else None)


@pytest.mark.parametrize("dotenv_exists", [False, True])
def test_original_api_entry_loads_local_secrets_without_overriding_deployment(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    dotenv_exists: bool,
) -> None:
    from app import main
    from app.infrastructure.secrets import EnvSecretProvider
    import uvicorn

    env_file = tmp_path / ".env"
    if dotenv_exists:
        env_file.write_text(
            "ROUTE_CONTINUATION_ENCRYPTION_KEY=synthetic-file-key\n", encoding="utf-8"
        )
    monkeypatch.setattr(main, "__file__", str(tmp_path / "apps/api/app/main.py"))
    monkeypatch.setattr(
        main, "get_settings", lambda: SimpleNamespace(api_host="127.0.0.1", api_port=5100)
    )
    monkeypatch.setattr("sys.argv", ["app.main", "--no-reload"])
    monkeypatch.setenv("ROUTE_CONTINUATION_ENCRYPTION_KEY", "synthetic-deployment-key")
    calls = []

    def run(app, **kwargs):
        calls.append((app, kwargs))
        # Exercise Uvicorn's existing dotenv loader; do not bind a port or build a Container.
        uvicorn.Config(app, **kwargs)
        assert (
            EnvSecretProvider().get("ROUTE_CONTINUATION_ENCRYPTION_KEY")
            == "synthetic-deployment-key"
        )
        monkeypatch.delenv("ROUTE_CONTINUATION_ENCRYPTION_KEY")
        uvicorn.Config(app, **kwargs)
        assert EnvSecretProvider().get("ROUTE_CONTINUATION_ENCRYPTION_KEY") == (
            "synthetic-file-key" if dotenv_exists else None
        )

    monkeypatch.setattr(uvicorn, "run", run)
    main.main()
    assert calls == [
        (
            "app.main:app",
            {
                "host": "127.0.0.1",
                "port": 5100,
                "reload": False,
                "env_file": str(env_file) if dotenv_exists else None,
            },
        )
    ]


def _items() -> list[EvidenceItem]:
    return [
        EvidenceItem(text=text, source_type="chunk", kb_id="kb-test", file_id="file-test")
        for text in ("first", "second")
    ]


@pytest.mark.parametrize("start_workers", [False, True])
def test_lifespan_loads_and_warms_live_reranker_before_first_request(
    monkeypatch: pytest.MonkeyPatch, start_workers: bool
) -> None:
    from app import main

    events: list[str] = []
    reranker = CrossEncoderReranker(CrossEncoderConfig(model_path="unused-local-model"))

    def score(pairs, *, timeout):
        events.append("warmup" if pairs == [("warmup", "warmup")] else "request")
        return list(range(len(pairs)))

    monkeypatch.setattr(reranker._worker, "score", score)
    monkeypatch.setattr(reranker._worker, "close", lambda: events.append("close"))
    monkeypatch.setattr(main, "get_container", lambda: SimpleNamespace(live_reranker=reranker))
    app = main.create_app(start_background_workers=start_workers)
    assert events == []

    async def run():
        async with app.router.lifespan_context(app):
            assert events == ["warmup"]
            reranker.warmup()
            result = reranker.rerank("question", _items())
            assert [item.text for item in result] == ["second", "first"]
            assert events == ["warmup", "request"]
        assert events == ["warmup", "request", "close"]

    asyncio.run(run())


@pytest.mark.parametrize("failure_stage", ["load", "predict"])
def test_failed_startup_warmup_is_isolated_and_never_retried_by_requests(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, failure_stage: str
) -> None:
    from app import main

    monkeypatch.setattr(main, "setup_logging", lambda: None)
    events: list[str] = []
    reranker = CrossEncoderReranker(CrossEncoderConfig(model_path="unused-local-model"))

    def score(_pairs, *, timeout):
        events.append("load")
        if failure_stage == "load":
            raise RuntimeError("synthetic model load failure")
        events.append("predict")
        raise RuntimeError("synthetic first inference failure")

    monkeypatch.setattr(reranker._worker, "score", score)
    monkeypatch.setattr(main, "get_container", lambda: SimpleNamespace(live_reranker=reranker))
    app = main.create_app()

    async def run():
        async with app.router.lifespan_context(app):
            items = _items()
            for _ in range(3):
                reranker.warmup()
                assert reranker.rerank("question", items) is items
                assert reranker.rerank_candidates("question", items) is items

    asyncio.run(run())
    assert events == (["load"] if failure_stage == "load" else ["load", "predict"])
    assert "keeping original order until restart" in caplog.text
    assert sum("warmup failed" in record.message for record in caplog.records) == 1


@pytest.mark.parametrize(("enabled", "shadow"), [(False, False), (True, True)])
def test_disabled_or_shadow_reranker_is_not_loaded_by_api_startup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, enabled: bool, shadow: bool
) -> None:
    from app import main
    from app.application.bootstrap import container as wiring
    from app.infrastructure.rerank.factory import build_reranker
    from app.infrastructure.storage.file_store import FileStore

    app_config = wiring.get_app_config().model_copy(
        update={
            "retrieval": {
                "reranker": {"enabled": enabled, "shadow": shadow, "model_path": str(tmp_path)}
            }
        }
    )
    monkeypatch.setattr(wiring, "get_app_config", lambda: app_config)
    monkeypatch.setattr(wiring, "FileStore", lambda: FileStore(tmp_path / "raw"))
    # Exercise real enabled/shadow selection; every other provider stays in test mode.
    monkeypatch.setattr(
        wiring,
        "build_reranker",
        lambda settings, config: build_reranker(
            settings.model_copy(update={"app_env": "dev"}), config
        ),
    )

    def forbidden_score(*_args, **_kwargs):
        pytest.fail("disabled/shadow model must stay unloaded")

    monkeypatch.setattr(wiring.CrossEncoderReranker, "_score", forbidden_score)
    container = wiring.Container()
    assert (container.reranker is not None) is enabled
    assert container.live_reranker is None
    assert container.local_retrieval_preview_reranker is None
    monkeypatch.setattr(main, "get_container", lambda: container)
    app = main.create_app()

    async def run():
        async with app.router.lifespan_context(app):
            pass

    asyncio.run(run())


def test_lifespan_honors_container_dependency_override(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import main

    def forbidden_container():
        pytest.fail("dependency override must prevent constructing the default container")

    monkeypatch.setattr(main, "get_container", forbidden_container)
    app = main.create_app()
    app.dependency_overrides[forbidden_container] = lambda: SimpleNamespace(live_reranker=None)

    async def run():
        async with app.router.lifespan_context(app):
            pass

    asyncio.run(run())


def test_network_modes_keep_the_configured_local_reranker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.app_config import AppConfig
    from app.core.config import Settings
    from app.infrastructure.rerank.factory import build_reranker

    monkeypatch.setenv("FF_V2_NETWORK_MODES_V1", "true")
    settings = Settings(_env_file=None, app_env="dev")
    config = AppConfig(
        retrieval={"reranker": {"enabled": True, "shadow": False, "model_path": str(tmp_path)}}
    )
    assert isinstance(build_reranker(settings, config), CrossEncoderReranker)
