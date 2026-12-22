"""Goal-only document normalization. This is NOT an Evidence admission result."""

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.execution_result import DocumentExcerptsPayload
from app.domain.agent_run.goal_execution_plan import GoalExecutionPlanCompilationV1
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1
from app.domain.agent_run.knowledge_supplement import GoalKnowledgeSupplementBatchV1
from app.domain.agent_run.goal_selection import GoalExecutionSelectionBatchV1
from app.domain.agent_run.goal_selection import SelectionCoverageContextV1, compilation_ref
from app.domain.agent_run.goal_continuation import GoalContinuationRefV1, GoalExecutionBatchV2
from app.domain.evidence.candidates import DocumentSupportContent
from app.domain.evidence.normalizers import document_support_contents
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.domain.retrieval.snapshot_validation import require_lineage_matches_snapshot
from app.domain.skill_runtime.knowledge_scope import GoalKnowledgeScopeV1


class GoalDocumentCandidateV1(ContractModel):
    candidate_id: ContractId
    goal_id: ContractId
    requirement_id: ContractId
    node_id: ContractId
    result_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_scope_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    content: DocumentSupportContent
    continuation_ref: GoalContinuationRefV1 | None = None
    limitation_codes: tuple[NonEmptyStr, ...] = ()


class GoalDocumentProcessingV1(ContractModel):
    """Pre-admission output; non-document/failed Goals remain in the original compilation/batch."""

    schema_version: Literal["goal-document-processing.v1"] = "goal-document-processing.v1"
    compilation_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    batch_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    candidates: tuple[GoalDocumentCandidateV1, ...]
    normalized_node_ids: tuple[str, ...]
    empty_node_ids: tuple[str, ...]
    non_candidate_node_ids: tuple[str, ...]

    @model_validator(mode="after")
    def _partition_is_closed(self):
        nodes = (*self.normalized_node_ids, *self.empty_node_ids, *self.non_candidate_node_ids)
        if len(nodes) != len(set(nodes)) or (
            {c.node_id for c in self.candidates} != set(self.normalized_node_ids)
            or len({c.candidate_id for c in self.candidates}) != len(self.candidates)
        ):
            raise ValueError("Goal normalization partitions must be disjoint and closed")
        return self

    @property
    def result_hash(self) -> str:
        return canonical_sha256(self)


def _normalize_goal_documents(
    batch: GoalExecutionBatchV1
    | GoalExecutionBatchV2
    | GoalExecutionSelectionBatchV1
    | GoalKnowledgeSupplementBatchV1,
    *,
    compilation: GoalExecutionPlanCompilationV1,
    grant: AuthorizedScopeGrantV3,
    scopes: tuple[GoalKnowledgeScopeV1, ...],
    assessed_at: datetime,
    selection_context: SelectionCoverageContextV1 | None = None,
) -> GoalDocumentProcessingV1:
    """Pure, explicit new ingress. No old Grant cast, source IO, or inferred provenance."""
    # Internal normalization after assembler verifies V2 original proof. Not a public ingress port.
    if type(batch) not in {
        GoalExecutionBatchV1,
        GoalExecutionBatchV2,
        GoalExecutionSelectionBatchV1,
        GoalKnowledgeSupplementBatchV1,
    }:
        raise ValueError("GOAL_EVIDENCE_BATCH_VERSION_UNSUPPORTED")
    batch = type(batch).model_validate(batch.model_dump())
    compilation = GoalExecutionPlanCompilationV1.model_validate(compilation.model_dump())
    grant = AuthorizedScopeGrantV3.model_validate(grant.model_dump())
    if type(batch) is GoalKnowledgeSupplementBatchV1:
        batch.supplement.require_execution(
            compilation, grant, batch.supplement.parent_batch.results
        )
    if type(batch) is GoalExecutionSelectionBatchV1:
        if type(selection_context) is not SelectionCoverageContextV1:
            raise ValueError("GOAL_SELECTION_COVERAGE_REQUIRED")
        selection_context = SelectionCoverageContextV1.model_validate(
            selection_context.model_dump(mode="json")
        )
        if (
            selection_context.parent_compilation_ref != compilation_ref(compilation)
            or selection_context.parent_grant_ref.artifact_hash != grant.grant_hash
            or selection_context.parent_route_ref.artifact_hash
            != compilation.resolution.route_plan_hash
            or selection_context.selection_ref != batch.selection_ref
            or selection_context.selected_goal_ids != batch.selected_goal_ids
        ):
            raise ValueError("GOAL_SELECTION_NORMALIZATION_MISMATCH")
    elif selection_context is not None:
        raise ValueError("GOAL_SELECTION_UNEXPECTED_COVERAGE")
    if assessed_at.tzinfo is None or assessed_at.utcoffset() is None:
        raise ValueError("GOAL_EVIDENCE_CLOCK_INVALID")
    expiry = min(filter(None, (grant.expires_at, grant.authorization_revalidate_at)))
    if grant.scope_outcome != "full" or not grant.issued_at <= assessed_at < expiry:
        raise ValueError("GOAL_EVIDENCE_AUTHORIZATION_INVALID")
    resolution, plan = compilation.resolution, compilation.plan
    if (
        plan is None
        or batch.compilation_hash != compilation.content_hash
        or (
            batch.request_id,
            batch.trace_id,
            batch.actor_id,
            batch.release_id,
            batch.parent_grant_hash,
        )
        != (grant.request_id, grant.trace_id, grant.actor_id, grant.release_id, grant.grant_hash)
        or (
            resolution.request_id,
            resolution.trace_id,
            resolution.actor_id,
            resolution.release_id,
            resolution.grant_id,
            resolution.grant_hash,
            resolution.capability_registry_version,
        )
        != (
            grant.request_id,
            grant.trace_id,
            grant.actor_id,
            grant.release_id,
            grant.grant_id,
            grant.grant_hash,
            grant.capability_registry_version,
        )
        or batch.max_calls != plan.max_calls
        or batch.max_elapsed_ms != plan.max_elapsed_ms
        or tuple(r.node_id for r in batch.results)
        != tuple(
            n.node_id
            for n in plan.nodes
            if (
                type(batch) is not GoalKnowledgeSupplementBatchV1
                or n.node_id == batch.supplement.node_id
            )
            and (
                type(batch) is not GoalExecutionSelectionBatchV1
                or n.node_id
                in {
                    decision.node_id
                    for decision in compilation.decisions
                    if decision.goal_id in batch.selected_goal_ids
                }
            )
        )
    ):
        raise ValueError("GOAL_EVIDENCE_PLAN_OR_BATCH_MISMATCH")
    if batch.disposition == "denied":
        raise ValueError("GOAL_EVIDENCE_PERMISSION_DENIED")
    instances = {g.goal_id: g for g in grant.goal_grants}
    if set(instances) != set(resolution.goal_ids):
        raise ValueError("GOAL_EVIDENCE_GOAL_SET_MISMATCH")
    for binding in resolution.bindings:
        if canonical_sha256(instances[binding.goal_id]) != binding.goal_grant_hash:
            raise ValueError("GOAL_EVIDENCE_GOAL_GRANT_MISMATCH")
    nodes = {n.node_id: n for n in plan.nodes}
    node_scopes = {s.node_id: s for s in compilation.node_scopes}
    sources = {}
    for source in scopes:
        source = GoalKnowledgeScopeV1.model_validate(source.model_dump())
        node_id = source.node_scope.node_id
        if (
            node_id in sources
            or source.grant != grant
            or source.node_scope != node_scopes.get(node_id)
        ):
            raise ValueError("GOAL_EVIDENCE_SOURCE_SCOPE_MISMATCH")
        source.require_current(assessed_at)
        sources[node_id] = source
    expected = {
        r.node_id
        for r in batch.results
        if r.capability_id
        in {"knowledge_search", "knowledge_catalog", "knowledge_document_full_text"}
    }
    if set(sources) != expected:
        raise ValueError("GOAL_EVIDENCE_SOURCE_SCOPE_INCOMPLETE")
    continuations = (
        {r.goal_id: r for r in batch.continuation_refs}
        if isinstance(batch, GoalExecutionBatchV2)
        else {}
    )
    candidates, normalized, empty, non_candidate = [], [], [], []
    for result in batch.results:
        node, scope = nodes[result.node_id], node_scopes[result.node_id]
        if (
            (
                result.goal_id,
                result.requirement_id,
                result.capability_id,
                result.tool_name,
                result.node_scope_hash,
            )
            != (
                scope.goal_id,
                scope.requirement_id,
                scope.capability_id,
                node.tool_name,
                scope.content_hash,
            )
            or scope.goal_grant != instances.get(scope.goal_id)
            or scope.expires_at != expiry
            or not grant.issued_at <= result.started_at <= result.completed_at <= assessed_at
            or (
                result.typed_payload is not None
                and result.typed_payload.payload_kind != scope.output_type
            )
        ):
            raise ValueError("GOAL_EVIDENCE_RESULT_BINDING_MISMATCH")
        if result.capability_id != "knowledge_search" or result.status not in {"ok", "empty"}:
            non_candidate.append(result.node_id)
            continue
        source = sources[result.node_id]
        pins = {ref.kb_id: ref for ref in source.snapshot.knowledge_bases}
        if result.source_versions != {f"kb:{kb}": ref.ref_hash for kb, ref in pins.items()}:
            raise ValueError("GOAL_EVIDENCE_SOURCE_VERSION_MISMATCH")
        if result.status == "empty":
            empty.append(result.node_id)
            continue
        payload = result.typed_payload
        if not isinstance(payload, DocumentExcerptsPayload) or not payload.excerpts:
            raise ValueError("GOAL_EVIDENCE_DOCUMENT_PAYLOAD_REQUIRED")
        allowed = {s.kb_id: s.document_ids for s in source.sources}
        for content in document_support_contents(payload):
            lineage = content.knowledge_base_lineage
            if (
                lineage is None
                or content.knowledge_base_id not in pins
                or (
                    allowed[content.knowledge_base_id]
                    and content.file_id not in allowed[content.knowledge_base_id]
                )
            ):
                raise ValueError("GOAL_EVIDENCE_DOCUMENT_OUTSIDE_SCOPE")
            require_lineage_matches_snapshot(lineage, pins[content.knowledge_base_id])
            identity = canonical_sha256(
                (batch.content_hash, result.content_hash, content.model_dump(mode="json"))
            )
            candidates.append(
                GoalDocumentCandidateV1(
                    candidate_id=f"goal-candidate-{identity}",
                    goal_id=result.goal_id,
                    requirement_id=result.requirement_id,
                    node_id=result.node_id,
                    result_hash=result.content_hash,
                    source_scope_hash=canonical_sha256(source),
                    content=content,
                    continuation_ref=continuations.get(result.goal_id),
                    limitation_codes=result.limitation_codes,
                )
            )
        normalized.append(result.node_id)
    return GoalDocumentProcessingV1(
        compilation_hash=compilation.content_hash,
        batch_hash=batch.content_hash,
        candidates=tuple(candidates),
        normalized_node_ids=tuple(normalized),
        empty_node_ids=tuple(empty),
        non_candidate_node_ids=tuple(non_candidate),
    )
