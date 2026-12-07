"""Exact KB revision text adapter for the original per-Goal PlanExecutor."""

from collections.abc import Mapping
from hashlib import sha256

import anyio

from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.execution.goal_knowledge_search_tool import GoalKnowledgeSearchTool
from app.application.knowledge_base.knowledge_revision_full_text import (
    KnowledgeRevisionFullTextReader,
    KnowledgeRevisionFullTextUnavailable,
)
from app.application.execution.multi_goal_execution_context import (
    BoundGoalDependency,
    GoalNodeInvocation,
    GoalToolBinding,
    GoalToolExecutionContext,
)
from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV1
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.goal_execution_result import GoalToolResponseV1, GoalToolResultV1
from app.domain.agent_run.knowledge_revision_full_text import (
    KNOWLEDGE_FULLTEXT_CAPABILITY,
    KNOWLEDGE_FULLTEXT_OUTPUT,
    KnowledgeRevisionFullTextPayloadV1,
    KnowledgeRevisionFullTextV1,
    KnowledgeRevisionTextChunkV1,
    GoalRevisionReadReceiptV1,
)


class GoalKnowledgeFullTextTool(GoalKnowledgeSearchTool):
    tool_name = KNOWLEDGE_FULLTEXT_CAPABILITY
    capability_id = KNOWLEDGE_FULLTEXT_CAPABILITY
    output_type = KNOWLEDGE_FULLTEXT_OUTPUT
    connector_id = "goal-knowledge-revision-full-text-tool"

    def __init__(self, *args, revision_reader: KnowledgeRevisionFullTextReader, **kwargs):
        super().__init__(*args, **kwargs)
        self._revision_reader = revision_reader
        self._identities = {}
        self._read_receipts = {}

    async def bind_request(
        self,
        context: GoalToolExecutionContext,
        handoff: MultiGoalRouteHandoffV1,
    ) -> GoalToolBinding:
        bound = type(self)(
            self._tool,
            snapshots=self._snapshots,
            registry=self._registry,
            clock=self._clock,
            revision_reader=self._revision_reader,
        )
        versions = await anyio.to_thread.run_sync(lambda: bound._bind(context, handoff))
        for node_id, scope in bound._scopes.items():
            docs = {source.kb_id: source.document_ids for source in scope.sources}
            if not scope.node_scope.goal_grant.document_ids or any(
                not ids for ids in docs.values()
            ):
                raise ExecutionScopeViolation("KNOWLEDGE_FULLTEXT_EXACT_DOCUMENT_REQUIRED")
            try:
                current = await anyio.to_thread.run_sync(
                    lambda: self._snapshots.capture(
                        request_id=scope.grant.request_id,
                        trace_id=scope.grant.trace_id,
                        grant=scope.grant,
                        retrieval_target_ids=tuple(sorted(docs)),
                        include_document_identities=True,
                    )
                )
            except Exception as exc:
                raise ExecutionScopeViolation(
                    "KNOWLEDGE_FULLTEXT_ACCESS_OR_RELEASE_UNVERIFIED"
                ) from exc
            identities = tuple(
                sorted(
                    (
                        identity
                        for identity in current.document_identities
                        if identity.kb_id in docs and identity.document_id in docs[identity.kb_id]
                    ),
                    key=lambda identity: (identity.kb_id, identity.document_id),
                )
            )
            if (
                not identities
                or len(identities) > 16
                or {(identity.kb_id, identity.document_id) for identity in identities}
                != {(kb_id, document_id) for kb_id, ids in docs.items() for document_id in ids}
                or {ref.kb_id: ref.ref_hash for ref in current.snapshot.knowledge_bases}
                != {ref.kb_id: ref.ref_hash for ref in scope.snapshot.knowledge_bases}
            ):
                raise ExecutionScopeViolation("KNOWLEDGE_FULLTEXT_ACTIVE_RELEASE_CHANGED")
            bound._identities[node_id] = identities
        return GoalToolBinding(
            tool=bound,
            source_versions=versions,
            knowledge_scopes=tuple(bound._scopes.values()),
            document_classification=self.output_classification,
            document_connector_id=self.connector_id,
            document_connector_version=self.connector_version,
            revision_receipt_for=bound.revision_receipt_for,
        )

    def revision_receipt_for(self, result: GoalToolResultV1) -> GoalRevisionReadReceiptV1:
        checked = self._read_receipts.get(result.node_id)
        payload = result.typed_payload
        if (
            checked is None
            or result.status != "ok"
            or not isinstance(payload, KnowledgeRevisionFullTextPayloadV1)
            or tuple(sorted(document.manifest_hash for document in payload.documents)) != checked[0]
        ):
            raise ExecutionScopeViolation("KNOWLEDGE_FULLTEXT_READ_RECEIPT_MISMATCH")
        return GoalRevisionReadReceiptV1(
            node_id=result.node_id,
            result_hash=result.content_hash,
            document_manifest_hashes=checked[0],
            verified_at=checked[1],
        )

    async def execute_goal(
        self,
        invocation: GoalNodeInvocation,
        dependencies: Mapping[str, BoundGoalDependency],
        cancellation: ExecutionCancellation,
    ) -> GoalToolResponseV1:
        scope = self._scopes.get(invocation.node_id)
        identities = self._identities.get(invocation.node_id)
        if scope is None or scope.node_scope != invocation.scope or not identities:
            raise ExecutionScopeViolation("KNOWLEDGE_FULLTEXT_REQUEST_BINDING_MISSING")
        if dependencies:
            return GoalToolResponseV1(
                status="failed", error_code="KNOWLEDGE_FULLTEXT_DEPENDENCY_UNSUPPORTED"
            )
        documents = []
        for identity in identities:
            if cancellation.is_cancelled:
                return GoalToolResponseV1(status="failed", error_code="EXECUTION_CANCELLED")
            try:
                source = await anyio.to_thread.run_sync(
                    lambda: self._revision_reader.read(scope, identity)
                )
            except KnowledgeRevisionFullTextUnavailable as exc:
                return GoalToolResponseV1(status="failed", error_code=exc.code)
            if source.full_text is not None:
                documents.append(source.full_text)
                continue
            text = source.document.blocks[0].text
            chunks = tuple(
                KnowledgeRevisionTextChunkV1(
                    ordinal=ordinal,
                    char_start=start,
                    char_end=start + len(part),
                    text=part,
                    text_hash=sha256(part.encode("utf-8")).hexdigest(),
                )
                for ordinal, start in enumerate(range(0, len(text), 4_000), start=1)
                if (part := text[start : start + 4_000])
            )
            documents.append(
                KnowledgeRevisionFullTextV1(
                    identity=source.identity,
                    release_ref=source.release_ref,
                    raw_byte_size=source.raw_byte_size,
                    decoded_text_hash=source.decoded_text_hash,
                    decoded_char_count=len(text),
                    chunks=chunks,
                )
            )
        try:
            payload = KnowledgeRevisionFullTextPayloadV1(documents=tuple(documents))
        except ValueError:
            return GoalToolResponseV1(
                status="failed", error_code="KNOWLEDGE_FULLTEXT_PAYLOAD_LIMIT"
            )
        self._read_receipts[invocation.node_id] = (
            tuple(sorted(document.manifest_hash for document in payload.documents)),
            self._clock(),
        )
        return GoalToolResponseV1(
            status="ok",
            typed_payload=payload,
            source_versions={
                f"kb:{ref.kb_id}": ref.ref_hash for ref in scope.snapshot.knowledge_bases
            },
        )
