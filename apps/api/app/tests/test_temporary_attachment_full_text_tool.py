from __future__ import annotations

import asyncio
from pathlib import Path

from app.application.execution.plan_executor import PlanExecutor
from app.application.execution.temporary_attachment_full_text_tool import (
    TEMPORARY_ATTACHMENT_SOURCE_ID,
    TemporaryAttachmentFullTextTool,
)
from app.application.query_routing.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolver,
)
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.agent_run.execution_result import AttachmentChunkFactsPayloadV1
from app.domain.context.attachment_analysis import project_attachment_manifest
from app.domain.context.chat_attachment import ChatAttachmentRecord
from app.domain.context.temporary_attachment_scope import (
    ATTACHMENT_CHUNKER_VERSION_INPUT,
    ATTACHMENT_CHUNK_TARGET_TOKENS_INPUT,
    ATTACHMENT_EXECUTION_REQUEST_HASH_INPUT,
    ATTACHMENT_MANIFEST_SET_HASH_INPUT,
    ATTACHMENT_OWNER_SESSION_BINDING_HASH_INPUT,
    ATTACHMENT_ROUTE_PLAN_HASH_INPUT,
    owner_session_binding_hash,
)
from app.domain.ingestion.parsers.base import ParsedBlock, ParsedDocument
from app.infrastructure.storage.chat_attachment_store import FileChatAttachmentStore
from app.tests._execution_control_fixtures import NOW, bound_plan, tool_context


def _stored_attachment(tmp_path: Path, *, text: str):
    attachment_ref = "att_" + "a" * 32
    document = ParsedDocument(
        file_id=attachment_ref,
        file_name="large.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        blocks=[
            ParsedBlock(
                block_id="paragraph-1",
                kind="paragraph",
                text=text,
                page=3,
                heading_path=["核心结论"],
                source_span="paragraph:1",
            )
        ],
    )
    manifest = project_attachment_manifest(
        document,
        attachment_ref=attachment_ref,
        source_truncated=False,
    )
    record = ChatAttachmentRecord(
        attachment_ref=attachment_ref,
        actor_id="user-1",
        session_id="session-1",
        file_name=document.file_name,
        content_type=document.content_type,
        size_bytes=len(text.encode("utf-8")),
        source_type="document",
        content_truncated=False,
        created_at="2026-09-02T00:00:00+00:00",
    )
    store = FileChatAttachmentStore(tmp_path / "attachments")
    store.save(
        record,
        original=b"fixture",
        suffix=".docx",
        extracted_text=text,
        analysis_manifest_json=manifest.model_dump_json(),
    )
    return store, record


def _plan_and_context(
    store,
    record,
    *,
    manifest_set_hash: str,
    session_id="session-1",
    chunk_target_tokens: int = 2_000,
):
    node = ExecutionNode(
        node_id="attachment-analysis",
        tool_name="attachment_full_text_analysis",
        capability_id="attachment_full_text_analysis.v1",
        inputs={
            ATTACHMENT_EXECUTION_REQUEST_HASH_INPUT: "e" * 64,
            ATTACHMENT_ROUTE_PLAN_HASH_INPUT: "b" * 64,
            ATTACHMENT_MANIFEST_SET_HASH_INPUT: manifest_set_hash,
            ATTACHMENT_OWNER_SESSION_BINDING_HASH_INPUT: owner_session_binding_hash(
                actor_id="user-1",
                session_id=session_id,
            ),
            ATTACHMENT_CHUNKER_VERSION_INPUT: "attachment-structural-chunker.v1",
            ATTACHMENT_CHUNK_TARGET_TOKENS_INPUT: str(chunk_target_tokens),
        },
        requirement_ids=["attachment-full-text"],
        source_ids=(TEMPORARY_ATTACHMENT_SOURCE_ID,),
        attachment_refs=(record.attachment_ref,),
    )
    plan = bound_plan(
        [node],
        knowledge_base_ids=(),
        attachment_refs=(record.attachment_ref,),
        source_ids=(TEMPORARY_ATTACHMENT_SOURCE_ID,),
        requirement_types={"attachment-full-text": "attachment_support"},
    )
    context = tool_context(
        plan,
        source_ids=(TEMPORARY_ATTACHMENT_SOURCE_ID,),
        attachment_refs=(record.attachment_ref,),
    ).model_copy(update={"session_id": session_id})
    return plan, context


def test_tool_processes_every_chunk_through_plan_executor(tmp_path: Path) -> None:
    text = "超长附件正文。" * 4_000
    assert len(text) > 20_000
    store, record = _stored_attachment(tmp_path, text=text)
    resolution = TemporaryAttachmentScopeResolver(store).resolve(
        actor_id="user-1",
        session_id="session-1",
        attachment_refs=(record.attachment_ref,),
    )
    plan, context = _plan_and_context(
        store,
        record,
        manifest_set_hash=resolution.manifest_set_hash,
        chunk_target_tokens=500,
    )
    executor = PlanExecutor(
        [TemporaryAttachmentFullTextTool(store=store, chunk_target_tokens=500)],
        clock=lambda: NOW,
    )

    batch = asyncio.run(executor.execute(plan, context))

    result = batch.results[0]
    assert result.status == "ok"
    assert isinstance(result.payload, AttachmentChunkFactsPayloadV1)
    assert result.payload.total_chunks > 1
    assert result.payload.processed_chunks == result.payload.total_chunks
    assert len(result.payload.chunk_manifest_hashes) == 1
    assert "".join(item.text for item in result.payload.excerpts) == text
    assert all(item.processing_status == "processed" for item in result.payload.excerpts)
    assert all(
        item.chunker_version == "attachment-structural-chunker.v1"
        for item in result.payload.excerpts
    )
    assert all(item.chunk_target_tokens == 500 for item in result.payload.excerpts)
    assert all(item.manifest_hash for item in result.payload.excerpts)
    assert all(item.token_estimate <= 500 for item in result.payload.excerpts)
    assert all(item.page == 3 for item in result.payload.excerpts)
    assert result.requirement_bindings[0].subject_refs == (record.attachment_ref,)
    assert result.provenance[0].source_kind == "temporary_attachment"


def test_tool_fails_closed_when_manifest_hash_changes(tmp_path: Path) -> None:
    store, record = _stored_attachment(tmp_path, text="附件正文")
    plan, context = _plan_and_context(store, record, manifest_set_hash="f" * 64)
    executor = PlanExecutor([TemporaryAttachmentFullTextTool(store=store)], clock=lambda: NOW)

    batch = asyncio.run(executor.execute(plan, context))

    assert batch.results[0].status == "failed"
    assert batch.results[0].error is not None
    assert batch.results[0].error.code == "TOOL_EXECUTION_FAILED"


def test_tool_fails_closed_for_foreign_session(tmp_path: Path) -> None:
    store, record = _stored_attachment(tmp_path, text="附件正文")
    resolution = TemporaryAttachmentScopeResolver(store).resolve(
        actor_id="user-1",
        session_id="session-1",
        attachment_refs=(record.attachment_ref,),
    )
    plan, context = _plan_and_context(
        store,
        record,
        manifest_set_hash=resolution.manifest_set_hash,
        session_id="session-other",
    )
    executor = PlanExecutor([TemporaryAttachmentFullTextTool(store=store)], clock=lambda: NOW)

    batch = asyncio.run(executor.execute(plan, context))

    assert batch.results[0].status == "failed"
    assert batch.results[0].error is not None
    assert batch.results[0].error.code == "TOOL_EXECUTION_FAILED"


def test_executor_denies_attachment_scope_broadening_before_tool_access(tmp_path: Path) -> None:
    store, record = _stored_attachment(tmp_path, text="附件正文")
    resolution = TemporaryAttachmentScopeResolver(store).resolve(
        actor_id="user-1",
        session_id="session-1",
        attachment_refs=(record.attachment_ref,),
    )
    plan, _ = _plan_and_context(
        store,
        record,
        manifest_set_hash=resolution.manifest_set_hash,
    )
    foreign_ref = "att_" + "f" * 32
    context = tool_context(
        plan,
        source_ids=(TEMPORARY_ATTACHMENT_SOURCE_ID,),
        attachment_refs=tuple(sorted((record.attachment_ref, foreign_ref))),
    ).model_copy(update={"session_id": "session-1"})

    batch = asyncio.run(
        PlanExecutor([TemporaryAttachmentFullTextTool(store=store)], clock=lambda: NOW).execute(
            plan,
            context,
        )
    )

    assert batch.results[0].status == "denied"
    assert batch.results[0].error is not None
    assert batch.results[0].error.code == "ATTACHMENT_SCOPE_MISMATCH"
