"""Purpose requirements for the controlled publication and selection paths."""

from pathlib import Path
from typing import Literal

from app.core.app_config import AppConfig
from app.core.config import Settings
from app.domain.model_access.contracts import PurposeId


SPECIALIZED_PURPOSES: frozenset[PurposeId] = frozenset(
    {"embedding", "ocr", "document_rerank", "document_topics"}
)


def required_model_purposes(
    settings: Settings,
    app_config: AppConfig,
    *,
    operation: Literal["chat", "publication"],
) -> tuple[PurposeId, ...]:
    """Describe enabled entry points after controlled model selection is used.

    Management/network switches govern access separately. Legacy keys, provider
    order and test-environment shortcuts do not define a published dependency.
    This reports possible calls, not permission to send any request's sources.
    Closed publication gates must not hide a real dependency from this result.
    """
    if operation not in {"chat", "publication"}:
        raise ValueError("unsupported model purpose operation")
    flags = settings.flags
    # Controlled factories always construct these ports. In particular, the
    # VectorStore receives an embedding proxy even without semantic routing or
    # Document Primary; ordinary document retrieval can still embed its query.
    purposes: set[PurposeId] = {"answer", "question_decompose", "query_rewrite", "embedding"}
    if flags.query_understanding_brain_v1:
        purposes.add("query_understanding")
    if flags.knowledge_semantic_analysis_v1:
        purposes.add("knowledge_analysis")
    if flags.chat_attachment_full_text_analysis_v1:
        purposes.add("attachment_analysis")
    reranker = app_config.retrieval.get("reranker")
    local_reranker_path = (
        str(reranker.get("model_path") or "").strip() if isinstance(reranker, dict) else ""
    )
    if (
        isinstance(reranker, dict)
        and reranker.get("enabled", False)
        and not reranker.get("shadow", True)
        and not (local_reranker_path and Path(local_reranker_path).exists())
    ):
        purposes.add("document_rerank")

    if operation == "publication":
        # The existing compatibility workspace endpoint has a controlled
        # fallback regardless of legacy workspace/LLM configuration values.
        purposes.add("workspace_intent")
        if flags.conversation_title_generation_v1:
            purposes.add("conversation_title")
        if flags.knowledge_base_release_pipeline and flags.knowledge_base_profile_autodraft:
            purposes.add("knowledge_base_profile")
            if flags.kb_document_topics_v1:
                purposes.add("document_topics")
        if flags.table_facts or flags.knowledge_base_release_pipeline or flags.chat_attachments_v1:
            # OCR is selected on actual media, not every upload. Its published
            # proxy does not use the legacy provider/GLM-OCR enable switch.
            purposes.add("ocr")
    return tuple(sorted(purposes))


def required_model_publication_purposes(
    settings: Settings,
    app_config: AppConfig,
) -> tuple[PurposeId, ...]:
    """Return the text purposes that must be ready before a release is published.

    Specialized models have independent readiness work. Semantic knowledge-base
    routing cannot publish without an embedding binding; OCR and reranking keep
    their own runtime gates. Configured bindings are always fully validated.
    """
    return tuple(
        purpose
        for purpose in required_model_purposes(settings, app_config, operation="publication")
        if purpose not in SPECIALIZED_PURPOSES
        or (purpose == "embedding" and settings.flags.knowledge_base_semantic_routing_v1)
    )
