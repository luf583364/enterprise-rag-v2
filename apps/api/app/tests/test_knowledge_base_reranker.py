from __future__ import annotations

import json
from urllib.error import HTTPError

import pytest

from app.application.knowledge_base.knowledge_base_reranker import (
    KnowledgeBaseRerankerError,
    StructuredKnowledgeBaseReranker,
)
from app.core.app_config import AppConfig
from app.core.config import Settings
from app.domain.knowledge_base.profile_routing import KnowledgeBaseProfileMatch
from app.domain.network_policy.errors import EgressPolicyDenied
from app.infrastructure.llm.factory import build_knowledge_base_rerank_generator
from app.infrastructure.llm.generator import GLMGenerator
from app.infrastructure.llm.model_runtime_scope import PurposeModelProxy


class _FakeGenerator:
    def __init__(self, payload: object) -> None:
        self.payload = payload
        self.calls: list[str] = []

    def generate(self, prompt: str, _evidence: object, **_kwargs: object) -> str:
        self.calls.append(prompt)
        return self.payload if isinstance(self.payload, str) else json.dumps(self.payload)


def test_reranker_preserves_policy_denial_without_provider_error_translation() -> None:
    denied = EgressPolicyDenied("egress_source_denied")

    class DeniedGenerator:
        def generate(self, *_args, **_kwargs):
            raise denied

    with pytest.raises(EgressPolicyDenied) as raised:
        StructuredKnowledgeBaseReranker(DeniedGenerator()).rerank(
            query="question",
            candidates=(_match("kb-a", 0.8), _match("kb-b", 0.7)),
            max_selected=2,
        )
    assert raised.value is denied


def test_reranker_rejects_entire_model_result_containing_an_unauthorized_kb() -> None:
    generator = _FakeGenerator(
        {
            "selections": [
                {
                    "kb_id": "kb-hidden",
                    "confidence": 0.99,
                    "matched_needs": ["付款"],
                    "reason_codes": ["SEMANTIC_PRIMARY"],
                }
            ]
        }
    )

    with pytest.raises(
        KnowledgeBaseRerankerError,
        match="MODEL_RESOURCE_SELECTION_OUT_OF_BOUNDS",
    ):
        StructuredKnowledgeBaseReranker(generator).rerank(
            query="采购款怎么付",
            candidates=(_match("kb-a", 0.8), _match("kb-b", 0.7)),
            max_selected=3,
        )


def test_reranker_strictly_rejects_unknown_json_fields() -> None:
    generator = _FakeGenerator(
        {
            "selections": [
                {
                    "kb_id": "kb-a",
                    "confidence": 0.9,
                    "matched_needs": [],
                    "reason_codes": ["SEMANTIC_PRIMARY"],
                    "backend_ref": "must-not-enter-contract",
                }
            ]
        }
    )

    with pytest.raises(
        KnowledgeBaseRerankerError,
        match="MODEL_RESOURCE_SELECTION_INVALID",
    ):
        StructuredKnowledgeBaseReranker(generator).rerank(
            query="采购款怎么付",
            candidates=(_match("kb-a", 0.8), _match("kb-b", 0.7)),
            max_selected=3,
        )


@pytest.mark.parametrize("array_field", ["matched_needs", "reason_codes"])
def test_reranker_declares_array_shape_and_rejects_scalar_provider_values(array_field):
    selection = {
        "kb_id": "kb-a",
        "confidence": 0.9,
        "matched_needs": ["付款"],
        "reason_codes": ["SEMANTIC_PRIMARY"],
    }
    selection[array_field] = selection[array_field][0]
    generator = _FakeGenerator({"selections": [selection]})
    with pytest.raises(KnowledgeBaseRerankerError, match="MODEL_RESOURCE_SELECTION_INVALID"):
        StructuredKnowledgeBaseReranker(generator).rerank(
            query="采购款怎么付",
            candidates=(_match("kb-a", 0.8), _match("kb-b", 0.7)),
            max_selected=3,
        )
    assert '"matched_needs":["匹配需求"]' in generator.calls[0]
    assert '"reason_codes":["SEMANTIC_PRIMARY"]' in generator.calls[0]


@pytest.mark.parametrize(
    "cause",
    [
        TimeoutError("private timeout text"),
        HTTPError("https://provider.invalid/private", 429, "private provider text", None, None),
    ],
)
def test_provider_failure_logs_only_operational_types_without_retry_or_private_text(caplog, cause):
    class FailingGenerator:
        calls = 0

        def generate(self, *args, **kwargs):
            self.calls += 1
            raise RuntimeError("private prompt or credential") from cause

    generator = FailingGenerator()
    with pytest.raises(KnowledgeBaseRerankerError, match="UNAVAILABLE"):
        StructuredKnowledgeBaseReranker(generator).rerank(
            query="private user query",
            candidates=(_match("kb-a", 0.8), _match("kb-b", 0.7)),
            max_selected=3,
        )
    assert generator.calls == 1
    assert type(cause).__name__ in caplog.text
    assert "private" not in caplog.text
    if isinstance(cause, HTTPError):
        assert "http_status=429" in caplog.text


def test_truncated_json_diagnostic_preserves_finish_reason_without_response_contents(caplog):
    class TruncatedGenerator:
        def generate(self, *args, usage_sink, **kwargs):
            usage_sink.update(finish_reason="length", completion_tokens=512)
            return '{"private data":'

    with pytest.raises(KnowledgeBaseRerankerError, match="INVALID"):
        StructuredKnowledgeBaseReranker(TruncatedGenerator()).rerank(
            query="private user query",
            candidates=(_match("kb-a", 0.8), _match("kb-b", 0.7)),
            max_selected=3,
        )
    assert "finish_reason=length" in caplog.text
    assert "completion_tokens=512" in caplog.text
    assert "private" not in caplog.text


@pytest.mark.parametrize(
    "reason_code",
    ["MODEL_INVENTED_REASON", "SEMANTIC_PROFILE_SINGLE"],
)
def test_reranker_rejects_unapproved_model_reason_codes_as_invalid(reason_code: str) -> None:
    generator = _FakeGenerator(
        {
            "selections": [
                {
                    "kb_id": "kb-a",
                    "confidence": 0.9,
                    "matched_needs": [],
                    "reason_codes": [reason_code],
                }
            ]
        }
    )

    with pytest.raises(
        KnowledgeBaseRerankerError,
        match="MODEL_RESOURCE_SELECTION_INVALID",
    ):
        StructuredKnowledgeBaseReranker(generator).rerank(
            query="采购款怎么付",
            candidates=(_match("kb-a", 0.8), _match("kb-b", 0.7)),
            max_selected=3,
        )


def test_zero_and_single_candidate_bypass_the_model() -> None:
    generator = _FakeGenerator("not json")
    reranker = StructuredKnowledgeBaseReranker(generator)

    assert reranker.rerank(query="采购款", candidates=(), max_selected=3) == ()
    selected = reranker.rerank(
        query="采购款",
        candidates=(_match("kb-a", 0.4),),
        max_selected=3,
    )

    assert tuple(item.kb_id for item in selected) == ("kb-a",)
    assert generator.calls == []


def test_multiple_candidates_use_one_structured_call_and_stable_confidence_order() -> None:
    generator = _FakeGenerator(
        {
            "selections": [
                {
                    "kb_id": "kb-b",
                    "confidence": 0.6,
                    "matched_needs": ["付款"],
                    "reason_codes": ["SEMANTIC_RELATED"],
                },
                {
                    "kb_id": "kb-a",
                    "confidence": 0.9,
                    "matched_needs": ["采购"],
                    "reason_codes": ["SEMANTIC_PRIMARY"],
                },
            ]
        }
    )
    reranker = StructuredKnowledgeBaseReranker(generator)

    selected = reranker.rerank(
        query="采购款怎么付",
        candidates=(_match("kb-a", 0.8), _match("kb-b", 0.7)),
        max_selected=3,
    )

    assert tuple(item.kb_id for item in selected) == ("kb-a", "kb-b")
    assert len(generator.calls) == 1
    assert "backend_ref" not in generator.calls[0]
    assert "collection" not in generator.calls[0]
    assert "SEMANTIC_PRIMARY, SEMANTIC_RELATED" in generator.calls[0]


def test_rerank_model_factory_is_dedicated_json_only_and_disabled_in_tests() -> None:
    config = AppConfig(
        llm={
            "provider_order": ["glm"],
            "glm": {
                "api_key": "test-only-key",
                "base_url": "https://example.invalid/api/paas/v4",
                "model": "answer-model",
                "rewrite_model": "rewrite-model",
                "timeout_seconds": 90,
                "retry_times": 4,
                "knowledge_base_rerank_model": "rerank-model",
                "knowledge_base_rerank_timeout_seconds": 17,
                "knowledge_base_rerank_retry_times": 0,
            },
        }
    )
    generator = build_knowledge_base_rerank_generator(
        Settings(app_env="dev", _env_file=None),
        config,
    )

    assert isinstance(generator, PurposeModelProxy)
    assert generator.purpose == "knowledge_base_rerank"
    generator = generator.legacy
    assert isinstance(generator, GLMGenerator)
    assert generator._config.model == "rerank-model"
    assert generator._config.timeout_seconds == 17
    assert generator._config.response_format == "json_object"
    assert generator._config.temperature == 0.0
    assert generator._config.retry_times == 0
    assert (
        build_knowledge_base_rerank_generator(
            Settings(app_env="test", _env_file=None),
            config,
        )
        is None
    )


def test_rerank_factory_uses_its_own_retry_setting_without_mutating_other_models() -> None:
    config = AppConfig(
        llm={
            "provider_order": ["glm"],
            "glm": {
                "api_key": "test-only-key",
                "model": "answer-model",
                "rewrite_model": "rewrite-model",
                "timeout_seconds": 90,
                "retry_times": 4,
                "knowledge_base_rerank_model": "rerank-model",
                "knowledge_base_rerank_timeout_seconds": 23,
                "knowledge_base_rerank_retry_times": 1,
            },
        }
    )
    before = config.model_copy(deep=True)
    generator = build_knowledge_base_rerank_generator(
        Settings(app_env="dev", _env_file=None), config
    )
    assert isinstance(generator, PurposeModelProxy)
    assert generator.purpose == "knowledge_base_rerank"
    generator = generator.legacy
    assert isinstance(generator, GLMGenerator)
    assert (
        generator._config.model,
        generator._config.timeout_seconds,
        generator._config.retry_times,
    ) == (
        "rerank-model",
        23,
        1,
    )
    assert config == before


def _match(kb_id: str, score: float) -> KnowledgeBaseProfileMatch:
    return KnowledgeBaseProfileMatch(
        kb_id=kb_id,
        profile_version_id=f"profile-{kb_id}",
        profile_hash="a" * 64,
        name=f"{kb_id} 画像",
        description="采购与付款制度",
        routing_terms=("采购",),
        business_domains=("供应链",),
        entity_types=("采购单",),
        similarity_score=score,
    )
