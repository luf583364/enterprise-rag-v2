"""Actual synthetic Execution/artifact round trips, never live database/model acceptance."""

import asyncio
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.application.execution.agent_tools import ToolExecutionContextV2
from app.application.orchestration.artifact_resolver import (
    ArtifactAccessContextV3,
    ArtifactResolverError,
    BoundArtifactResolverV3,
    RequestScopedArtifactResolver,
)
from app.application.execution.execution_control_context import (
    bind_execution_plan_v2,
    build_execution_control_context_v2,
)
from app.application.execution.governed_analytics_execution_v2 import _single_node_plan
from app.application.execution.synthetic_planning_producer import (
    BuiltinSyntheticSalesProducer,
    SyntheticSalesDatasetV1,
    synthetic_planning_artifact_codecs,
)
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_loop import (
    ExecutionLoopAnchorV1,
    ExecutionPlannerRequestV1,
    SafeToolObservationV1,
)
from app.domain.agent_run.execution_result import RequestRef
from app.domain.agent_run.execution_result_v2 import ToolResultEnvelopeV2
from app.tests.test_governed_query_candidate_v1 import (
    AMOUNT_QUERY,
    COUNT_QUERY,
    _candidate,
    _compile,
    _root,
)


@dataclass
class Clock:
    value: datetime

    def __call__(self):
        return self.value


def _harness(
    monkeypatch,
    *,
    scenario="steady",
    query_id=AMOUNT_QUERY,
    year=2025,
    revalidate_after=None,
    metric_version=None,
    period_start=None,
    period_end_exclusive=None,
):
    values = _root(
        monkeypatch,
        query_id=query_id,
        metric_version=metric_version,
        time_scope=f"{year}-01-01/{year}-12-31",
        period_start=date(year, 1, 1),
        period_end_exclusive=date(year + 1, 1, 1),
        revalidate_after=revalidate_after,
    )
    catalog, _closure, root_input = values
    child_input, plan = _compile(
        values,
        _candidate(
            root_input,
            period_start=period_start or date(year, 10, 1),
            period_end_exclusive=period_end_exclusive or date(year, 11, 1),
        ),
    )
    root_plan = _single_node_plan(
        execution_input=root_input,
        route_plan_ref=root_input.route_plan_ref,
        item=catalog.resolve_analytics(query_id),
    )
    request_ref = RequestRef(
        request_id=root_input.scope_grant.request_id,
        trace_id=root_input.scope_grant.trace_id,
        actor_id=root_input.scope_grant.actor_id,
        workspace=root_input.scope_grant.workspace,
        agent_run_id="run:synthetic-producer",
        query_envelope_hash=root_input.query_envelope_ref.artifact_hash,
        context_packet_id="context:synthetic-producer",
        context_packet_revision=1,
    )
    clock = Clock(root_input.scope_grant.issued_at + timedelta(seconds=1))

    def control_for(typed, selected_plan):
        authority = dict(
            grant=typed.scope_grant,
            query_spec=typed.query_spec,
            data_profiles=(typed.data_profile,),
            source_bindings=(typed.source_binding,),
            row_policies=typed.row_policy_refs,
            field_policies=typed.field_policy_refs,
        )
        binding = bind_execution_plan_v2(
            selected_plan,
            binding_id=f"binding:{typed.execution_input_id}",
            request_ref=request_ref,
            runtime_ref=typed.runtime_lineage,
            route_plan_id=typed.route_plan_ref.artifact_id,
            route_plan_revision=typed.route_plan_ref.revision,
            route_plan_hash=typed.route_plan_ref.artifact_hash,
            **authority,
        )
        return build_execution_control_context_v2(
            selected_plan,
            context_id=f"control:{typed.execution_input_id}",
            binding=binding,
            validated_at=clock(),
            **authority,
        )

    root_control = control_for(root_input, root_plan)
    control = control_for(child_input, plan)
    anchor = ExecutionLoopAnchorV1(
        artifact_id="anchor:synthetic-producer",
        request_ref=request_ref,
        root_plan_ref=root_control.binding.plan_ref,
        directive_ref=root_input.analysis_directive.to_ref(),
        scope_grant_ref=root_input.scope_grant.to_execution_ref(),
        runtime_lineage_ref=root_input.runtime_lineage,
        execution_budget=dict(max_calls=3, max_elapsed_ms=15000),
        max_model_steps=3,
        max_parallel_tools=2,
        max_evidence_replans=1,
        started_at=clock(),
        deadline_at=clock() + timedelta(seconds=15),
    )
    resolver = RequestScopedArtifactResolver(synthetic_planning_artifact_codecs(), clock=clock)
    artifacts = resolver.bind_v3(
        ArtifactAccessContextV3(
            request_ref=request_ref,
            scope_grant_ref=anchor.scope_grant_ref,
            runtime_lineage_ref=anchor.runtime_lineage_ref,
            stage="execution",
        )
    )
    producer = BuiltinSyntheticSalesProducer(artifacts, anchor, scenario=scenario, clock=clock)
    return SimpleNamespace(
        root_input=root_input,
        child_input=child_input,
        root_plan=root_plan,
        plan=plan,
        root_control=root_control,
        control=control,
        anchor=anchor,
        producer=producer,
        artifacts=artifacts,
        resolver=resolver,
        clock=clock,
        cancellation=ExecutionCancellation(),
        context=ToolExecutionContextV2(
            control=control,
            effective_query="synthetic mechanism verification",
            source_ids=(child_input.query_spec.source_id,),
            entity_refs=control.binding.authorized_entity_ids,
        ),
    )


def _execute(harness, *, step=1, **updates):
    values = dict(
        node=harness.plan.nodes[0],
        context=harness.context,
        typed_input=harness.child_input,
        runtime_lineage_ref=harness.anchor.runtime_lineage_ref,
        cancellation=harness.cancellation,
        idempotency_key=f"synthetic-step:{step}",
        execution_round=1,
        superstep=step - 1,
    )
    return asyncio.run(harness.producer.execute_v2(**(values | updates)))


def _request(harness, *, observations=()):
    step = max(item.step_index for item in observations) + 1 if observations else 1
    calls = len(observations)
    return ExecutionPlannerRequestV1(
        anchor_ref=harness.producer.anchor_ref,
        directive_ref=harness.anchor.directive_ref,
        catalog_entry_refs=(harness.root_input.query_spec.query_catalog_ref,),
        step_index=step,
        observations=observations,
        budget=dict(
            execution=dict(
                total_calls=calls,
                calls_by_tool={"descriptive_analytics": calls} if calls else {},
                elapsed_ms=1,
                state="active",
                reason_code=None,
            ),
            model_steps_used=step - 1,
            evidence_replans_used=0,
        ),
    )


@pytest.mark.parametrize("query_id", [AMOUNT_QUERY, COUNT_QUERY])
def test_actual_execution_artifact_and_observation_round_trip(monkeypatch, query_id):
    h = _harness(monkeypatch, query_id=query_id)
    result = _execute(h)
    observation = h.producer.observe(result.to_ref(), step_index=1)
    resolved = h.artifacts.resolve(
        result.to_ref(),
        expected_kind="tool-result.v2",
        expected_type=ToolResultEnvelopeV2,
    )
    assert result == resolved and result.status == observation.status == "ok"
    assert observation.data_origin == "synthetic" and observation.result_ref == result.to_ref()
    assert result.request_ref == h.anchor.request_ref
    assert result.scope_grant_ref == h.anchor.scope_grant_ref
    assert result.runtime_lineage_ref == h.anchor.runtime_lineage_ref
    assert result.plan_ref == h.control.binding.plan_ref
    assert result.provenance[0].source_kind == "analytics_snapshot"
    assert result.provenance[0].source_version == h.producer.scenario_ref.artifact_hash
    assert result.provenance[0].connector_id == h.producer.capability_ref.adapter_id
    assert "SYNTHETIC_DATA_ONLY" in result.limitation_codes
    assert tuple(point.value_decimal for point in observation.points) == tuple(
        row.value_decimal for row in result.payload.observations
    )
    assert all(
        point.metric_ref == h.child_input.query_spec.metric_refs[0] for point in observation.points
    )
    h.producer.require_observation(observation)
    h.producer.require_request(h.root_input, _request(h, observations=(observation,)))


def test_steady_and_drop_have_different_actual_amount_results(monkeypatch):
    steady, drop = (_harness(monkeypatch, scenario=scenario) for scenario in ("steady", "drop"))
    first, second = _execute(steady), _execute(drop)
    steady_obs = steady.producer.observe(first.to_ref(), step_index=1)
    drop_obs = drop.producer.observe(second.to_ref(), step_index=1)
    assert steady_obs.points[0].metric_ref == drop_obs.points[0].metric_ref
    assert drop_obs.points[0].value_decimal < steady_obs.points[0].value_decimal
    assert (
        first.payload.observations[0].value_decimal != second.payload.observations[0].value_decimal
    )
    assert steady.producer.scenario_ref != drop.producer.scenario_ref


def test_only_a_prior_producer_execution_can_supply_a_synthetic_result(monkeypatch):
    h = _harness(monkeypatch)
    other = SimpleNamespace(**vars(h))
    other.producer = BuiltinSyntheticSalesProducer(
        h.artifacts,
        h.anchor,
        scenario="drop",
        clock=h.clock,
    )
    result = _execute(other)
    other.producer.observe(result.to_ref(), step_index=1)
    # The ref is resolvable in this exact run; a synthetic label still grants nothing.
    h.artifacts.resolve(
        result.to_ref(), expected_kind="tool-result.v2", expected_type=ToolResultEnvelopeV2
    )
    with pytest.raises(ValueError, match="not issued"):
        h.producer.observe(result.to_ref(), step_index=1)
    forged = result.model_copy(update={"tool_call_id": "forged:synthetic-result"})
    forged_ref = h.artifacts.put("tool-result.v2", forged)
    with pytest.raises(ValueError, match="not issued"):
        other.producer.observe(forged_ref, step_index=1)


@pytest.mark.parametrize(
    "field,value",
    [
        ("artifact_hash", "f" * 64),
        ("revision", 2),
        ("artifact_schema_version", "tool-result.v1"),
        ("artifact_id", "missing-result"),
    ],
)
def test_result_ref_tampering_and_wrong_step_are_rejected(monkeypatch, field, value):
    h = _harness(monkeypatch)
    result = _execute(h)
    with pytest.raises((ArtifactResolverError, ValueError)):
        h.producer.observe(result.to_ref().model_copy(update={field: value}), step_index=1)
    with pytest.raises(ValueError, match="step"):
        h.producer.observe(result.to_ref(), step_index=2)


@pytest.mark.parametrize("change", ["point", "metric", "step", "origin", "status"])
def test_even_stored_observation_tampering_cannot_become_producer_proof(monkeypatch, change):
    h = _harness(monkeypatch)
    result = _execute(h)
    observation = h.producer.observe(result.to_ref(), step_index=1)
    values = observation.model_dump(exclude={"artifact_id"})
    if change == "point":
        point = observation.points[0].model_copy(
            update={"value_decimal": observation.points[0].value_decimal + 1}
        )
        values["points"] = (point,)
    elif change == "metric":
        metric = observation.points[0].metric_ref.model_copy(
            update={"metric_id": "sales_order_count"}
        )
        values["points"] = (observation.points[0].model_copy(update={"metric_ref": metric}),)
    elif change == "step":
        values["step_index"] = 2
    elif change == "origin":
        values.update(data_origin="governed_business", points=())
    else:
        values.update(status="empty", points=())
    forged = SafeToolObservationV1(artifact_id=f"forged-observation:{change}", **values)
    h.artifacts.put("safe-tool-observation.v1", forged)
    with pytest.raises(ValueError):
        h.producer.require_observation(forged)


def test_required_observation_validation_is_read_only(monkeypatch):
    h = _harness(monkeypatch)
    result = _execute(h)
    observation = h.producer.observe(result.to_ref(), step_index=1)

    def no_write(*args, **kwargs):
        raise AssertionError("read-only origin proof must not publish another artifact")

    monkeypatch.setattr(BoundArtifactResolverV3, "put", no_write)
    h.producer.require_observation(observation)


def test_dataset_proof_substitution_is_rejected(monkeypatch):
    h = _harness(monkeypatch)
    result = _execute(h)
    observation = h.producer.observe(result.to_ref(), step_index=1)
    dataset = h.artifacts.resolve(
        h.producer.scenario_ref,
        expected_kind="synthetic-query-dataset.v1",
        expected_type=SyntheticSalesDatasetV1,
    )
    forged = dataset.model_copy(update={"artifact_id": "forged-dataset", "scenario": "drop"})
    h.producer.scenario_ref = h.artifacts.put("synthetic-query-dataset.v1", forged)
    with pytest.raises(ValueError):
        h.producer.require_observation(observation)


@pytest.mark.parametrize("change", ["source", "grant", "metric", "runtime", "node"])
def test_execution_cannot_escape_current_control_or_original_run(monkeypatch, change):
    h = _harness(monkeypatch)
    updates = {}
    if change == "source":
        updates["context"] = h.context.model_copy(update={"source_ids": ("other-source",)})
    elif change == "grant":
        different = h.child_input.scope_grant.model_copy(update={"grant_id": "other-grant"})
        updates["typed_input"] = h.child_input.model_copy(update={"scope_grant": different})
    elif change == "metric":
        spec = h.child_input.query_spec.model_copy(update={"metric_refs": ()})
        updates["typed_input"] = h.child_input.model_copy(update={"query_spec": spec})
    elif change == "runtime":
        updates["runtime_lineage_ref"] = h.anchor.runtime_lineage_ref.model_copy(
            update={"release_id": "other"}
        )
    else:
        updates["node"] = h.plan.nodes[0].model_copy(update={"tool_name": "business_lookup"})
    with pytest.raises((ValueError, PermissionError)):
        _execute(h, **updates)


def test_unregistered_metric_version_is_not_silently_reinterpreted(monkeypatch):
    h = _harness(monkeypatch, metric_version="v1")
    with pytest.raises(ValueError, match="metric version"):
        _execute(h)


@pytest.mark.parametrize("offset", [timedelta(microseconds=-1), timedelta(seconds=15)])
def test_execution_respects_absolute_anchor_window(monkeypatch, offset):
    h = _harness(monkeypatch)
    h.clock.value = h.anchor.started_at + offset
    with pytest.raises(ValueError):
        _execute(h)


def test_execution_stops_at_authorization_revalidation(monkeypatch):
    h = _harness(monkeypatch, revalidate_after=timedelta(seconds=5))
    h.clock.value = h.anchor.scope_grant_ref.authorization_revalidate_at
    with pytest.raises(ValueError):
        _execute(h)


def test_execution_cancellation_before_or_during_completion_never_issues_result(monkeypatch):
    h = _harness(monkeypatch)
    h.cancellation.cancel()
    with pytest.raises(ValueError):
        _execute(h)
    h.cancellation = ExecutionCancellation()
    reads = 0

    def cancel_at_completion():
        nonlocal reads
        reads += 1
        if reads == 2:
            h.cancellation.cancel()
        return h.clock()

    monkeypatch.setattr(h.producer, "_clock", cancel_at_completion)
    with pytest.raises(ValueError, match="cancel"):
        _execute(h)


def test_completed_execution_cannot_publish_after_absolute_deadline(monkeypatch):
    h = _harness(monkeypatch)
    reads = 0

    def cross_deadline():
        nonlocal reads
        reads += 1
        return h.clock() if reads == 1 else h.anchor.deadline_at

    monkeypatch.setattr(h.producer, "_clock", cross_deadline)
    with pytest.raises(ValueError):
        _execute(h)


def test_empty_authorized_window_has_no_values_or_fabricated_success(monkeypatch):
    h = _harness(monkeypatch, year=2024)
    result = _execute(h)
    observation = h.producer.observe(result.to_ref(), step_index=1)
    assert result.status == observation.status == "empty"
    assert result.payload is None and result.payload_descriptor.storage_mode == "none"
    assert result.payload_descriptor.item_count == 0 and not observation.points
    h.producer.require_observation(observation)


def test_first_request_does_not_require_fabricated_tool_observation(monkeypatch):
    h = _harness(monkeypatch)
    h.producer.require_request(h.root_input, _request(h))


@pytest.mark.parametrize("field", ["anchor_ref", "directive_ref", "catalog_entry_refs"])
def test_planner_request_refs_cannot_be_substituted(monkeypatch, field):
    h = _harness(monkeypatch)
    request = _request(h)
    selected = getattr(request, field)
    replacement = selected[0] if isinstance(selected, tuple) else selected
    replacement = replacement.model_copy(update={"artifact_hash": "f" * 64})
    request = request.model_copy(
        update={field: (replacement,) if isinstance(selected, tuple) else replacement}
    )
    with pytest.raises((ValueError, ArtifactResolverError)):
        h.producer.require_request(h.root_input, request)


@pytest.mark.parametrize("boundary", ["deadline", "revalidate", "grant-expired"])
def test_planner_request_uses_real_clock_in_addition_to_reported_budget(monkeypatch, boundary):
    h = _harness(monkeypatch, revalidate_after=timedelta(seconds=5))
    request = _request(h)
    h.clock.value = {
        "deadline": h.anchor.deadline_at,
        "revalidate": h.anchor.scope_grant_ref.authorization_revalidate_at,
        "grant-expired": h.anchor.scope_grant_ref.expires_at,
    }[boundary]
    with pytest.raises((ValueError, ArtifactResolverError)):
        h.producer.require_request(h.root_input, request)
