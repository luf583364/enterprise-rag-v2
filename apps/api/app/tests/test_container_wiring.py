"""P2 wrap-up: persistence-backend selection + V1 embedding env-name reuse."""

from pathlib import Path

from app.application.container import build_persistence_repos
from app.core.config import Settings
from app.domain.table_facts.models import ApprovedMapping, TableSchemaMappingCandidate
from app.domain.table_facts.registry import InMemoryMappingRegistry
from app.infrastructure.persistence.sqlite_repos import SqliteMappingRegistry


def test_persistence_defaults_to_memory():
    registry, review, repo = build_persistence_repos("memory", "")
    assert isinstance(registry, InMemoryMappingRegistry)


def test_persistence_sqlite_backend_is_durable(tmp_path: Path):
    url = f"sqlite:///{tmp_path / 'app.db'}"
    registry, _review, _repo = build_persistence_repos("sqlite", url)
    assert isinstance(registry, SqliteMappingRegistry)
    registry.save(
        ApprovedMapping(
            mapping_id="m1",
            parser_family="xlsx",
            signature_hash="s1",
            candidate=TableSchemaMappingCandidate(),
        )
    )
    # a fresh wiring on the same file (process restart) still sees the mapping
    registry2, _r2, _f2 = build_persistence_repos("sqlite", url)
    assert registry2.get("s1", "xlsx") is not None


def test_embedding_api_key_reuses_v1_env_name(monkeypatch):
    monkeypatch.setenv("EMBEDDING_API_KEY", "v1-key")
    settings = Settings(_env_file=None)
    assert settings.embedding_zhipu_api_key == "v1-key"


def test_local_embedding_path_reuses_v1_env_name(monkeypatch):
    monkeypatch.setenv("LOCAL_EMBEDDING_PATH", "/models/bge-small-zh-v1.5")
    settings = Settings(_env_file=None)
    assert settings.embedding_local_model_name == "/models/bge-small-zh-v1.5"
