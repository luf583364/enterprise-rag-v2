"""Governed Execution tool for actor/session-owned temporary attachments."""

from __future__ import annotations

import re

import anyio
from pydantic import ValidationError

from app.application.execution.agent_tools import ToolExecutionContext, ToolResultEnvelope
from app.application.query_routing.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolutionError,
    TemporaryAttachmentScopeResolver,
)
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.agent_run.execution_result import (
    AttachmentChunkFactV1,
    AttachmentChunkFactsPayloadV1,
)
from app.domain.agent_run.planning import ToolName
from app.domain.context.attachment_analysis import (
    AttachmentAnalysisManifestV1,
    CHUNKER_VERSION,
    build_attachment_chunks,
)
from app.domain.context.chat_attachment import ChatAttachmentNotFound, ChatAttachmentStore
from app.domain.context.temporary_attachment_scope import (
    ATTACHMENT_CHUNKER_VERSION_INPUT,
    ATTACHMENT_CHUNK_TARGET_TOKENS_INPUT,
    ATTACHMENT_EXECUTION_REQUEST_HASH_INPUT,
    ATTACHMENT_FULL_TEXT_CHUNK_TARGET_TOKENS,
    ATTACHMENT_MANIFEST_SET_HASH_INPUT,
    ATTACHMENT_OWNER_SESSION_BINDING_HASH_INPUT,
    ATTACHMENT_ROUTE_PLAN_HASH_INPUT,
    TEMPORARY_ATTACHMENT_SOURCE_ID,
    owner_session_binding_hash,
)

_SHA256_RE = re.compile(r"[0-9a-f]{64}", flags=re.ASCII)


class TemporaryAttachmentFullTextToolError(RuntimeError):
    """Stable, payload-free error emitted at the Execution tool boundary."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class TemporaryAttachmentFullTextTool:
    tool_name: ToolName = "attachment_full_text_analysis"

    def __init__(
        self,
        *,
        store: ChatAttachmentStore,
        scope_resolver: TemporaryAttachmentScopeResolver | None = None,
        chunk_target_tokens: int = ATTACHMENT_FULL_TEXT_CHUNK_TARGET_TOKENS,
    ) -> None:
        if not 128 <= chunk_target_tokens <= 4_000:
            raise ValueError("attachment chunk target must be between 128 and 4000 tokens")
        self._store = store
        self._scope_resolver = scope_resolver or TemporaryAttachmentScopeResolver(store)
        self._chunk_target_tokens = chunk_target_tokens

    async def execute(
        self,
        node: ExecutionNode,
        context: ToolExecutionContext,
    ) -> ToolResultEnvelope:
        context.assert_node_authorized(node)
        if context.session_id is None:
            raise TemporaryAttachmentFullTextToolError("ATTACHMENT_SESSION_BINDING_REQUIRED")
        if not context.attachment_refs or node.attachment_refs != context.attachment_refs:
            raise TemporaryAttachmentFullTextToolError("ATTACHMENT_SCOPE_NOT_EXACT")
        if context.source_ids != (TEMPORARY_ATTACHMENT_SOURCE_ID,):
            raise TemporaryAttachmentFullTextToolError("ATTACHMENT_SOURCE_NOT_EXACT")

        expected_manifest_set_hash = node.inputs.get(ATTACHMENT_MANIFEST_SET_HASH_INPUT)
        if expected_manifest_set_hash is None:
            raise TemporaryAttachmentFullTextToolError("ATTACHMENT_MANIFEST_BINDING_REQUIRED")
        expected_request_hash = node.inputs.get(ATTACHMENT_EXECUTION_REQUEST_HASH_INPUT)
        expected_owner_hash = node.inputs.get(ATTACHMENT_OWNER_SESSION_BINDING_HASH_INPUT)
        if (
            expected_request_hash is None
            or _SHA256_RE.fullmatch(expected_request_hash) is None
            or node.inputs.get(ATTACHMENT_ROUTE_PLAN_HASH_INPUT)
            != context.control.binding.route_plan_hash
            or expected_owner_hash
            != owner_session_binding_hash(
                actor_id=context.control.binding.actor_id,
                session_id=context.session_id,
            )
            or node.inputs.get(ATTACHMENT_CHUNKER_VERSION_INPUT) != CHUNKER_VERSION
            or node.inputs.get(ATTACHMENT_CHUNK_TARGET_TOKENS_INPUT)
            != str(self._chunk_target_tokens)
        ):
            raise TemporaryAttachmentFullTextToolError("ATTACHMENT_EXECUTION_BINDING_MISMATCH")
        try:
            resolution = self._scope_resolver.resolve(
                actor_id=context.control.binding.actor_id,
                session_id=context.session_id,
                attachment_refs=context.attachment_refs,
            )
        except TemporaryAttachmentScopeResolutionError as exc:
            raise TemporaryAttachmentFullTextToolError(exc.reason_code) from exc
        if resolution.manifest_set_hash != expected_manifest_set_hash:
            raise TemporaryAttachmentFullTextToolError("ATTACHMENT_MANIFEST_BINDING_MISMATCH")

        excerpts: list[AttachmentChunkFactV1] = []
        chunk_manifest_hashes: list[str] = []
        source_truncated = False
        for binding in resolution.manifest_bindings:
            await anyio.lowlevel.checkpoint()
            manifest = self._read_bound_manifest(
                attachment_ref=binding.attachment_ref,
                actor_id=context.control.binding.actor_id,
                session_id=context.session_id,
                expected_content_hash=binding.content_hash,
                expected_manifest_hash=binding.manifest_hash,
            )
            chunk_manifest = build_attachment_chunks(
                manifest,
                target_tokens=self._chunk_target_tokens,
            )
            source_truncated = source_truncated or chunk_manifest.source_truncated
            chunk_manifest_hashes.append(chunk_manifest.chunk_manifest_hash)
            for chunk in chunk_manifest.chunks:
                await anyio.lowlevel.checkpoint()
                excerpts.append(
                    AttachmentChunkFactV1(
                        chunk_id=chunk.chunk_id,
                        segment_id=chunk.segment_id,
                        attachment_ref=chunk.attachment_ref,
                        file_name=chunk.file_name,
                        text=chunk.text,
                        content_hash=chunk.content_hash,
                        source_content_hash=chunk_manifest.source_content_hash,
                        manifest_hash=manifest.manifest_hash,
                        manifest_schema_version=manifest.schema_version,
                        chunk_manifest_hash=chunk_manifest.chunk_manifest_hash,
                        parser_name=chunk_manifest.parser_name,
                        parser_version=chunk_manifest.parser_version,
                        chunker_version=chunk_manifest.chunker_version,
                        chunk_target_tokens=chunk_manifest.target_tokens,
                        processing_status="processed",
                        token_estimate=chunk.token_estimate,
                        page=chunk.locator.page,
                        heading_path=chunk.locator.heading_path,
                        sheet_name=chunk.locator.sheet_name,
                        table_id=chunk.locator.table_id,
                        row_start=chunk.locator.row_start,
                        row_end=chunk.locator.row_end,
                        source_span=chunk.locator.source_span,
                        char_start=chunk.locator.char_start,
                        char_end=chunk.locator.char_end,
                    )
                )

        if not excerpts:
            return ToolResultEnvelope(
                agent_run_id=context.agent_run_id,
                context_packet_id=context.context_packet_id,
                node_id=node.node_id,
                tool_name=node.tool_name,
                status="empty",
                source_versions={
                    "manifest_set": resolution.manifest_set_hash,
                    "chunker": CHUNKER_VERSION,
                },
                permission_scope=context.role,
            )
        payload = AttachmentChunkFactsPayloadV1(
            excerpts=tuple(excerpts),
            manifest_set_hash=resolution.manifest_set_hash,
            chunk_manifest_hashes=tuple(sorted(chunk_manifest_hashes)),
            total_chunks=len(excerpts),
            processed_chunks=len(excerpts),
            failed_chunks=0,
            timed_out_chunks=0,
            unprocessed_chunks=0,
            source_truncated=source_truncated,
        )
        return ToolResultEnvelope(
            agent_run_id=context.agent_run_id,
            context_packet_id=context.context_packet_id,
            node_id=node.node_id,
            tool_name=node.tool_name,
            status="ok",
            source_versions={
                "manifest_set": resolution.manifest_set_hash,
                "chunker": CHUNKER_VERSION,
            },
            permission_scope=context.role,
            payload={
                "manifest_set_hash": resolution.manifest_set_hash,
                "total_chunks": payload.total_chunks,
                "source_truncated": payload.source_truncated,
            },
            typed_payload=payload,
        )

    def _read_bound_manifest(
        self,
        *,
        attachment_ref: str,
        actor_id: str,
        session_id: str,
        expected_content_hash: str,
        expected_manifest_hash: str,
    ) -> AttachmentAnalysisManifestV1:
        try:
            record, manifest_json = self._store.read_owned_analysis_manifest(
                attachment_ref,
                actor_id=actor_id,
                session_id=session_id,
            )
            manifest = AttachmentAnalysisManifestV1.model_validate_json(manifest_json)
        except (ChatAttachmentNotFound, ValidationError, TypeError, ValueError) as exc:
            raise TemporaryAttachmentFullTextToolError("ATTACHMENT_MANIFEST_UNAVAILABLE") from exc
        if (
            record.attachment_ref != attachment_ref
            or manifest.attachment_ref != attachment_ref
            or manifest.content_hash != expected_content_hash
            or manifest.manifest_hash != expected_manifest_hash
        ):
            raise TemporaryAttachmentFullTextToolError("ATTACHMENT_MANIFEST_BINDING_MISMATCH")
        return manifest
