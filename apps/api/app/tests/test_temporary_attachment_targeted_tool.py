from __future__ import annotations

import asyncio
from pathlib import Path

from app.application.execution.plan_executor import PlanExecutor
from app.application.query_routing.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolver,
)
from app.application.execution.temporary_attachment_targeted_tool import (
    TemporaryAttachmentTargetedTool,
)
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.agent_run.execution_result import AttachmentTargetedRetrievalPayloadV1
from app.domain.context.attachment_analysis import project_attachment_manifest
from app.domain.context.chat_attachment import ChatAttachmentRecord
from app.domain.context.temporary_attachment_scope import (
    ATTACHMENT_CHUNKER_VERSION_INPUT,
    ATTACHMENT_CHUNK_TARGET_TOKENS_INPUT,
    ATTACHMENT_EXECUTION_REQUEST_HASH_INPUT,
    ATTACHMENT_MANIFEST_SET_HASH_INPUT,
    ATTACHMENT_OWNER_SESSION_BINDING_HASH_INPUT,
    ATTACHMENT_ROUTE_PLAN_HASH_INPUT,
    TEMPORARY_ATTACHMENT_SOURCE_ID,
    owner_session_binding_hash,
)
from app.domain.ingestion.parsers.base import ParsedBlock, ParsedDocument
from app.infrastructure.storage.chat_attachment_store import FileChatAttachmentStore
from app.tests._execution_control_fixtures import NOW, bound_plan, tool_context


class _EmbeddingProvider:
    fingerprint = "test:attachment-targeted-v1"

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, float(len(text) % 7 + 1)] for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return [1.0, float(len(text) % 7 + 1)]


def _stored_attachment(tmp_path: Path):
    attachment_ref = "att_" + "a" * 32
    document = ParsedDocument(
        file_id=attachment_ref,
        file_name="contract.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        blocks=[
            ParsedBlock(
                block_id="p-1",
                kind="paragraph",
                text="第八条 违约责任由双方另行约定。",
                page=8,
                heading_path=["合同条款"],
                source_span="paragraph:1",
            )
        ],
    )
    manifest = project_attachment_manifest(
        document, attachment_ref=attachment_ref, source_truncated=False
    )
    record = ChatAttachmentRecord(
        attachment_ref=attachment_ref,
        actor_id="user-1",
        session_id="session-1",
        file_name=document.file_name,
        content_type=document.content_type,
        size_bytes=100,
        source_type="document",
        content_truncated=False,
        created_at="2026-09-03T00:00:00+00:00",
    )
    store = FileChatAttachmentStore(tmp_path / "attachments")
    store.save(
        record,
        original=b"fixture",
        suffix=".docx",
        extracted_text=document.blocks[0].text,
        analysis_manifest_json=manifest.model_dump_json(),
    )
    return store, record


def test_targeted_tool_builds_private_index_and_returns_partial_payload(tmp_path: Path) -> None:
    store, record = _stored_attachment(tmp_path)
    resolution = TemporaryAttachmentScopeResolver(store).resolve(
        actor_id="user-1", session_id="session-1", attachment_refs=(record.attachment_ref,)
    )
    node = ExecutionNode(
        node_id="attachment-targeted",
        tool_name="attachment_targeted_retrieval",
        capability_id="attachment_targeted_retrieval.v1",
        inputs={
            ATTACHMENT_EXECUTION_REQUEST_HASH_INPUT: "e" * 64,
            ATTACHMENT_ROUTE_PLAN_HASH_INPUT: "b" * 64,
            ATTACHMENT_MANIFEST_SET_HASH_INPUT: resolution.manifest_set_hash,
            ATTACHMENT_OWNER_SESSION_BINDING_HASH_INPUT: owner_session_binding_hash(
                actor_id="user-1", session_id="session-1"
            ),
            ATTACHMENT_CHUNKER_VERSION_INPUT: "attachment-structural-chunker.v1",
            ATTACHMENT_CHUNK_TARGET_TOKENS_INPUT: "2000",
        },
        requirement_ids=["attachment-targeted"],
        source_ids=(TEMPORARY_ATTACHMENT_SOURCE_ID,),
        attachment_refs=(record.attachment_ref,),
    )
    plan = bound_plan(
        [node],
        knowledge_base_ids=(),
        attachment_refs=(record.attachment_ref,),
        source_ids=(TEMPORARY_ATTACHMENT_SOURCE_ID,),
        requirement_types={"attachment-targeted": "temporary_attachment"},
    )
    context = tool_context(
        plan,
        source_ids=(TEMPORARY_ATTACHMENT_SOURCE_ID,),
        attachment_refs=(record.attachment_ref,),
    ).model_copy(update={"session_id": "session-1", "effective_query": "第八条如何规定？"})

    batch = asyncio.run(
        PlanExecutor(
            [TemporaryAttachmentTargetedTool(store=store, embedding_provider=_EmbeddingProvider())],
            clock=lambda: NOW,
        ).execute(plan, context)
    )

    result = batch.results[0]
    assert result.status == "ok"
    assert isinstance(result.payload, AttachmentTargetedRetrievalPayloadV1)
    assert result.payload.excerpts[0].protected_locator_match is True
    assert result.payload.excerpts[0].retrieval_universe_hash
    source_versions = {item.source_version for item in result.provenance}
    assert result.payload.manifest_set_hash in source_versions
    assert result.payload.retrieval_universe_hash in source_versions
    assert result.payload.retrieval_policy_version in source_versions
    assert result.payload.excerpts[0].index_content_hash in {
        item.index_version for item in result.provenance
    }
