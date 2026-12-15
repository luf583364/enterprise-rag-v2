"""Built-in synthetic queries with request-owned, actually issued result proofs.

No constructor accepts business rows, snapshots, credentials or a data loader.
This is an isolated mechanism fixture, never a replacement Oracle executor.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import uuid4

from app.application.execution.agent_tools import ToolExecutionContextV2
from app.application.orchestration.artifact_resolver import (
    BoundArtifactResolverV3,
    VersionedModelArtifactCodec,
)
from app.application.execution.execution_loop_artifact_codecs import execution_loop_artifact_codecs
from app.application.execution.governed_analytics_execution_input_v2 import (
    GovernedAnalyticsExecutionInputV2,
)
from app.application.execution.governed_analytics_tool_v2 import _map_rows_to_payload
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_loop import (
    ExecutionLoopAnchorV1,
    ExecutionPlannerRequestV1,
    ObservationMetricPointV1,
    SafeToolObservationV1,
)
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.agent_run.execution_result import (
    CapabilityRef,
    ExecutionMetrics,
    Freshness,
    NodeRef,
    PolicyProof,
    RequirementBinding,
    SourceProvenance,
    TemporalScope,
)
from app.domain.agent_run.execution_result_v2 import (
    PayloadDescriptorV2,
    ToolResultEnvelopeV2,
    describe_inline_payload_v2,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel


class SyntheticProducerDescriptorV1(ContractModel):
    schema_version: Literal["synthetic-query-producer.v1"] = "synthetic-query-producer.v1"
    artifact_id: Literal["builtin:synthetic-monthly-sales"] = "builtin:synthetic-monthly-sales"
    revision: Literal[1] = 1
    implementation: Literal["builtin-monthly-sales.v1"] = "builtin-monthly-sales.v1"

    def to_ref(self) -> VersionedArtifactRefV1:
        return _ref(self)


class SyntheticSalesDatasetV1(ContractModel):
    schema_version: Literal["synthetic-query-dataset.v1"] = "synthetic-query-dataset.v1"
    artifact_id: str
    revision: Literal[1] = 1
    scenario: Literal["steady", "drop"]
    points: tuple[ObservationMetricPointV1, ...]

    def to_ref(self) -> VersionedArtifactRefV1:
        return _ref(self)


def _ref(value) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=value.artifact_id,
        artifact_schema_version=value.schema_version,
        revision=value.revision,
        artifact_hash=canonical_sha256(value),
    )


def synthetic_planning_artifact_codecs() -> tuple[VersionedModelArtifactCodec, ...]:
    types = (
        (
            SyntheticProducerDescriptorV1,
            "synthetic-query-producer.v1",
            lambda value: value.to_ref(),
        ),
        (SyntheticSalesDatasetV1, "synthetic-query-dataset.v1", lambda value: value.to_ref()),
    )
    return (
        tuple(
            VersionedModelArtifactCodec(
                artifact_kind=schema,
                artifact_schema_version=schema,
                model_type=model,
                ref_type=VersionedArtifactRefV1,
                ref_builder=lambda value, _access, builder=builder: builder(value),
                producer_stages=frozenset({"execution"}),
                consumer_stages=frozenset({"execution"}),
            )
            for model, schema, builder in types
        )
        + execution_loop_artifact_codecs()
    )


class BuiltinSyntheticSalesProducer:
    tool_name = "descriptive_analytics"
    capability_ref = CapabilityRef(
        capability_id="descriptive_analytics",
        capability_version="v2",
        adapter_id="builtin-synthetic-monthly-sales",
        adapter_version="v1",
    )

    def __init__(
        self,
        artifacts: BoundArtifactResolverV3,
        anchor: ExecutionLoopAnchorV1,
        *,
        scenario: Literal["steady", "drop"],
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if scenario not in {"steady", "drop"}:
            raise ValueError("synthetic scenario is not registered")
        self.anchor = ExecutionLoopAnchorV1.model_validate(anchor.model_dump())
        self._clock = clock or (lambda: datetime.now(UTC))
        self._artifacts = artifacts
        self.producer_ref = artifacts.put(
            "synthetic-query-producer.v1", SyntheticProducerDescriptorV1()
        )
        points = []
        for month in range(1, 13):
            start = date(2025, month, 1)
            end = date(2026, 1, 1) if month == 12 else date(2025, month + 1, 1)
            for metric_id, version, unit, multiplier in (
                ("sales_amount_total", "v2", "CNY", 10),
                ("sales_order_count", "v1", "count", 1),
            ):
                value = 100 + month * multiplier
                if scenario == "drop" and month == 10:
                    value //= 5
                points.append(
                    ObservationMetricPointV1(
                        metric_ref={"metric_id": metric_id, "definition_version": version},
                        period_start=start,
                        period_end_exclusive=end,
                        value_decimal=Decimal(value),
                        unit_code=unit,
                    )
                )
        self._dataset = SyntheticSalesDatasetV1(
            artifact_id=f"builtin:synthetic-sales:{scenario}",
            scenario=scenario,
            points=tuple(points),
        )
        self.scenario_ref = artifacts.put("synthetic-query-dataset.v1", self._dataset)
        self.anchor_ref = artifacts.put("execution-loop-anchor.v1", self.anchor)
        self._issued: dict[
            str, tuple[ToolResultEnvelopeV2, tuple[ObservationMetricPointV1, ...]]
        ] = {}

    async def execute_v2(
        self,
        node: ExecutionNode,
        context: ToolExecutionContextV2,
        typed_input: ContractModel,
        runtime_lineage_ref: RuntimeLineageRefV1,
        cancellation: ExecutionCancellation,
        *,
        idempotency_key: str,
        execution_round: int,
        superstep: int,
    ) -> ToolResultEnvelopeV2:
        started = self._clock()
        self._require_live_anchor(started)
        source = GovernedAnalyticsExecutionInputV2.model_validate(typed_input.model_dump())
        binding = context.control.binding
        context.assert_node_authorized(node, at=started)
        if (
            cancellation.is_cancelled
            or len(self._issued) >= 64
            or binding.request_ref != self.anchor.request_ref
            or binding.scope_grant_ref != self.anchor.scope_grant_ref
            or runtime_lineage_ref != self.anchor.runtime_lineage_ref
            or source.runtime_lineage != runtime_lineage_ref
            or source.scope_grant.to_execution_ref() != self.anchor.scope_grant_ref
            or binding.query_spec_ref.ref_hash != source.query_spec.to_ref().ref_hash
            or source.analysis_directive.to_ref().ref_hash != self.anchor.directive_ref.ref_hash
            or source.report_window is not None
            or node.tool_name != self.tool_name
            or context.source_ids != (source.query_spec.source_id,)
        ):
            raise ValueError("synthetic query escaped its original authorized run")
        spec = source.query_spec
        if len(spec.metric_refs) != 1 or tuple(r.dimension_id for r in spec.dimension_refs) != (
            "sales_month",
        ):
            raise ValueError("synthetic query requires one approved monthly metric")
        points = tuple(
            p
            for p in self._dataset.points
            if p.metric_ref == spec.metric_refs[0]
            and spec.period_start <= p.period_start < spec.period_end_exclusive
        )
        if not any(p.metric_ref == spec.metric_refs[0] for p in self._dataset.points):
            raise ValueError("synthetic query metric version is not registered")
        call_id = "synthetic-call:" + uuid4().hex
        provenance = SourceProvenance(
            source_kind="analytics_snapshot",
            source_id=spec.source_id,
            source_version=self.scenario_ref.artifact_hash,
            release_id=runtime_lineage_ref.release_id,
            snapshot_id=self._dataset.artifact_id,
            connector_id=self.capability_ref.adapter_id,
            connector_version="v1",
            data_profile_id=source.data_profile.profile_id,
            data_profile_version=source.data_profile.profile_version,
            retrieved_at=started,
        )
        payload = (
            _map_rows_to_payload(
                source,
                rows=tuple((p.period_start, p.value_decimal) for p in points),
                data_view_id=call_id,
                source_provenance_hash=provenance.provenance_hash,
            )
            if points
            else None
        )
        completed_at = self._clock()
        self._require_live_anchor(completed_at)
        context.assert_node_authorized(node, at=completed_at)
        if cancellation.is_cancelled or not started <= completed_at < self.anchor.deadline_at:
            raise ValueError("synthetic query cancelled or expired")
        result = ToolResultEnvelopeV2(
            tool_call_id=call_id,
            idempotency_key=f"{idempotency_key}:{node.node_id}:attempt-1",
            request_ref=binding.request_ref,
            plan_ref=binding.plan_ref,
            scope_grant_ref=self.anchor.scope_grant_ref,
            runtime_lineage_ref=runtime_lineage_ref,
            node_ref=NodeRef(
                node_id=node.node_id,
                attempt=1,
                execution_round=execution_round,
                superstep=superstep,
            ),
            capability_ref=self.capability_ref,
            status="ok" if points else "empty",
            requirement_bindings=tuple(
                RequirementBinding(
                    requirement_id=requirement_id,
                    evidence_kind=context.control.plan.requirement_types.get(
                        requirement_id, "unspecified"
                    ),
                    subject_refs=source.analysis_directive.subject_refs,
                )
                for requirement_id in node.requirement_ids
            ),
            policy_proof=PolicyProof(
                grant_id=source.scope_grant.grant_id,
                grant_version=source.scope_grant.grant_version,
                grant_hash=source.scope_grant.grant_hash,
                authorized_capability_id=self.tool_name,
                authorized_source_ids=(spec.source_id,),
                authorized_entity_refs=context.entity_refs,
                decision="filtered",
                row_policy_refs=source.scope_grant.row_policy_refs,
                field_policy_refs=source.scope_grant.field_policy_refs,
                output_classification="confidential",
                policy_snapshot_version=runtime_lineage_ref.policy_snapshot_version,
            ),
            provenance=(provenance,),
            entity_refs=context.entity_refs,
            temporal_scope=TemporalScope(
                period_start=spec.period_start,
                period_end=spec.period_end_exclusive - timedelta(days=1),
                timezone=source.timezone,
            ),
            freshness=Freshness(status="not_applicable"),
            payload_descriptor=describe_inline_payload_v2(payload)
            if payload is not None
            else PayloadDescriptorV2(
                payload_kind="analytics_data_view.v1",
                storage_mode="none",
                data_classification="confidential",
                item_count=0,
                content_hash=canonical_sha256(None),
            ),
            payload=payload,
            limitation_codes=("SYNTHETIC_DATA_ONLY", "POLICY_FILTER_COUNTS_UNAVAILABLE"),
            execution_metrics=ExecutionMetrics(
                started_at=started,
                completed_at=completed_at,
                duration_ms=int((completed_at - started).total_seconds() * 1000),
            ),
        )
        if cancellation.is_cancelled:
            raise ValueError("synthetic query cancelled")
        # The scheduler owns final timing; publishing now would freeze the wrong hash.
        ref = result.to_ref()
        actual_points = (
            tuple(
                ObservationMetricPointV1(
                    metric_ref={
                        "metric_id": item.metric_id,
                        "definition_version": item.metric_definition_version,
                    },
                    period_start=item.period_start,
                    period_end_exclusive=item.period_end + timedelta(days=1),
                    value_decimal=item.value_decimal,
                    unit_code=item.unit_code,
                )
                for item in payload.observations
            )
            if payload is not None
            else ()
        )
        self._issued[canonical_sha256(ref)] = (result, actual_points)
        return result

    def _observation(
        self, result_ref: VersionedArtifactRefV1, *, step_index: int
    ) -> SafeToolObservationV1:
        resolved = self._artifacts.resolve(
            result_ref, expected_kind="tool-result.v2", expected_type=ToolResultEnvelopeV2
        )
        issued = self._issued.get(canonical_sha256(result_ref))
        if issued is None or issued[0] != resolved or resolved.node_ref.superstep + 1 != step_index:
            raise ValueError("result was not issued by this synthetic producer and step")
        return SafeToolObservationV1(
            artifact_id=f"synthetic-observation:{resolved.tool_call_id}",
            step_index=step_index,
            result_ref=result_ref,
            status=resolved.status,
            data_origin="synthetic",
            points=issued[1],
        )

    def observe(
        self, result_ref: VersionedArtifactRefV1, *, step_index: int
    ) -> SafeToolObservationV1:
        issued = self._issued.get(canonical_sha256(result_ref))
        if issued is None or issued[0].node_ref.superstep + 1 != step_index:
            raise ValueError("result was not issued by this synthetic producer and step")
        self._artifacts.put("tool-result.v2", issued[0])
        observation = self._observation(result_ref, step_index=step_index)
        self._artifacts.put("safe-tool-observation.v1", observation)
        return observation

    def observe_scheduled_result(
        self,
        result: ToolResultEnvelopeV2,
        *,
        step_index: int,
    ) -> SafeToolObservationV1:
        """Bind the validated scheduler envelope without changing its original ref."""
        result = ToolResultEnvelopeV2.model_validate(result.model_dump())
        self._require_live_anchor(self._clock())
        original = next(
            (
                issued
                for issued in self._issued.values()
                if issued[0].tool_call_id == result.tool_call_id
            ),
            None,
        )
        if (
            original is None
            or result.node_ref.superstep + 1 != step_index
            or canonical_sha256(original[0].model_dump(mode="json", exclude={"execution_metrics"}))
            != canonical_sha256(result.model_dump(mode="json", exclude={"execution_metrics"}))
            or original[0].execution_metrics.model_dump(
                exclude={"started_at", "completed_at", "duration_ms"}
            )
            != result.execution_metrics.model_dump(
                exclude={"started_at", "completed_at", "duration_ms"}
            )
        ):
            raise ValueError("scheduler result changed the signed synthetic query content")
        ref = self._artifacts.put("tool-result.v2", result)
        self._issued.pop(canonical_sha256(original[0].to_ref()))
        self._issued[canonical_sha256(ref)] = (result, original[1])
        return self.observe(ref, step_index=step_index)

    def require_observation(self, observation: SafeToolObservationV1) -> None:
        self._artifacts.resolve(
            self.producer_ref,
            expected_kind="synthetic-query-producer.v1",
            expected_type=SyntheticProducerDescriptorV1,
        )
        dataset = self._artifacts.resolve(
            self.scenario_ref,
            expected_kind="synthetic-query-dataset.v1",
            expected_type=SyntheticSalesDatasetV1,
        )
        actual = self._artifacts.resolve(
            observation.to_ref(),
            expected_kind="safe-tool-observation.v1",
            expected_type=SafeToolObservationV1,
        )
        if (
            dataset != self._dataset
            or actual != observation
            or self._observation(observation.result_ref, step_index=observation.step_index)
            != observation
        ):
            raise ValueError("synthetic observation no longer matches its actual producer result")

    def require_request(
        self,
        root_input: GovernedAnalyticsExecutionInputV2,
        request: ExecutionPlannerRequestV1,
    ) -> None:
        self._require_live_anchor(self._clock())
        root = GovernedAnalyticsExecutionInputV2.model_validate(root_input.model_dump())
        request = ExecutionPlannerRequestV1.model_validate(request.model_dump())
        anchor = self._artifacts.resolve(
            self.anchor_ref,
            expected_kind="execution-loop-anchor.v1",
            expected_type=ExecutionLoopAnchorV1,
        )
        producer = self._artifacts.resolve(
            self.producer_ref,
            expected_kind="synthetic-query-producer.v1",
            expected_type=SyntheticProducerDescriptorV1,
        )
        dataset = self._artifacts.resolve(
            self.scenario_ref,
            expected_kind="synthetic-query-dataset.v1",
            expected_type=SyntheticSalesDatasetV1,
        )
        if (
            anchor != self.anchor
            or producer != SyntheticProducerDescriptorV1()
            or dataset != self._dataset
            or request.anchor_ref != self.anchor_ref
            or request.directive_ref != self.anchor.directive_ref
            or tuple(ref.ref_hash for ref in request.catalog_entry_refs)
            != (root.query_spec.query_catalog_ref.ref_hash,)
            or root.analysis_directive.to_ref().ref_hash != self.anchor.directive_ref.ref_hash
            or root.scope_grant.to_execution_ref() != self.anchor.scope_grant_ref
            or root.runtime_lineage != self.anchor.runtime_lineage_ref
            or root.scope_grant.request_id != self.anchor.request_ref.request_id
            or request.step_index > self.anchor.max_model_steps
            or request.budget.model_steps_used >= self.anchor.max_model_steps
            or request.budget.execution.total_calls > self.anchor.execution_budget.max_calls
            or request.budget.execution.elapsed_ms
            >= int((self.anchor.deadline_at - self.anchor.started_at).total_seconds() * 1000)
        ):
            raise ValueError("planner request escaped its original synthetic run")
        for observation in request.observations:
            self.require_observation(observation)

    def _require_live_anchor(self, at: datetime) -> None:
        revalidate = self.anchor.scope_grant_ref.authorization_revalidate_at
        if (
            at.utcoffset() is None
            or not self.anchor.started_at <= at < self.anchor.deadline_at
            or (revalidate is not None and at >= revalidate)
        ):
            raise ValueError("synthetic run expired or requires fresh authorization")
