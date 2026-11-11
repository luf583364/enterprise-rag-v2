"""Publication dependencies follow controlled entry points, not legacy secrets."""

import os

import pytest

from app.application.model_access.model_purpose_requirements import (
    required_model_publication_purposes,
    required_model_purposes,
)
from app.core.app_config import AppConfig
from app.core.config import FeatureFlags, Settings


@pytest.fixture
def settings_for(monkeypatch):
    for key in os.environ:
        if key.startswith("FF_V2_"):
            monkeypatch.delenv(key)
    defaults = FeatureFlags(_env_file=None).model_dump()

    def build(**flags):
        selected = FeatureFlags(_env_file=None, **(defaults | flags))
        # Settings.flags is a property which rereads FeatureFlags; explicit
        # environment values also prevent inheriting the developer's .env.
        for name, value in selected.model_dump().items():
            monkeypatch.setenv("FF_V2_" + name.upper(), str(value))
        return Settings(_env_file=None)

    return build


CHAT_BASE = {"answer", "question_decompose", "query_rewrite", "embedding"}


def test_minimal_chat_keeps_real_embedding_port_but_no_independent_operations(settings_for):
    assert set(required_model_purposes(settings_for(), AppConfig(), operation="chat")) == CHAT_BASE
    assert set(required_model_purposes(settings_for(), AppConfig(), operation="publication")) == (
        CHAT_BASE | {"workspace_intent"}
    )


def test_publication_can_stage_text_models_before_specialized_models(settings_for):
    settings = settings_for(
        knowledge_base_release_pipeline=True,
        chat_attachments_v1=True,
    )
    config = AppConfig(
        retrieval={"reranker": {"enabled": True, "shadow": False}},
    )
    full = set(required_model_purposes(settings, config, operation="publication"))
    required = set(required_model_publication_purposes(settings, config))
    assert {"embedding", "ocr", "document_rerank"} <= full
    assert not ({"embedding", "ocr", "document_rerank"} & required)
    assert {"answer", "question_decompose", "query_rewrite", "workspace_intent"} <= required


def test_semantic_routing_requires_embedding_for_publication(settings_for):
    settings = settings_for(knowledge_base_semantic_routing_v1=True)

    assert "embedding" in required_model_publication_purposes(settings, AppConfig())


@pytest.mark.parametrize("network", [False, True])
@pytest.mark.parametrize("management", [False, True])
def test_rollout_switches_do_not_remove_requirements(settings_for, network, management):
    settings = settings_for(network_modes_v1=network, model_access_v1=management)
    for environment in ("dev", "test"):
        settings = settings.model_copy(update={"app_env": environment})
        for llm in ({}, {"provider_order": ["ollama"]}, {"provider_order": ["glm"]}):
            assert set(required_model_purposes(settings, AppConfig(llm=llm), operation="chat")) == (
                CHAT_BASE
            )


@pytest.mark.parametrize(
    "flags,purpose",
    [
        ({"query_understanding_brain_v1": True}, "query_understanding"),
        (
            {
                "knowledge_semantic_analysis_v1": True,
                "document_rag_primary_v1": True,
                "analysis_directive_v1": True,
            },
            "knowledge_analysis",
        ),
        ({"chat_attachment_full_text_analysis_v1": True}, "attachment_analysis"),
    ],
)
def test_enabled_chat_features_add_only_their_actual_model_purpose(settings_for, flags, purpose):
    assert set(required_model_purposes(settings_for(**flags), AppConfig(), operation="chat")) == (
        CHAT_BASE | {purpose}
    )


def test_semantic_profile_routing_uses_embedding_without_chat_rerank(settings_for):
    purposes = set(
        required_model_purposes(
            settings_for(knowledge_base_semantic_routing_v1=True),
            AppConfig(),
            operation="chat",
        )
    )

    assert purposes == CHAT_BASE
    assert "knowledge_base_rerank" not in purposes


@pytest.mark.parametrize(
    "reranker,live",
    [
        (None, False),
        ({"enabled": False, "shadow": False}, False),
        ({"enabled": True}, False),
        ({"enabled": True, "shadow": True}, False),
        ({"enabled": True, "shadow": False, "model_path": "missing-local-model"}, True),
    ],
)
def test_document_rerank_requires_external_live_not_shadow_configuration(
    settings_for, reranker, live
):
    config = AppConfig(retrieval={"reranker": reranker})
    purposes = required_model_purposes(settings_for(), config, operation="chat")
    assert ("document_rerank" in purposes) is live


def test_existing_local_reranker_does_not_require_a_published_external_binding(
    settings_for, tmp_path
):
    config = AppConfig(
        retrieval={"reranker": {"enabled": True, "shadow": False, "model_path": str(tmp_path)}}
    )
    assert "document_rerank" not in required_model_purposes(
        settings_for(), config, operation="chat"
    )


def test_independent_enabled_entry_points_only_expand_publication(settings_for):
    settings = settings_for(
        conversation_title_generation_v1=True,
        knowledge_base_release_pipeline=True,
        knowledge_base_profile_autodraft=True,
        chat_attachments_v1=True,
    )
    config = AppConfig(workspace_routing={"enabled": False, "llm_fallback_enabled": False})
    assert set(required_model_purposes(settings, config, operation="chat")) == CHAT_BASE
    assert set(required_model_purposes(settings, config, operation="publication")) == (
        CHAT_BASE | {"workspace_intent", "conversation_title", "knowledge_base_profile", "ocr"}
    )


@pytest.mark.parametrize(
    "entry", ["table_facts", "knowledge_base_release_pipeline", "chat_attachments_v1"]
)
def test_any_real_file_processing_entry_requires_ocr_despite_closed_gate(settings_for, entry):
    settings = settings_for(**{entry: True}, glm_ocr_ingestion=False)
    assert "ocr" in required_model_purposes(settings, AppConfig(), operation="publication")
    assert "ocr" not in required_model_purposes(settings, AppConfig(), operation="chat")


def test_legacy_ocr_flag_alone_does_not_enable_a_file_processing_entry(settings_for):
    settings = settings_for(glm_ocr_ingestion=True)
    assert "ocr" not in required_model_purposes(settings, AppConfig(), operation="publication")


def test_targeted_retrieval_retains_embedding_without_adding_full_text_analysis(settings_for):
    settings = settings_for(chat_attachment_targeted_retrieval_v1=True)
    assert set(required_model_purposes(settings, AppConfig(), operation="chat")) == CHAT_BASE


def test_result_is_sorted_unique_and_does_not_mutate_input(settings_for):
    settings = settings_for(knowledge_base_semantic_routing_v1=True)
    config = AppConfig(
        embedding={"require_provider": True},
        retrieval={"reranker": {"enabled": True, "shadow": False}},
    )
    before = config.model_dump()
    result = required_model_purposes(settings, config, operation="publication")
    assert result == tuple(sorted(set(result)))
    assert config.model_dump() == before


def test_unknown_operation_is_rejected(settings_for):
    with pytest.raises(ValueError, match="unsupported model purpose operation"):
        required_model_purposes(settings_for(), AppConfig(), operation="upload")
