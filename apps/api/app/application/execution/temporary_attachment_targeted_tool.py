"""Governed exact-scope targeted retrieval tool for private chat attachments."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Callable

import anyio
from pydantic import ValidationError

from app.application.execution.agent_tools import ToolExecutionContext, ToolResultEnvelope
from app.application.query_routing.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolutionError,
    TemporaryAttachmentScopeResolver,
)
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.agent_run.execution_result import (
    AttachmentRetrievedChunkFactV1,
    AttachmentTargetedRetrievalPayloadV1,
)
from app.domain.agent_run.planning import ToolName
from app.domain.context.attachment_analysis import (
    AttachmentAnalysisManifestV1,
    CHUNKER_VERSION,
    build_attachment_chunks,
)
from app.domain.context.attachment_retrieval_index import (
    AttachmentEmbeddingFingerprintV1,
    AttachmentRetrievalIndexChunkV1,
    AttachmentRetrievalIndexV1,
)
from app.domain.context.chat_attachment import (
    ChatAttachmentDerivedIndexStale,
    ChatAttachmentNotFound,
    ChatAttachmentStore,
)
from app.domain.context.temporary_attachment_scope import (
    ATTACHMENT_CHUNKER_VERSION_INPUT,
    ATTACHMENT_CHUNK_TARGET_TOKENS_INPUT,
    ATTACHMENT_EXECUTION_REQUEST_HASH_INPUT,
    ATTACHMENT_MANIFEST_SET_HASH_INPUT,
    ATTACHMENT_OWNER_SESSION_BINDING_HASH_INPUT,
    ATTACHMENT_ROUTE_PLAN_HASH_INPUT,
    ATTACHMENT_TARGETED_CHUNK_TARGET_TOKENS,
    TEMPORARY_ATTACHMENT_SOURCE_ID,
    owner_session_binding_hash,
)
from app.domain.retrieval.attachment_targeted import (
    AttachmentRetrievalUniverseMemberV1,
    AttachmentRetrievalUniverseV1,
    AttachmentTargetedChunkV1,
    rank_attachment_targeted_chunks,
)
from app.infrastructure.embedding.base import (
    EmbeddingError,
    EmbeddingProvider,
    embedding_fingerprint,
)


class TemporaryAttachmentTargetedToolError(RuntimeError):
    """Stable, payload-free targeted retrieval failure at the Execution boundary."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class TemporaryAttachmentTargetedTool:
    tool_name: ToolName = "attachment_targeted_retrieval"

    def __init__(
        self,
        *,
        store: ChatAttachmentStore,
        embedding_provider: EmbeddingProvider | None,
        scope_resolver: TemporaryAttachmentScopeResolver | None = None,
        chunk_target_tokens: int = ATTACHMENT_TARGETED_CHUNK_TARGET_TOKENS,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if not 128 <= chunk_target_tokens <= 4_000:
            raise ValueError("attachment chunk target must be between 128 and 4000 tokens")
        self._store = store
        self._embedding_provider = embedding_provider
        self._scope_resolver = scope_resolver or TemporaryAttachmentScopeResolver(store)
        self._chunk_target_tokens = chunk_target_tokens
        self._clock = clock

    async def execute(
        self,
        node: ExecutionNode,
        context: ToolExecutionContext,
    ) -> ToolResultEnvelope:
        self._validate_node(node=node, context=context)
        if self._embedding_provider is None:
            raise TemporaryAttachmentTargetedToolError(
                "ATTACHMENT_TARGETED_EMBEDDING_PROVIDER_UNAVAILABLE"
            )
        if context.session_id is None:
            raise TemporaryAttachmentTargetedToolError("ATTACHMENT_SESSION_BINDING_REQUIRED")
        query = context.effective_query.strip()
        if not query:
            raise TemporaryAttachmentTargetedToolError("ATTACHMENT_TARGETED_QUERY_BINDING_REQUIRED")
        try:
            query_vector = self._embedding_provider.embed_query(query)
        except (EmbeddingError, OSError, ValueError, RuntimeError) as exc:
            raise TemporaryAttachmentTargetedToolError(
                "ATTACHMENT_TARGETED_SEMANTIC_PROVIDER_FAILED"
            ) from exc
        fingerprint = self._provider_fingerprint(dimension=len(query_vector))
        try:
            resolution = self._scope_resolver.resolve(
                actor_id=context.control.binding.actor_id,
                session_id=context.session_id,
                attachment_refs=context.attachment_refs,
            )
        except TemporaryAttachmentScopeResolutionError as exc:
            raise TemporaryAttachmentTargetedToolError(exc.reason_code) from exc
        if resolution.manifest_set_hash != node.inputs.get(ATTACHMENT_MANIFEST_SET_HASH_INPUT):
            raise TemporaryAttachmentTargetedToolError("ATTACHMENT_MANIFEST_BINDING_MISMATCH")

        chunks: list[AttachmentTargetedChunkV1] = []
        members: list[AttachmentRetrievalUniverseMemberV1] = []
        source_chunks = {}
        manifests = {}
        chunk_manifests = {}
        source_truncated = False
        for attachment_order, binding in enumerate(resolution.manifest_bindings):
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
            manifests[binding.attachment_ref] = manifest
            chunk_manifests[binding.attachment_ref] = chunk_manifest
            index = self._read_or_build_index(
                attachment_ref=binding.attachment_ref,
                actor_id=context.control.binding.actor_id,
                session_id=context.session_id,
                manifest=manifest,
                chunk_manifest_hash=chunk_manifest.chunk_manifest_hash,
                chunk_items=chunk_manifest.chunks,
                fingerprint=fingerprint,
            )
            index_by_chunk_id = {item.chunk_id: item for item in index.chunks}
            if len(index_by_chunk_id) != len(chunk_manifest.chunks):
                raise TemporaryAttachmentTargetedToolError(
                    "ATTACHMENT_TARGETED_INDEX_CHUNK_CLOSURE_INVALID"
                )
            for chunk in chunk_manifest.chunks:
                indexed = index_by_chunk_id.get(chunk.chunk_id)
                if (
                    indexed is None
                    or indexed.content_hash != chunk.content_hash
                    or indexed.ordinal != chunk.ordinal
                ):
                    raise TemporaryAttachmentTargetedToolError(
                        "ATTACHMENT_TARGETED_INDEX_CHUNK_CLOSURE_INVALID"
                    )
                chunks.append(
                    AttachmentTargetedChunkV1(
                        attachment_ref=chunk.attachment_ref,
                        chunk_id=chunk.chunk_id,
                        ordinal=chunk.ordinal,
                        text=chunk.text,
                        content_hash=chunk.content_hash,
                        token_estimate=chunk.token_estimate,
                        locator=chunk.locator,
                        vector=indexed.vector,
                    )
                )
                source_chunks[chunk.chunk_id] = chunk
            members.append(
                AttachmentRetrievalUniverseMemberV1(
                    attachment_ref=binding.attachment_ref,
                    attachment_order=attachment_order,
                    manifest_hash=manifest.manifest_hash,
                    chunk_manifest_hash=chunk_manifest.chunk_manifest_hash,
                    index_hash=index.index_hash,
                )
            )
            source_truncated = source_truncated or chunk_manifest.source_truncated

        universe = AttachmentRetrievalUniverseV1(members=tuple(members))
        try:
            decision = rank_attachment_targeted_chunks(
                query=query,
                universe=universe,
                chunks=chunks,
                query_vector=query_vector,
            )
        except ValueError as exc:
            raise TemporaryAttachmentTargetedToolError(
                "ATTACHMENT_TARGETED_RANKING_INPUT_INVALID"
            ) from exc
        if decision.outcome != "hits":
            return ToolResultEnvelope(
                agent_run_id=context.agent_run_id,
                context_packet_id=context.context_packet_id,
                node_id=node.node_id,
                tool_name=node.tool_name,
                status="empty",
                source_versions={
                    "manifest_set": resolution.manifest_set_hash,
                    "retrieval_universe": universe.universe_hash,
                },
                permission_scope=context.role,
                error_code=decision.reason_codes[0],
            )
        chunk_by_id = {chunk.chunk_id: chunk for chunk in chunks}
        excerpts = tuple(
            AttachmentRetrievedChunkFactV1(
                chunk_id=(source_chunk := source_chunks[ranked.chunk.chunk_id]).chunk_id,
                segment_id=source_chunk.segment_id,
                attachment_ref=ranked.chunk.attachment_ref,
                file_name=source_chunk.file_name,
                text=ranked.chunk.text,
                content_hash=ranked.chunk.content_hash,
                source_content_hash=chunk_manifests[
                    ranked.chunk.attachment_ref
                ].source_content_hash,
                manifest_hash=manifests[ranked.chunk.attachment_ref].manifest_hash,
                manifest_schema_version=manifests[ranked.chunk.attachment_ref].schema_version,
                chunk_manifest_hash=chunk_manifests[
                    ranked.chunk.attachment_ref
                ].chunk_manifest_hash,
                parser_name=chunk_manifests[ranked.chunk.attachment_ref].parser_name,
                parser_version=chunk_manifests[ranked.chunk.attachment_ref].parser_version,
                chunker_version=CHUNKER_VERSION,
                chunk_target_tokens=self._chunk_target_tokens,
                token_estimate=ranked.chunk.token_estimate,
                page=ranked.chunk.locator.page,
                heading_path=ranked.chunk.locator.heading_path,
                sheet_name=ranked.chunk.locator.sheet_name,
                table_id=ranked.chunk.locator.table_id,
                row_start=ranked.chunk.locator.row_start,
                row_end=ranked.chunk.locator.row_end,
                source_span=ranked.chunk.locator.source_span,
                char_start=ranked.chunk.locator.char_start,
                char_end=ranked.chunk.locator.char_end,
                retrieval_rank=ranked.rank,
                match_kind=(
                    "exact_locator"
                    if ranked.protected_exact_match
                    else "neighbor"
                    if ranked.neighbor_of_chunk_id is not None
                    else "lexical"
                    if ranked.lexical_score > 0
                    else "semantic"
                ),
                fused_score=ranked.fused_score,
                retrieval_universe_hash=universe.universe_hash,
                index_content_hash=next(
                    member.index_hash
                    for member in universe.members
                    if member.attachment_ref == ranked.chunk.attachment_ref
                ),
                protected_locator_match=ranked.protected_exact_match,
            )
            for ranked in decision.chunks
            if ranked.chunk.chunk_id in chunk_by_id
        )
        if not excerpts:
            raise TemporaryAttachmentTargetedToolError("ATTACHMENT_TARGETED_RESULT_CLOSURE_INVALID")
        payload = AttachmentTargetedRetrievalPayloadV1(
            excerpts=excerpts,
            retrieval_universe_hash=universe.universe_hash,
            manifest_set_hash=resolution.manifest_set_hash,
            attachment_refs=tuple(
                binding.attachment_ref for binding in resolution.manifest_bindings
            ),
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
                "retrieval_universe": universe.universe_hash,
                "retrieval_policy": payload.retrieval_policy_version,
            },
            permission_scope=context.role,
            typed_payload=payload,
        )

    def _validate_node(self, *, node: ExecutionNode, context: ToolExecutionContext) -> None:
        context.assert_node_authorized(node)
        if not context.attachment_refs or node.attachment_refs != context.attachment_refs:
            raise TemporaryAttachmentTargetedToolError("ATTACHMENT_SCOPE_NOT_EXACT")
        if context.source_ids != (TEMPORARY_ATTACHMENT_SOURCE_ID,):
            raise TemporaryAttachmentTargetedToolError("ATTACHMENT_SOURCE_NOT_EXACT")
        if (
            not node.inputs.get(ATTACHMENT_EXECUTION_REQUEST_HASH_INPUT)
            or node.inputs.get(ATTACHMENT_ROUTE_PLAN_HASH_INPUT)
            != context.control.binding.route_plan_hash
            or node.inputs.get(ATTACHMENT_OWNER_SESSION_BINDING_HASH_INPUT)
            != owner_session_binding_hash(
                actor_id=context.control.binding.actor_id,
                session_id=context.session_id or "",
            )
            or node.inputs.get(ATTACHMENT_CHUNKER_VERSION_INPUT) != CHUNKER_VERSION
            or node.inputs.get(ATTACHMENT_CHUNK_TARGET_TOKENS_INPUT)
            != str(self._chunk_target_tokens)
        ):
            raise TemporaryAttachmentTargetedToolError(
                "ATTACHMENT_TARGETED_EXECUTION_BINDING_MISMATCH"
            )

    def _read_or_build_index(
        self,
        *,
        attachment_ref: str,
        actor_id: str,
        session_id: str,
        manifest: AttachmentAnalysisManifestV1,
        chunk_manifest_hash: str,
        chunk_items,
        fingerprint: AttachmentEmbeddingFingerprintV1,
    ) -> AttachmentRetrievalIndexV1:
        try:
            _, index = self._store.read_owned_retrieval_index(
                attachment_ref,
                actor_id=actor_id,
                session_id=session_id,
                expected_manifest_hash=manifest.manifest_hash,
                expected_chunk_manifest_hash=chunk_manifest_hash,
                expected_chunker_version=CHUNKER_VERSION,
                expected_embedding_fingerprint=fingerprint,
            )
            return index
        except ChatAttachmentDerivedIndexStale:
            pass
        if len(chunk_items) > 512:
            raise TemporaryAttachmentTargetedToolError(
                "ATTACHMENT_TARGETED_INDEX_BUILD_BUDGET_EXHAUSTED"
            )
        try:
            vectors = self._embedding_provider.embed_documents(
                [chunk.text for chunk in chunk_items]
            )
        except (EmbeddingError, OSError, ValueError, RuntimeError) as exc:
            raise TemporaryAttachmentTargetedToolError(
                "ATTACHMENT_TARGETED_SEMANTIC_PROVIDER_FAILED"
            ) from exc
        if len(vectors) != len(chunk_items) or not vectors:
            raise TemporaryAttachmentTargetedToolError(
                "ATTACHMENT_TARGETED_EMBEDDING_RESPONSE_INVALID"
            )
        dimension = len(vectors[0])
        if dimension != fingerprint.dimension or any(
            len(vector) != dimension for vector in vectors
        ):
            raise TemporaryAttachmentTargetedToolError(
                "ATTACHMENT_TARGETED_EMBEDDING_DIMENSION_INVALID"
            )
        index = AttachmentRetrievalIndexV1.create(
            attachment_ref=attachment_ref,
            owner_session_binding_hash=owner_session_binding_hash(
                actor_id=actor_id, session_id=session_id
            ),
            manifest_hash=manifest.manifest_hash,
            chunk_manifest_hash=chunk_manifest_hash,
            chunker_version=CHUNKER_VERSION,
            embedding_fingerprint=fingerprint,
            created_at=self._clock(),
            chunks=tuple(
                AttachmentRetrievalIndexChunkV1(
                    chunk_id=chunk.chunk_id,
                    ordinal=chunk.ordinal,
                    content_hash=chunk.content_hash,
                    vector=tuple(float(value) for value in vector),
                )
                for chunk, vector in zip(chunk_items, vectors, strict=True)
            ),
        )
        self._store.write_owned_retrieval_index(
            attachment_ref,
            actor_id=actor_id,
            session_id=session_id,
            index=index,
        )
        return index

    def _provider_fingerprint(self, *, dimension: int) -> AttachmentEmbeddingFingerprintV1:
        provider = self._embedding_provider
        assert provider is not None
        raw = embedding_fingerprint(provider)
        if not raw or raw.startswith("fallback:"):
            raise TemporaryAttachmentTargetedToolError(
                "ATTACHMENT_TARGETED_EMBEDDING_FINGERPRINT_UNAVAILABLE"
            )
        if dimension < 1:
            raise TemporaryAttachmentTargetedToolError(
                "ATTACHMENT_TARGETED_EMBEDDING_RESPONSE_INVALID"
            )
        return AttachmentEmbeddingFingerprintV1(
            provider_id=type(provider).__name__,
            model_id=raw,
            model_version="v1",
            dimension=dimension,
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
            raise TemporaryAttachmentTargetedToolError("ATTACHMENT_MANIFEST_UNAVAILABLE") from exc
        if (
            record.attachment_ref != attachment_ref
            or manifest.attachment_ref != attachment_ref
            or manifest.content_hash != expected_content_hash
            or manifest.manifest_hash != expected_manifest_hash
        ):
            raise TemporaryAttachmentTargetedToolError("ATTACHMENT_MANIFEST_BINDING_MISMATCH")
        return manifest


__all__ = ["TemporaryAttachmentTargetedTool", "TemporaryAttachmentTargetedToolError"]
