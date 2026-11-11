"""Request-local planning binding and the unchanged trusted synthetic input scope.

The separate local business adapter requires its own flag and current approval.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import TYPE_CHECKING

from app.application.orchestration.artifact_resolver import (
    ArtifactResolverError,
    BoundArtifactResolverV3,
)
from app.application.execution.execution_loop_budget import ExecutionLoopBudgetV1
from app.application.execution.governed_analytics_execution_input_v2 import (
    GovernedAnalyticsExecutionInputV2,
)
from app.application.model_access.model_request_runtime import ModelCallSources
from app.application.access.network_policy_service import NetworkPolicyError
from app.application.execution.synthetic_planning_producer import BuiltinSyntheticSalesProducer
from app.domain.agent_run.execution_loop import (
    ExecutionLoopAnchorV1,
    ExecutionLoopBudgetSnapshotV1,
    ExecutionPlannerRequestV1,
    ExecutionPlanningErrorV1,
    ExecutionStepProposalV1,
    PLANNING_METRIC_IDS,
    PLANNING_MODEL_PURPOSE,
)
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_result import RequestRef, ScopeGrantRef
from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.network_policy.contracts import (
    EgressCallV1,
    ResolvedNetworkContextV1,
    SourceAuthorizationV1,
    SourceVersionRefV1,
    SyntheticPlanningInputV1,
    BusinessPlanningInputV1,
)
from app.domain.query_routing.hashing import canonical_sha256

if TYPE_CHECKING:
    from app.application.execution.business_planning_inputs import BusinessPlanningModelScope
    from app.application.orchestration.orchestration_runtime import OrchestrationRuntimeV2


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class _ActivePlanningInput:
    scope: ExecutionPlanningModelScope | BusinessPlanningModelScope
    request: ExecutionPlannerRequestV1
    prompt: str
    input: SyntheticPlanningInputV1 | BusinessPlanningInputV1


_active: ContextVar[_ActivePlanningInput | None] = ContextVar(
    "execution_planning_input", default=None
)


def current_execution_planning_scope() -> (
    ExecutionPlanningModelScope | BusinessPlanningModelScope | None
):
    current = _active.get()
    return current.scope if current is not None else None


@dataclass(frozen=True, kw_only=True)
class ExecutionPlanningModelScope:
    producer: BuiltinSyntheticSalesProducer
    root_input: GovernedAnalyticsExecutionInputV2
    context: ResolvedNetworkContextV1
    max_call_seconds: int
    now: Callable[[], datetime] = field(default=_utc_now, repr=False, compare=False)

    @property
    def metric_ids(self) -> tuple[str, ...]:
        return tuple(ref.metric_id for ref in self.root_input.query_spec.metric_refs)

    def __post_init__(self) -> None:
        if type(self.producer) is not BuiltinSyntheticSalesProducer:
            raise NetworkPolicyError("egress_source_denied")
        if type(self.max_call_seconds) is not int or not 1 <= self.max_call_seconds <= 600:
            raise ValueError("planning requires the published binding timeout")
        root = GovernedAnalyticsExecutionInputV2.model_validate(self.root_input.model_dump())
        context = ResolvedNetworkContextV1.model_validate(self.context.model_dump())
        object.__setattr__(self, "root_input", root)
        object.__setattr__(self, "context", context)
        self._require_context()

    def _require_context(self) -> None:
        root, context = self.root_input, self.context
        grant, anchor = root.scope_grant, self.producer.anchor
        if (
            context.request_id != grant.request_id
            or context.trace_id != grant.trace_id
            or context.actor_id != grant.actor_id
            or context.authorization_revision != grant.authorization_revision
            or context.data_profile_version != grant.data_profile_version
            or context.source_binding_version != grant.source_binding_version
            or context.release_id != root.runtime_lineage.release_id
            or anchor.request_ref.request_id != grant.request_id
            or anchor.request_ref.trace_id != grant.trace_id
            or anchor.request_ref.actor_id != grant.actor_id
            or anchor.request_ref.workspace != grant.workspace
            or anchor.request_ref.query_envelope_hash != root.query_envelope_ref.artifact_hash
            or anchor.scope_grant_ref != grant.to_execution_ref()
            or canonical_sha256(anchor.directive_ref)
            != canonical_sha256(root.analysis_directive.to_ref())
            or anchor.runtime_lineage_ref != root.runtime_lineage
        ):
            raise NetworkPolicyError("network_context_changed", 409)

    def _require_request(self, request: ExecutionPlannerRequestV1) -> ExecutionPlannerRequestV1:
        self._require_context()
        if type(request) is not ExecutionPlannerRequestV1:
            raise NetworkPolicyError("egress_source_denied")
        try:
            request = ExecutionPlannerRequestV1.model_validate(request.model_dump())
            self.producer.require_request(self.root_input, request)
            for observation in request.observations:
                self.producer.require_observation(observation)
        except (ValueError, ArtifactResolverError):
            raise NetworkPolicyError("egress_source_denied") from None
        spec = self.root_input.query_spec
        if (
            len(spec.metric_refs) != 1
            or spec.metric_refs[0].metric_id not in PLANNING_METRIC_IDS
            or tuple(ref.dimension_id for ref in spec.dimension_refs) != ("sales_month",)
            or isinstance(spec.period_start, datetime)
            or isinstance(spec.period_end_exclusive, datetime)
            or self.root_input.report_window is not None
            or any(observation.data_origin != "synthetic" for observation in request.observations)
        ):
            raise NetworkPolicyError("egress_source_denied")
        now = self.now()
        if now.utcoffset() is None or not self.producer.anchor.started_at <= now < self._deadline():
            raise NetworkPolicyError("egress_budget_exceeded")
        return request

    def _deadline(self) -> datetime:
        grant = self.root_input.scope_grant
        values = [self.producer.anchor.deadline_at, grant.expires_at]
        if grant.authorization_revalidate_at is not None:
            values.append(grant.authorization_revalidate_at)
        return min(values)

    def build_prompt(self, request: ExecutionPlannerRequestV1) -> str:
        request = self._require_request(request)
        root, anchor = self.root_input, self.producer.anchor
        spec, directive, budget = root.query_spec, root.analysis_directive, request.budget
        payload = {
            "input_status": "synthetic_unverified_not_evidence",
            "analysis_kind": directive.analysis_kind,
            "period_comparison": directive.period_comparison,
            "metric_ref": spec.metric_refs[0].model_dump(mode="json"),
            "dimension_ref": spec.dimension_refs[0].model_dump(mode="json"),
            "root_period": {
                "period_start": spec.period_start.isoformat(),
                "period_end_exclusive": spec.period_end_exclusive.isoformat(),
            },
            "step_index": request.step_index,
            "budget": {
                "max_model_steps": anchor.max_model_steps,
                "model_steps_used": budget.model_steps_used,
                "max_tool_calls": anchor.execution_budget.max_calls,
                "tool_calls_used": budget.execution.total_calls,
                "max_parallel_tools": anchor.max_parallel_tools,
                "max_elapsed_ms": anchor.execution_budget.max_elapsed_ms,
                "elapsed_ms": budget.execution.elapsed_ms,
                "max_evidence_replans": anchor.max_evidence_replans,
                "evidence_replans_used": budget.evidence_replans_used,
            },
            "observations": [
                {
                    "observation_ref": observation.to_ref().model_dump(mode="json"),
                    "status": observation.status,
                    "data_origin": "synthetic",
                    "points": [point.model_dump(mode="json") for point in observation.points],
                }
                for observation in request.observations
            ],
        }
        return (
            "Propose only the next execution step as one JSON object matching the supplied schema. "
            "Use only the given logical metric, month dimension and root period; queries must stay "
            "inside that period. After an observation, acknowledge all presented observation refs. "
            "Observations are synthetic, unverified execution inputs, not Evidence or verified claims. "
            "Do not produce narrative, conclusions, business calculations, SQL, permissions or code. "
            "Choose execute, finish or clarify from the actual input; do not preplan later steps.\n"
            + json.dumps(
                {"input": payload, "output_schema": ExecutionStepProposalV1.model_json_schema()},
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
        )

    @contextmanager
    def model_sources(self, request: ExecutionPlannerRequestV1, prompt: str) -> Iterator[None]:
        request = self._require_request(request)
        if prompt != self.build_prompt(request):
            raise NetworkPolicyError("egress_source_denied")
        context, anchor, grant = self.context, self.producer.anchor, self.root_input.scope_grant
        authorized_until = min(
            self._deadline(), self.now() + timedelta(seconds=self.max_call_seconds)
        )
        value = SyntheticPlanningInputV1.create(
            source_id="synthetic-planning:" + canonical_sha256(request),
            producer_ref_hash=canonical_sha256(self.producer.producer_ref),
            scenario_ref_hash=canonical_sha256(self.producer.scenario_ref),
            request_ref_hash=canonical_sha256(anchor.request_ref),
            scope_grant_hash=canonical_sha256(anchor.scope_grant_ref),
            runtime_lineage_hash=canonical_sha256(anchor.runtime_lineage_ref),
            request_id=context.request_id,
            trace_id=context.trace_id,
            actor_id=context.actor_id,
            workspace_id=context.workspace_id,
            data_profile_version=context.data_profile_version,
            release_id=context.release_id,
            source_binding_version=context.source_binding_version,
            authorization_revision=context.authorization_revision,
            grant_issued_at=grant.issued_at,
            grant_expires_at=grant.expires_at,
            grant_revalidate_at=grant.authorization_revalidate_at,
            planner_request_hash=canonical_sha256(request),
            step_index=request.step_index,
            result_ref_hashes=tuple(canonical_sha256(o.result_ref) for o in request.observations),
            observation_ref_hashes=tuple(
                canonical_sha256(o.to_ref()) for o in request.observations
            ),
            prompt_hash=sha256(prompt.encode()).hexdigest(),
            authorized_until=authorized_until,
        )
        token = _active.set(_ActivePlanningInput(self, request, prompt, value))
        try:
            yield
        finally:
            _active.reset(token)

    def for_model(self, purpose: str, evidence=None) -> ModelCallSources:
        current = _active.get()
        if (
            purpose != PLANNING_MODEL_PURPOSE
            or evidence is not None
            or current is None
            or current.scope is not self
        ):
            raise NetworkPolicyError("egress_source_denied")
        self._require_request(current.request)
        if self.now() >= current.input.authorized_until:
            raise NetworkPolicyError("egress_budget_exceeded")
        anchor = self.producer.anchor
        if (
            current.input.producer_ref_hash != canonical_sha256(self.producer.producer_ref)
            or current.input.scenario_ref_hash != canonical_sha256(self.producer.scenario_ref)
            or current.input.request_ref_hash != canonical_sha256(anchor.request_ref)
            or current.input.scope_grant_hash != canonical_sha256(anchor.scope_grant_ref)
            or current.input.runtime_lineage_hash != canonical_sha256(anchor.runtime_lineage_ref)
        ):
            raise NetworkPolicyError("source_version_changed", 409)
        source = current.input.source
        return ModelCallSources(
            input_sources=(source,),
            synthetic_planning_inputs=(current.input,),
            synthetic_sources=(
                SourceAuthorizationV1(
                    source=source,
                    in_request_scope=True,
                    currently_readable=True,
                    lineage_resolved=True,
                ),
            ),
        )

    def require_call(self, call: EgressCallV1, source: SourceVersionRefV1) -> bool:
        current = _active.get()
        trusted = self.for_model(PLANNING_MODEL_PURPOSE)
        if (
            current is None
            or call.context != self.context
            or call.binding.purpose != PLANNING_MODEL_PURPOSE
            or call.synthetic_planning is None
            or call.synthetic_planning.context != self.context
            or call.synthetic_planning.binding != call.binding
            or call.synthetic_planning.input != current.input
            or source != current.input.source
            or call.input_sources != trusted.input_sources
            or call.input_text.get_secret_value() != current.prompt
            or sha256(call.input_text.get_secret_value().encode()).hexdigest()
            != current.input.prompt_hash
            or current.input.authorized_until > call.deadline
        ):
            raise NetworkPolicyError("egress_source_denied")
        return True


@dataclass(frozen=True, kw_only=True)
class ExecutionPlanningRequestBinding:
    """Server-only request wiring; it never grants a model input permission."""

    request_ref: RequestRef
    query_envelope_ref: VersionedArtifactRefV1
    scope_grant_ref: ScopeGrantRef
    context: ResolvedNetworkContextV1
    scope_factory: Callable[
        [GovernedAnalyticsExecutionInputV2, ExecutionLoopAnchorV1, BoundArtifactResolverV3],
        ExecutionPlanningModelScope | BusinessPlanningModelScope,
    ]
    authorize: Callable[[], None]
    now: Callable[[], datetime] = field(default=_utc_now, repr=False, compare=False)

    def __post_init__(self) -> None:
        for name, model in (
            ("request_ref", RequestRef),
            ("query_envelope_ref", VersionedArtifactRefV1),
            ("scope_grant_ref", ScopeGrantRef),
            ("context", ResolvedNetworkContextV1),
        ):
            object.__setattr__(self, name, model.model_validate(getattr(self, name).model_dump()))
        request, query, grant, context = (
            self.request_ref,
            self.query_envelope_ref,
            self.scope_grant_ref,
            self.context,
        )
        if (
            query.artifact_schema_version not in {"query-envelope.v1", "query-envelope.v3"}
            or query.artifact_hash != request.query_envelope_hash
            or (context.request_id, context.trace_id, context.actor_id)
            != (request.request_id, request.trace_id, request.actor_id)
            or context.authorization_revision != grant.authorization_revision
            or grant.scope_outcome == "denied"
            or not callable(self.scope_factory)
            or not callable(self.authorize)
        ):
            raise ExecutionPlanningErrorV1("DYNAMIC_PLANNER_REQUEST_BINDING_INVALID")

    def require_current_authorization(self) -> None:
        if current_execution_planning_request_binding() is not self:
            raise ExecutionPlanningErrorV1("DYNAMIC_PLANNER_REQUEST_BINDING_REQUIRED")
        grant, now = self.scope_grant_ref, self.now()
        if (
            now.utcoffset() is None
            or not grant.issued_at <= now < grant.expires_at
            or grant.authorization_revalidate_at is not None
            and now >= grant.authorization_revalidate_at
        ):
            raise PermissionError("execution planning request authorization expired")
        self.authorize()

    def require_admission(
        self,
        *,
        query_envelope_ref: VersionedArtifactRefV1,
        scope_grant_ref: ScopeGrantRef,
        context: ResolvedNetworkContextV1 | None,
        request_ref: RequestRef | None = None,
    ) -> None:
        if (
            context != self.context
            or context is None
            or query_envelope_ref != self.query_envelope_ref
            or scope_grant_ref != self.scope_grant_ref
            or request_ref is not None
            and request_ref != self.request_ref
        ):
            raise ExecutionPlanningErrorV1("DYNAMIC_PLANNER_REQUEST_BINDING_INVALID")
        self.require_current_authorization()

    def validate_execution_input(
        self,
        *,
        root_input: GovernedAnalyticsExecutionInputV2,
        anchor: ExecutionLoopAnchorV1,
        artifacts: BoundArtifactResolverV3,
        budget: ExecutionLoopBudgetV1,
        cancellation: ExecutionCancellation,
    ) -> tuple[
        GovernedAnalyticsExecutionInputV2, ExecutionLoopAnchorV1, ExecutionLoopBudgetSnapshotV1
    ]:
        """Validate server-owned input without constructing a source or granting a permit.

        This is admission, not a reusable authorization receipt. Consumers must
        still validate their source and recheck authorization at each model/tool call.
        """
        self.require_current_authorization()
        root = GovernedAnalyticsExecutionInputV2.model_validate(root_input.model_dump())
        anchor = ExecutionLoopAnchorV1.model_validate(anchor.model_dump())
        self.require_admission(
            query_envelope_ref=root.query_envelope_ref,
            scope_grant_ref=root.scope_grant.to_execution_ref(),
            context=self.context,
            request_ref=anchor.request_ref,
        )
        if (
            anchor.scope_grant_ref != self.scope_grant_ref
            or anchor.runtime_lineage_ref != root.runtime_lineage
            or anchor.directive_ref.ref_hash != root.analysis_directive.to_ref().ref_hash
            or (
                anchor.root_plan_ref.route_plan_id,
                anchor.root_plan_ref.route_plan_revision,
                anchor.root_plan_ref.route_plan_hash,
            )
            != (
                root.route_plan_ref.artifact_id,
                root.route_plan_ref.revision,
                root.route_plan_ref.artifact_hash,
            )
            or (
                root.scope_grant.request_id,
                root.scope_grant.trace_id,
                root.scope_grant.actor_id,
                root.scope_grant.workspace,
            )
            != (
                self.request_ref.request_id,
                self.request_ref.trace_id,
                self.request_ref.actor_id,
                self.request_ref.workspace,
            )
            or type(budget) is not ExecutionLoopBudgetV1
        ):
            raise ExecutionPlanningErrorV1("DYNAMIC_PLANNER_REQUEST_BINDING_INVALID")
        try:
            budget.require_anchor(anchor, cancellation)
            stored = artifacts.resolve(
                root.to_ref(),
                expected_kind="governed-analytics-execution-input.v2",
                expected_type=GovernedAnalyticsExecutionInputV2,
            )
            artifacts.resolve(
                VersionedArtifactRefV1(
                    artifact_id=anchor.root_plan_ref.execution_plan_id,
                    artifact_schema_version="execution-plan.v1",
                    revision=anchor.root_plan_ref.execution_plan_revision,
                    artifact_hash=anchor.root_plan_ref.execution_plan_hash,
                ),
                expected_kind="execution-plan.v1",
                expected_type=ExecutionPlan,
            )
        except (ValueError, ArtifactResolverError):
            raise ExecutionPlanningErrorV1("DYNAMIC_PLANNER_REQUEST_BINDING_INVALID") from None
        if stored != root:
            raise ExecutionPlanningErrorV1("DYNAMIC_PLANNER_REQUEST_BINDING_INVALID")
        if cancellation.is_cancelled:
            raise ExecutionPlanningErrorV1("DYNAMIC_PLANNER_CANCELLED")
        snapshot = budget.snapshot()
        if snapshot.execution.state != "active":
            raise ExecutionPlanningErrorV1("DYNAMIC_PLANNER_BUDGET_EXHAUSTED")
        if (
            snapshot.execution.total_calls
            or snapshot.model_steps_used
            or snapshot.evidence_replans_used
        ):
            raise ExecutionPlanningErrorV1("DYNAMIC_PLANNER_REQUEST_BINDING_INVALID")
        return root, anchor, snapshot

    def prepare(
        self,
        *,
        root_input: GovernedAnalyticsExecutionInputV2,
        anchor: ExecutionLoopAnchorV1,
        artifacts: BoundArtifactResolverV3,
        budget: ExecutionLoopBudgetV1,
        cancellation: ExecutionCancellation,
        business_inputs_enabled: bool = False,
        runtime: OrchestrationRuntimeV2 | None = None,
    ) -> tuple[ExecutionPlanningModelScope | BusinessPlanningModelScope, OrchestrationRuntimeV2]:
        """Rebind actual compiler output before using the existing native scheduler."""
        root, anchor, snapshot = self.validate_execution_input(
            root_input=root_input,
            anchor=anchor,
            artifacts=artifacts,
            budget=budget,
            cancellation=cancellation,
        )
        scope = self.scope_factory(root, anchor, artifacts)
        from app.application.execution.business_planning_inputs import BusinessPlanningModelScope

        business = type(scope) is BusinessPlanningModelScope
        if business:
            if business_inputs_enabled is not True or runtime is None:
                raise ExecutionPlanningErrorV1("DYNAMIC_PLANNER_BUSINESS_INPUT_DISABLED")
            scope.require_current_approval()
        if (
            (not business and type(scope) is not ExecutionPlanningModelScope)
            or (not business and type(scope.producer) is not BuiltinSyntheticSalesProducer)
            or scope.root_input.to_ref() != root.to_ref()
            or (scope.anchor if business else scope.producer.anchor).to_ref() != anchor.to_ref()
            or scope.context != self.context
            or (business and scope.artifacts is not artifacts)
        ):
            raise ExecutionPlanningErrorV1("DYNAMIC_PLANNER_REQUEST_BINDING_INVALID")
        request = ExecutionPlannerRequestV1(
            anchor_ref=anchor.to_ref(),
            directive_ref=anchor.directive_ref,
            catalog_entry_refs=(root.query_spec.query_catalog_ref,),
            step_index=1,
            budget=snapshot,
        )
        # Keep the issued producer/Artifact proof and per-call permit checks authoritative.
        scope.build_prompt(request)
        self.require_current_authorization()
        if business:
            return scope, runtime
        from app.application.orchestration.current_orchestration_runtime import (
            CurrentOrchestrationRuntime,
        )
        from app.application.execution.plan_executor import PlanExecutor

        runtime = CurrentOrchestrationRuntime(
            PlanExecutor([], tools_v2=[scope.producer], clock=self.now), clock=self.now
        )
        return scope, runtime


_request_binding: ContextVar[ExecutionPlanningRequestBinding | None] = ContextVar(
    "execution_planning_request_binding", default=None
)


def current_execution_planning_request_binding() -> ExecutionPlanningRequestBinding | None:
    return _request_binding.get()


@contextmanager
def execution_planning_request_binding(
    binding: ExecutionPlanningRequestBinding,
) -> Iterator[ExecutionPlanningRequestBinding]:
    if type(binding) is not ExecutionPlanningRequestBinding:
        raise ExecutionPlanningErrorV1("DYNAMIC_PLANNER_REQUEST_BINDING_INVALID")
    token = _request_binding.set(binding)
    try:
        binding.require_current_authorization()
        yield binding
    finally:
        _request_binding.reset(token)


def require_execution_planning_request_binding(
    *,
    query_envelope_ref: VersionedArtifactRefV1,
    scope_grant_ref: ScopeGrantRef,
    context: ResolvedNetworkContextV1 | None,
    request_ref: RequestRef | None = None,
) -> ExecutionPlanningRequestBinding:
    binding = current_execution_planning_request_binding()
    if binding is None:
        raise ExecutionPlanningErrorV1("DYNAMIC_PLANNER_REQUEST_BINDING_REQUIRED")
    binding.require_admission(
        query_envelope_ref=query_envelope_ref,
        scope_grant_ref=scope_grant_ref,
        context=context,
        request_ref=request_ref,
    )
    return binding
