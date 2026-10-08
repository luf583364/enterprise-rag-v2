"""Payload-free real spans and graph projection for Execution -> Evidence."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.knowledge_base.eligibility import MAX_RETRIEVAL_TARGETS
from app.domain.agent_run.execution_result import (
    ArtifactRef,
    ExecutionResultBatch,
    RequestRef,
)
from app.domain.observability.models import TraceStatus
from app.domain.observability.sink import ObservabilitySink
from app.domain.observability.span import SpanRecord, new_span_id
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

EXECUTION_EVIDENCE_TRACE_SCHEMA_VERSION = "execution-evidence-trace.v1"
ORCHESTRATION_GRAPH_VIEW_SCHEMA_VERSION = "orchestration-graph-view.v1"
FIXED_E0_RETRIEVAL_TRACE_SCHEMA_VERSION = "fixed-e0-retrieval-trace.v1"
FIXED_E0_RETRIEVAL_SPAN_NAMES = frozenset(
    {"retrieval.resource", "retrieval.request", "retrieval.evidence_fusion"}
)
PUBLISHED_EMBEDDING_SPAN_NAME = "model.embedding"
FIXED_E0_STAGE_SPAN_NAMES = frozenset(
    {"fixed_e0.query_routing", "fixed_e0.analysis", "fixed_e0.delivery"}
)

ExecutionEvidenceNodeKind = Literal[
    "plan_validation",
    "capability_execution",
    "batch_sealing",
    "evidence_validation",
    "normalization",
    "deduplication",
    "conflict_detection",
    "coverage",
    "sufficiency",
    "delta_planning",
    "analysis_handoff",
]
ExecutionMode = Literal["initial", "retry", "resume", "bounded_delta"]

_SPAN_NAME_BY_KIND: dict[str, str] = {
    "plan_validation": "execution.plan_validation",
    "capability_execution": "execution.capability",
    "batch_sealing": "execution.batch_sealing",
    "evidence_validation": "evidence.validation",
    "normalization": "evidence.normalization",
    "deduplication": "evidence.deduplication",
    "conflict_detection": "evidence.conflict_detection",
    "coverage": "evidence.coverage",
    "sufficiency": "evidence.sufficiency",
    "delta_planning": "execution.delta_planning",
    "analysis_handoff": "analysis.handoff",
}
EXECUTION_EVIDENCE_SPAN_NAMES = frozenset(_SPAN_NAME_BY_KIND.values())
_SAFE_REASON_PATTERN = r"^[A-Z][A-Z0-9_.|-]{0,511}$"
_SAFE_REF_PATTERN = r"^[a-z][a-z0-9_.-]{0,31}:[A-Za-z0-9][A-Za-z0-9._:-]{0,223}$"


class FixedE0RetrievalSpanProjection(ContractModel):
    """Payload-free timings; absent fields mean unobserved, never zero."""

    schema_version: Literal[FIXED_E0_RETRIEVAL_TRACE_SCHEMA_VERSION] = (
        FIXED_E0_RETRIEVAL_TRACE_SCHEMA_VERSION
    )
    stage: Literal["resource", "request", "request_embedding", "global_rerank", "evidence_fusion"]
    strategy: Literal["per_resource", "global"] | None = None
    selected_kb_count: int = Field(ge=1, le=MAX_RETRIEVAL_TARGETS)
    resource_ordinal: int | None = Field(default=None, ge=0, lt=MAX_RETRIEVAL_TARGETS)
    candidate_count: int | None = Field(default=None, ge=0)
    selected_count: int | None = Field(default=None, ge=0)
    dense_ms: int | None = Field(default=None, ge=0)
    lexical_ms: int | None = Field(default=None, ge=0)
    hybrid_ms: int | None = Field(default=None, ge=0)
    retrieval_ms: int | None = Field(default=None, ge=0)
    rerank_calls: int | None = Field(default=None, ge=0)
    rerank_queue_wait_ms: int | None = Field(default=None, ge=0)
    rerank_inference_ms: int | None = Field(default=None, ge=0)
    rrf_ms: int | None = Field(default=None, ge=0)
    dedup_ms: int | None = Field(default=None, ge=0)
    coverage_ms: int | None = Field(default=None, ge=0)
    embedding_calls: int | None = Field(default=None, ge=0, le=1)
    embedding_ms: int | None = Field(default=None, ge=0)
    tool_calls: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _stage_fields_are_closed(self) -> "FixedE0RetrievalSpanProjection":
        if self.stage == "resource":
            if self.resource_ordinal is None or self.resource_ordinal >= self.selected_kb_count:
                raise ValueError("resource trace requires a selected route ordinal")
        elif self.resource_ordinal is not None:
            raise ValueError("non-resource trace cannot name a route ordinal")
        return self


def record_fixed_e0_retrieval_span(
    sink: ObservabilitySink | None,
    *,
    trace_id: str,
    release_id: str | None,
    projection: FixedE0RetrievalSpanProjection,
    started_at: datetime,
    completed_at: datetime,
    duration_ms: int,
    status: TraceStatus = "ok",
) -> None:
    """Best-effort observation never changes the authorized retrieval result."""

    if sink is None:
        return
    try:
        sink.record_span(
            SpanRecord(
                trace_id=trace_id,
                name=f"retrieval.{projection.stage}",
                start_ts=started_at.isoformat(),
                end_ts=completed_at.isoformat(),
                duration_ms=duration_ms,
                status=status,
                attributes=projection.model_dump(mode="json", exclude_none=True),
                release_id=release_id,
            )
        )
    except Exception:
        pass


class PublishedEmbeddingSpanProjection(ContractModel):
    """Request-local actual provider attempts; cache hits are not new calls."""

    schema_version: Literal["published-embedding-trace.v1"] = "published-embedding-trace.v1"
    provider_calls: int = Field(ge=1)
    cache_hits: int = Field(ge=0)
    unique_keys: int = Field(ge=1)
    failed_calls: int = Field(ge=0)
    provider_latency_ms: int = Field(ge=0)

    @model_validator(mode="after")
    def _attempts_are_bounded(self) -> "PublishedEmbeddingSpanProjection":
        if self.failed_calls > self.provider_calls:
            raise ValueError("failed embedding calls exceed provider attempts")
        if self.unique_keys != self.provider_calls:
            raise ValueError("each unique embedding key must have one provider owner")
        return self


class FixedE0StageSpanProjection(ContractModel):
    """Typed identity for actual Fixed E0 phase wall times, without payloads."""

    schema_version: Literal["fixed-e0-stage-trace.v1"] = "fixed-e0-stage-trace.v1"
    stage: Literal["query_routing", "analysis", "delivery"]


def record_fixed_e0_stage_span(
    sink: ObservabilitySink | None,
    *,
    trace_id: str,
    release_id: str | None,
    stage: Literal["query_routing", "analysis", "delivery"],
    started_at: datetime,
    completed_at: datetime,
    duration_ms: int,
    status: TraceStatus = "ok",
) -> None:
    if sink is None:
        return
    try:
        projection = FixedE0StageSpanProjection(stage=stage)
        sink.record_span(
            SpanRecord(
                trace_id=trace_id,
                name=f"fixed_e0.{stage}",
                start_ts=started_at.isoformat(),
                end_ts=completed_at.isoformat(),
                duration_ms=duration_ms,
                status=status,
                attributes=projection.model_dump(mode="json"),
                release_id=release_id,
            )
        )
    except Exception:
        pass


def record_published_embedding_span(
    sink: ObservabilitySink | None,
    *,
    trace_id: str,
    release_id: str | None,
    projection: PublishedEmbeddingSpanProjection,
    started_at: datetime,
    completed_at: datetime,
) -> None:
    if sink is None:
        return
    try:
        sink.record_span(
            SpanRecord(
                trace_id=trace_id,
                name=PUBLISHED_EMBEDDING_SPAN_NAME,
                start_ts=started_at.isoformat(),
                end_ts=completed_at.isoformat(),
                duration_ms=max(0, int((completed_at - started_at).total_seconds() * 1000)),
                attributes=projection.model_dump(mode="json"),
                release_id=release_id,
            )
        )
    except Exception:
        pass


class ExecutionEvidenceSpanProjection(ContractModel):
    """The only attributes allowed on ordinary Execution/Evidence spans."""

    schema_version: Literal[EXECUTION_EVIDENCE_TRACE_SCHEMA_VERSION] = (
        EXECUTION_EVIDENCE_TRACE_SCHEMA_VERSION
    )
    node_kind: ExecutionEvidenceNodeKind
    execution_mode: ExecutionMode
    execution_round: int = Field(ge=1)
    superstep: int = Field(ge=0)
    attempt: int = Field(ge=1)
    object_ref: str | None = Field(default=None, pattern=_SAFE_REF_PATTERN)
    object_hash: str | None = Field(default=None, pattern=r"^sha256:[0-9a-f]{64}$")
    reason_codes: str | None = Field(default=None, pattern=_SAFE_REASON_PATTERN)
    item_count: int = Field(default=0, ge=0)
    used_calls: int = Field(default=0, ge=0)
    max_calls: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _usage_is_bounded(self) -> "ExecutionEvidenceSpanProjection":
        if self.used_calls > self.max_calls:
            raise ValueError("trace used_calls cannot exceed max_calls")
        return self


class OrchestrationGraphNode(ContractModel):
    node_id: ContractId
    parent_node_ids: tuple[ContractId, ...] = ()
    kind: ExecutionEvidenceNodeKind
    execution_mode: ExecutionMode
    execution_round: int = Field(ge=1)
    superstep: int = Field(ge=0)
    attempt: int = Field(ge=1)
    started_at: datetime
    completed_at: datetime
    duration_ms: int = Field(ge=0)
    status: TraceStatus
    object_ref: str | None = Field(default=None, pattern=_SAFE_REF_PATTERN)
    object_hash: str | None = Field(default=None, pattern=r"^sha256:[0-9a-f]{64}$")
    reason_codes: tuple[NonEmptyStr, ...] = ()
    item_count: int = Field(default=0, ge=0)
    used_calls: int = Field(default=0, ge=0)
    max_calls: int = Field(default=0, ge=0)

    @field_validator("started_at", "completed_at")
    @classmethod
    def _times_are_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("graph node timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _node_is_temporally_closed(self) -> "OrchestrationGraphNode":
        if self.completed_at < self.started_at:
            raise ValueError("graph node completed_at precedes started_at")
        if self.used_calls > self.max_calls:
            raise ValueError("graph node call usage exceeds budget")
        return self


class OrchestrationGraphEdge(ContractModel):
    source_node_id: ContractId
    target_node_id: ContractId
    edge_kind: Literal["control", "dependency"]


class ExecutionRoundSummary(ContractModel):
    execution_round: int = Field(ge=1)
    execution_mode: ExecutionMode
    node_count: int = Field(ge=1)
    started_at: datetime
    completed_at: datetime
    duration_ms: int = Field(ge=0)


class OrchestrationGraphView(ContractModel):
    schema_version: Literal[ORCHESTRATION_GRAPH_VIEW_SCHEMA_VERSION] = (
        ORCHESTRATION_GRAPH_VIEW_SCHEMA_VERSION
    )
    graph_id: ContractId
    request_ref: RequestRef
    orchestration_runtime: NonEmptyStr
    state_revision: int = Field(ge=1)
    nodes: tuple[OrchestrationGraphNode, ...] = Field(min_length=1)
    edges: tuple[OrchestrationGraphEdge, ...] = ()
    execution_rounds: tuple[ExecutionRoundSummary, ...] = Field(min_length=1)
    critical_path_ms: int = Field(ge=0)

    @model_validator(mode="after")
    def _graph_is_closed(self) -> "OrchestrationGraphView":
        node_ids = [item.node_id for item in self.nodes]
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("graph node ids must be unique")
        known = set(node_ids)
        edge_keys = [
            (item.source_node_id, item.target_node_id, item.edge_kind) for item in self.edges
        ]
        if len(edge_keys) != len(set(edge_keys)):
            raise ValueError("graph edges must be unique")
        if any(
            item.source_node_id not in known or item.target_node_id not in known
            for item in self.edges
        ):
            raise ValueError("graph edge references an unknown node")
        return self

    @property
    def graph_hash(self) -> str:
        return canonical_sha256(self)


class ExecutionEvidenceTraceRecorder:
    """Append actual typed spans; sink failures are deliberately non-authoritative."""

    def __init__(
        self,
        sink: ObservabilitySink,
        *,
        request_ref: RequestRef,
        orchestration_runtime: str,
        release_id: str | None,
        root_parent_span_id: str | None = None,
        enabled: bool = True,
    ) -> None:
        self._sink = sink
        self._request_ref = request_ref
        self._runtime = orchestration_runtime
        self._release_id = release_id
        self._root_parent_span_id = root_parent_span_id
        self._enabled = enabled
        self._spans: list[SpanRecord] = []
        self._last_phase_span_id: str | None = None
        self._call_span_ids: dict[tuple[int, str], str] = {}

    @property
    def spans(self) -> tuple[SpanRecord, ...]:
        return tuple(self._spans)

    @property
    def last_phase_span_id(self) -> str | None:
        return self._last_phase_span_id

    def record_stage(
        self,
        kind: ExecutionEvidenceNodeKind,
        *,
        started_at: datetime,
        completed_at: datetime,
        duration_ms: int,
        status: TraceStatus = "ok",
        execution_mode: ExecutionMode = "initial",
        execution_round: int = 1,
        superstep: int = 0,
        attempt: int = 1,
        object_ref: str | None = None,
        object_hash: str | None = None,
        reason_codes: tuple[str, ...] = (),
        item_count: int = 0,
        used_calls: int = 0,
        max_calls: int = 0,
        parent_span_ids: tuple[str, ...] | None = None,
        make_phase_parent: bool = True,
    ) -> SpanRecord | None:
        if not self._enabled:
            return None
        parents = parent_span_ids
        if parents is None:
            default_parent = self._last_phase_span_id or self._root_parent_span_id
            parents = (default_parent,) if default_parent is not None else ()
        projection = ExecutionEvidenceSpanProjection(
            node_kind=kind,
            execution_mode=execution_mode,
            execution_round=execution_round,
            superstep=superstep,
            attempt=attempt,
            object_ref=object_ref,
            object_hash=(f"sha256:{object_hash}" if object_hash else None),
            reason_codes=("|".join(reason_codes) if reason_codes else None),
            item_count=item_count,
            used_calls=used_calls,
            max_calls=max_calls,
        )
        record = SpanRecord(
            trace_id=self._request_ref.trace_id,
            span_id=new_span_id(),
            parent_span_id=(parents[0] if parents else None),
            linked_parent_span_ids=tuple(parents[1:]),
            name=_SPAN_NAME_BY_KIND[kind],
            start_ts=started_at.isoformat(),
            end_ts=completed_at.isoformat(),
            duration_ms=duration_ms,
            status=status,
            attributes=projection.model_dump(mode="json", exclude_none=True),
            release_id=self._release_id,
        )
        self._spans.append(record)
        if make_phase_parent:
            self._last_phase_span_id = record.span_id
        try:
            self._sink.record_span(record)
        except Exception:
            pass
        return record

    def record_execution_batch(
        self,
        plan: ExecutionPlan,
        batch: ExecutionResultBatch,
        *,
        dependency_plan: ExecutionPlan | None = None,
    ) -> SpanRecord | None:
        """Project real tool metrics and DAG dependencies, then seal the Batch."""

        mode: ExecutionMode = (
            "bounded_delta" if batch.execution_mode == "bounded_delta" else "initial"
        )
        plan_parent = self._last_phase_span_id or self._root_parent_span_id
        results = {item.node_ref.node_id: item for item in batch.results}
        dependency_nodes = {item.node_id: item for item in (dependency_plan or plan).nodes}
        pending = {item.node_id: item for item in plan.nodes if item.node_id in results}
        while pending:
            progressed = False
            for node_id, node in tuple(pending.items()):
                declared_dependencies = dependency_nodes.get(node_id, node).depends_on
                current_dependencies = [item for item in declared_dependencies if item in pending]
                if current_dependencies:
                    continue
                self._record_capability_result(
                    node,
                    results[node_id],
                    batch,
                    declared_dependencies=declared_dependencies,
                    plan_parent=plan_parent,
                    execution_mode=mode,
                )
                del pending[node_id]
                progressed = True
            if not progressed:
                # A validated plan should make this impossible.  Preserve a safe
                # failure node rather than inventing dependency edges.
                for node_id, node in tuple(pending.items()):
                    self._record_capability_result(
                        node,
                        results[node_id],
                        batch,
                        declared_dependencies=(),
                        plan_parent=plan_parent,
                        execution_mode=mode,
                        extra_reason_codes=("TRACE_DEPENDENCY_UNRESOLVED",),
                    )
                    del pending[node_id]

        terminal_parents = tuple(
            self._call_span_ids[(batch.execution_round, node.node_id)]
            for node in plan.nodes
            if (batch.execution_round, node.node_id) in self._call_span_ids
            and not any(node.node_id in item.depends_on for item in plan.nodes)
        )
        return self.record_stage(
            "batch_sealing",
            started_at=batch.started_at,
            completed_at=batch.completed_at,
            duration_ms=max(
                0,
                int((batch.completed_at - batch.started_at).total_seconds() * 1000),
            ),
            status=_batch_status(batch.status),
            execution_mode=mode,
            execution_round=batch.execution_round,
            superstep=batch.superstep,
            object_ref=f"execution-batch:{batch.batch_id}",
            object_hash=batch.batch_hash,
            reason_codes=batch.failure_summary.reason_codes,
            item_count=batch.content_summary.item_count,
            used_calls=batch.budget_usage.used_calls,
            max_calls=batch.budget_usage.max_calls,
            parent_span_ids=terminal_parents or ((plan_parent,) if plan_parent else ()),
        )

    def _record_capability_result(
        self,
        node,
        result,
        batch: ExecutionResultBatch,
        *,
        declared_dependencies,
        plan_parent: str | None,
        execution_mode: ExecutionMode,
        extra_reason_codes: tuple[str, ...] = (),
    ) -> None:
        dependency_parents = tuple(
            parent
            for dependency in declared_dependencies
            if (
                parent := self._latest_call_span_id(
                    dependency,
                    at_or_before_round=batch.execution_round,
                )
            )
            is not None
        )
        parents = dependency_parents or ((plan_parent,) if plan_parent else ())
        error_reason = (result.error.code,) if result.error is not None else ()
        span = self.record_stage(
            "capability_execution",
            started_at=result.execution_metrics.started_at,
            completed_at=result.execution_metrics.completed_at,
            duration_ms=result.execution_metrics.duration_ms,
            status=_tool_status(result.status),
            execution_mode=execution_mode,
            execution_round=batch.execution_round,
            superstep=result.node_ref.superstep,
            attempt=result.node_ref.attempt,
            object_ref=f"tool-result:{result.tool_call_id}",
            object_hash=result.envelope_hash,
            reason_codes=tuple(dict.fromkeys((*error_reason, *extra_reason_codes))),
            item_count=result.payload_descriptor.item_count,
            used_calls=1,
            max_calls=batch.budget_usage.max_calls,
            parent_span_ids=parents,
            make_phase_parent=False,
        )
        if span is not None:
            self._call_span_ids[(batch.execution_round, node.node_id)] = span.span_id

    def _latest_call_span_id(
        self,
        node_id: str,
        *,
        at_or_before_round: int,
    ) -> str | None:
        candidates = [
            (execution_round, span_id)
            for (execution_round, candidate_node_id), span_id in self._call_span_ids.items()
            if candidate_node_id == node_id and execution_round <= at_or_before_round
        ]
        return max(candidates, default=(0, None))[1]

    def build_graph(self, *, state_revision: int) -> OrchestrationGraphView:
        if not self._spans:
            raise ValueError("cannot build an empty Execution/Evidence graph")
        nodes = tuple(_graph_node(item) for item in self._spans)
        known = {item.node_id for item in nodes}
        nodes_by_id = {item.node_id: item for item in nodes}
        edges = tuple(
            OrchestrationGraphEdge(
                source_node_id=parent,
                target_node_id=node.node_id,
                edge_kind=(
                    "dependency"
                    if node.kind == "capability_execution"
                    and nodes_by_id[parent].kind == "capability_execution"
                    else "control"
                ),
            )
            for node in nodes
            for parent in node.parent_node_ids
            if parent in known
        )
        rounds = _round_summaries(nodes)
        fingerprint = canonical_sha256(
            {
                "request_ref": self._request_ref.model_dump(mode="json"),
                "runtime": self._runtime,
                "span_ids": tuple(item.node_id for item in nodes),
            }
        )
        return OrchestrationGraphView(
            graph_id=f"orchestration-graph-{fingerprint[:24]}",
            request_ref=self._request_ref,
            orchestration_runtime=self._runtime,
            state_revision=state_revision,
            nodes=nodes,
            edges=edges,
            execution_rounds=rounds,
            critical_path_ms=_critical_path_ms(nodes, edges),
        )


def artifact_ref_token(prefix: str, value: ArtifactRef) -> tuple[str, str]:
    return f"{prefix}:{value.artifact_id}.{value.revision}", value.artifact_hash


def _graph_node(record: SpanRecord) -> OrchestrationGraphNode:
    projection = ExecutionEvidenceSpanProjection.model_validate(record.attributes)
    return OrchestrationGraphNode(
        node_id=record.span_id,
        parent_node_ids=tuple(
            item
            for item in (record.parent_span_id, *record.linked_parent_span_ids)
            if item is not None
        ),
        kind=projection.node_kind,
        execution_mode=projection.execution_mode,
        execution_round=projection.execution_round,
        superstep=projection.superstep,
        attempt=projection.attempt,
        started_at=datetime.fromisoformat(record.start_ts),
        completed_at=datetime.fromisoformat(record.end_ts),
        duration_ms=record.duration_ms,
        status=record.status,
        object_ref=projection.object_ref,
        object_hash=projection.object_hash,
        reason_codes=(tuple(projection.reason_codes.split("|")) if projection.reason_codes else ()),
        item_count=projection.item_count,
        used_calls=projection.used_calls,
        max_calls=projection.max_calls,
    )


def _round_summaries(
    nodes: tuple[OrchestrationGraphNode, ...],
) -> tuple[ExecutionRoundSummary, ...]:
    values = []
    for execution_round in sorted({item.execution_round for item in nodes}):
        members = [item for item in nodes if item.execution_round == execution_round]
        started_at = min(item.started_at for item in members)
        completed_at = max(item.completed_at for item in members)
        execution_members = [
            item for item in members if item.kind in {"capability_execution", "batch_sealing"}
        ]
        modes = {item.execution_mode for item in (execution_members or members)}
        mode: ExecutionMode = "bounded_delta" if "bounded_delta" in modes else next(iter(modes))
        values.append(
            ExecutionRoundSummary(
                execution_round=execution_round,
                execution_mode=mode,
                node_count=len(members),
                started_at=started_at,
                completed_at=completed_at,
                duration_ms=max(
                    0,
                    int((completed_at - started_at).total_seconds() * 1000),
                ),
            )
        )
    return tuple(values)


def _critical_path_ms(
    nodes: tuple[OrchestrationGraphNode, ...],
    edges: tuple[OrchestrationGraphEdge, ...],
) -> int:
    durations = {item.node_id: item.duration_ms for item in nodes}
    parents: dict[str, set[str]] = {item.node_id: set() for item in nodes}
    for edge in edges:
        parents[edge.target_node_id].add(edge.source_node_id)
    memo: dict[str, int] = {}

    def length(node_id: str, visiting: set[str]) -> int:
        if node_id in memo:
            return memo[node_id]
        if node_id in visiting:
            raise ValueError("Execution/Evidence graph contains a cycle")
        next_visiting = {*visiting, node_id}
        parent_length = max(
            (length(parent, next_visiting) for parent in parents[node_id]),
            default=0,
        )
        memo[node_id] = parent_length + durations[node_id]
        return memo[node_id]

    return max(length(node_id, set()) for node_id in durations)


def _tool_status(status: str) -> TraceStatus:
    if status in {"ok", "empty"}:
        return "ok"
    if status == "denied":
        return "denied"
    if status in {"cancelled", "skipped"}:
        return "skipped"
    return "error"


def _batch_status(status: str) -> TraceStatus:
    if status == "completed":
        return "ok"
    if status == "denied":
        return "denied"
    if status == "cancelled":
        return "skipped"
    return "error"
