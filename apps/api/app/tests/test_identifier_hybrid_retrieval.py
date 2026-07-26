from __future__ import annotations

from pathlib import Path

import yaml

from app.application.retrieval_service import RetrievalService
from app.core.config import FeatureFlags
from app.domain.retrieval.identifiers import extract_identifiers
from app.domain.retrieval.planner import RetrievalPlanner
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore
from app.tests._configuration_surface_fixtures import local_application_config


class _MisleadingEmbedder:
    """Ranks the generic chunk above the exact identifier unless hybrid is on."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[0.0, 1.0] if "GQ3522" in text else [1.0, 0.0] for text in texts]

    def embed_query(self, text: str) -> list[float]:
        del text
        return [1.0, 0.0]


class _ReverseReranker:
    def rerank(self, query, items):
        del query
        return list(reversed(items))


def _planner(*, enabled: bool) -> RetrievalPlanner:
    store = InMemoryVectorStore(_MisleadingEmbedder())
    store.upsert(
        "kb_default",
        [
            VectorRecord(
                id="generic",
                text="碳纤维项目 T800 产能与生产路线",
                metadata={"kb_id": "pdf", "file_id": "generic-file", "enabled": True},
            ),
            VectorRecord(
                id="exact",
                text="GQ3522 拉伸强度 3500~<4500 MPa，拉伸弹性模量 220~<260 GPa",
                metadata={"kb_id": "pdf", "file_id": "standard-file", "enabled": True},
            ),
        ],
    )
    return RetrievalPlanner(
        InMemoryTableFactRepository(),
        store,
        collection="kb_default",
        identifier_hybrid_enabled=enabled,
    )


def test_generic_identifier_extraction_is_not_bound_to_one_product() -> None:
    assert extract_identifiers("查询GQ3522的性能指标") == ("GQ3522",)
    assert "T800" in extract_identifiers("T800 12K 的技术参数")
    assert "GBT267522020" in extract_identifiers("GB/T 26752-2020 标准")


def test_enabled_identifier_hybrid_outranks_semantic_neighbour() -> None:
    query = "聚丙烯腈基碳纤维GQ3522的性能指标"

    disabled = _planner(enabled=False).plan(query, "pdf", top_k=1)
    enabled = _planner(enabled=True).plan(query, "pdf", top_k=1)

    assert disabled.items[0].file_id == "generic-file"
    assert enabled.items[0].file_id == "standard-file"


def test_identifier_constraint_survives_provider_reranking() -> None:
    query = "聚丙烯腈基碳纤维GQ3522的性能指标"
    service = RetrievalService(
        _planner(enabled=True),
        reranker=_ReverseReranker(),
        identifier_hybrid_enabled=True,
    )

    pack = service.retrieve(query, "pdf", top_k=2)

    assert pack.items[0].file_id == "standard-file"


def test_identifier_hybrid_flag_defaults_off_and_local_profile_enables_it(monkeypatch) -> None:
    monkeypatch.delenv("FF_V2_IDENTIFIER_HYBRID_RETRIEVAL", raising=False)
    assert FeatureFlags(_env_file=None).identifier_hybrid_retrieval is False

    monkeypatch.setenv("FF_V2_IDENTIFIER_HYBRID_RETRIEVAL", "true")
    assert FeatureFlags(_env_file=None).identifier_hybrid_retrieval is True

    root = Path(__file__).resolve().parents[4]
    local = local_application_config(root)
    example = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )
    assert example["feature_flags"]["identifier_hybrid_retrieval"] is False
    if local is not None:
        assert local["feature_flags"]["identifier_hybrid_retrieval"] is True
