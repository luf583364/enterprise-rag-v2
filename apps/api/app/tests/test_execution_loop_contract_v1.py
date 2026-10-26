"""Contract checks only; these are not a dynamic Agent Loop acceptance run."""

from datetime import UTC, date, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.domain.agent_run.execution_loop import (
    ExecutionLoopAnchorV1,
    ExecutionLoopBudgetSnapshotV1,
    ExecutionLoopReceiptV1,
    ExecutionPlannerRequestV1,
    ExecutionStepProposalV1,
    ExecutionStepReceiptV1,
    GovernedQueryCandidateV1,
    ObservationMetricPointV1,
    SafeToolObservationV1,
    require_planner_response,
    require_step_batch,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1

NOW = datetime(2026, 10, 21, tzinfo=UTC)


def _ref(name, schema):
    return VersionedArtifactRefV1(
        artifact_id=name,
        artifact_schema_version=schema,
        revision=1,
        artifact_hash="a" * 64,
    )


def _anchor():
    return ExecutionLoopAnchorV1(
        artifact_id="loop-1",
        request_ref=dict(
            request_id="r",
            trace_id="r",
            agent_run_id="run",
            actor_id="actor",
            workspace="business",
            query_envelope_hash="a" * 64,
            context_packet_id="context",
            context_packet_revision=1,
        ),
        root_plan_ref=dict(
            route_plan_id="route",
            route_plan_revision=1,
            route_plan_hash="b" * 64,
            execution_plan_id="root",
            execution_plan_revision=1,
            execution_plan_hash="c" * 64,
        ),
        directive_ref=_ref("directive", "analysis-directive.v2"),
        scope_grant_ref=dict(
            grant_id="grant",
            grant_version="v1",
            grant_hash="d" * 64,
            scope_outcome="full",
            issued_at=NOW,
            expires_at=NOW + timedelta(minutes=5),
        ),
        runtime_lineage_ref=RuntimeLineageRefV1.build(
            release_id="release",
            runtime_data_profile_refs=(_ref("synthetic", "single-source-data-profile.v1"),),
            capability_registry_version="v1",
            source_binding_versions=("synthetic.v1",),
            policy_snapshot_version="policy.v1",
        ),
        execution_budget=dict(max_calls=3, max_elapsed_ms=15000),
        max_model_steps=3,
        max_parallel_tools=2,
        max_evidence_replans=1,
        started_at=NOW,
        deadline_at=NOW + timedelta(seconds=15),
    )


def _budget(calls=1, models=1, elapsed=20, replans=0):
    return ExecutionLoopBudgetSnapshotV1(
        execution=dict(
            total_calls=calls,
            calls_by_tool={"descriptive_analytics": calls},
            elapsed_ms=elapsed,
            state="active",
            reason_code=None,
        ),
        model_steps_used=models,
        evidence_replans_used=replans,
    )


def _step(anchor, index=1, **updates):
    values = dict(
        artifact_id=f"step-{index}",
        step_index=index,
        proposal_ref=_ref(f"proposal-{index}", "execution-step-proposal.v1"),
        plan_ref=anchor.root_plan_ref.model_copy(update={"execution_plan_id": f"child-{index}"}),
        batch_ref=_ref(f"batch-{index}", "execution-result-batch.v2"),
        request_ref=anchor.request_ref,
        scope_grant_ref=anchor.scope_grant_ref,
        runtime_lineage_ref=anchor.runtime_lineage_ref,
        query_fingerprints=(str(index) * 64,),
        status="executed",
        budget=_budget(index, index, index * 20),
    )
    return ExecutionStepReceiptV1(**(values | updates))


def _loop(anchor=None, steps=None, **updates):
    anchor = anchor or _anchor()
    steps = (_step(anchor),) if steps is None else steps
    values = dict(
        artifact_id="receipt",
        anchor=anchor,
        steps=steps,
        budget=_budget(steps[-1].budget.execution.total_calls if steps else 0, 3, 100),
        stop_reason="completed",
    )
    return ExecutionLoopReceiptV1(**(values | updates))


def _candidate():
    return GovernedQueryCandidateV1(
        candidate_id="query",
        operation="timeseries",
        metric_ref=dict(metric_id="sales_amount_total", definition_version="v2"),
        dimension_ref=dict(dimension_id="sales_month", definition_version="v1"),
        period_start=date(2025, 1, 1),
        period_end_exclusive=date(2026, 1, 1),
    )


def test_round_trip_preserves_root_and_distinct_child_plan_refs():
    anchor = _anchor()
    receipt = _loop(anchor, (_step(anchor), _step(anchor, 2)))
    restored = ExecutionLoopReceiptV1.model_validate_json(receipt.model_dump_json())
    assert restored == receipt
    assert restored.to_ref() == receipt.to_ref()
    assert restored.anchor.root_plan_ref.execution_plan_id == "root"
    assert [s.plan_ref.execution_plan_id for s in restored.steps] == ["child-1", "child-2"]


@pytest.mark.parametrize(
    "extra", ["sql", "physical_table", "scope_grant", "budget", "evidence_sufficient"]
)
def test_model_proposal_cannot_override_authority(extra):
    with pytest.raises(ValidationError, match="Extra inputs"):
        ExecutionStepProposalV1(
            artifact_id="p",
            step_index=1,
            action="execute",
            queries=(_candidate(),),
            **{extra: "forged"},
        )


def test_proposal_is_only_the_next_step_and_acknowledges_seen_observations():
    proposal = ExecutionStepProposalV1(
        artifact_id="p",
        step_index=2,
        action="execute",
        queries=(_candidate(),),
        observation_refs=(_ref("observation", "safe-tool-observation.v1"),),
    )
    assert len(proposal.queries) == 1
    with pytest.raises(ValidationError):
        ExecutionStepProposalV1(**(proposal.model_dump() | {"future_steps": []}))
    with pytest.raises(ValidationError):
        ExecutionStepProposalV1(artifact_id="p", step_index=2, action="finish")


@pytest.mark.parametrize(
    "updates",
    [
        {"action": "finish"},
        {"action": "clarify"},
        {"action": "invent"},
        {"missing_slots": ("time_scope",)},
    ],
)
def test_invalid_proposal_action_shapes_are_rejected(updates):
    with pytest.raises(ValidationError):
        ExecutionStepProposalV1(
            artifact_id="p",
            step_index=1,
            **({"action": "execute", "queries": (_candidate(),)} | updates),
        )


def test_month_candidate_rejects_partial_months_and_non_date_boundaries():
    for value in (date(2025, 1, 2), NOW, 1735689600, True):
        with pytest.raises(ValidationError):
            GovernedQueryCandidateV1(**(_candidate().model_dump() | {"period_start": value}))


def test_real_business_observation_cannot_carry_values_under_v1_no_egress_contract():
    values = dict(
        artifact_id="observation",
        step_index=1,
        result_ref=_ref("result", "tool-result.v2"),
        status="ok",
        data_origin="synthetic",
        points=(
            dict(
                metric_ref=_candidate().metric_ref,
                period_start=date(2025, 1, 1),
                period_end_exclusive=date(2025, 2, 1),
                value_decimal="12.50",
                unit_code="CNY",
            ),
        ),
    )
    observation = SafeToolObservationV1(**values)
    assert '"12.50"' in observation.model_dump_json()
    with pytest.raises(ValidationError, match="business observations"):
        SafeToolObservationV1(**(values | {"data_origin": "governed_business"}))
    for field in ("raw_rows", "summary", "sql", "customer_name"):
        with pytest.raises(ValidationError):
            SafeToolObservationV1(**(values | {field: "secret"}))


def test_observation_has_a_separate_purpose_not_answer():
    with pytest.raises(ValidationError):
        SafeToolObservationV1(
            artifact_id="o",
            step_index=1,
            result_ref=_ref("result", "tool-result.v2"),
            status="ok",
            data_origin="synthetic",
            model_purpose="answer",
        )


@pytest.mark.parametrize("end", [date(2025, 2, 1), date(2025, 7, 1), date(2026, 1, 1)])
def test_observation_preserves_month_half_and_year_aggregate_windows(end):
    point = ObservationMetricPointV1(
        metric_ref=_candidate().metric_ref,
        period_start=date(2025, 1, 1),
        period_end_exclusive=end,
        value_decimal="12.50",
        unit_code="CNY",
    )
    assert ObservationMetricPointV1.model_validate_json(point.model_dump_json()) == point
    for start in (True, 1735689600, date(2025, 1, 2), end):
        with pytest.raises(ValidationError):
            ObservationMetricPointV1.model_validate(point.model_dump() | {"period_start": start})


def test_observation_rejects_duplicate_metric_version_and_window():
    point = ObservationMetricPointV1(
        metric_ref=_candidate().metric_ref,
        period_start=date(2025, 1, 1),
        period_end_exclusive=date(2026, 1, 1),
        value_decimal="12.50",
        unit_code="CNY",
    )
    with pytest.raises(ValidationError, match="unique"):
        SafeToolObservationV1(
            artifact_id="observation",
            step_index=1,
            status="ok",
            data_origin="synthetic",
            result_ref=_ref("result", "tool-result.v2"),
            points=(point, point),
        )


@pytest.mark.parametrize(
    "change", ["grant", "runtime", "route", "order", "calls", "models", "time", "replans"]
)
def test_loop_rejects_scope_drift_reordering_and_budget_reset(change):
    anchor = _anchor()
    first, second = _step(anchor), _step(anchor, 2)
    if change == "grant":
        second = second.model_copy(
            update={
                "scope_grant_ref": anchor.scope_grant_ref.model_copy(update={"grant_id": "other"})
            }
        )
    elif change == "runtime":
        second = second.model_copy(
            update={
                "runtime_lineage_ref": anchor.runtime_lineage_ref.model_copy(
                    update={"release_id": "other"}
                )
            }
        )
    elif change == "route":
        second = second.model_copy(
            update={"plan_ref": second.plan_ref.model_copy(update={"route_plan_id": "other"})}
        )
    elif change == "order":
        first, second = second, first
    elif change == "calls":
        second = second.model_copy(update={"budget": _budget(0, 2, 40)})
    elif change == "models":
        second = second.model_copy(update={"budget": _budget(2, 0, 40)})
    elif change == "time":
        second = second.model_copy(update={"budget": _budget(2, 2, 0)})
    else:
        first = first.model_copy(update={"budget": _budget(replans=1)})
    with pytest.raises(ValidationError):
        ExecutionLoopReceiptV1.model_validate(
            _loop(anchor).model_dump() | {"steps": [first.model_dump(), second.model_dump()]}
        )


def test_reuse_keeps_original_execution_identity_and_does_not_spend_another_call():
    anchor = _anchor()
    first = _step(anchor)
    second = _step(
        anchor,
        2,
        status="reused",
        reused_step_index=1,
        query_fingerprints=first.query_fingerprints,
        plan_ref=first.plan_ref,
        batch_ref=first.batch_ref,
        budget=_budget(1, 2, 40),
    )
    assert _loop(anchor, (first, second)).steps[1].plan_ref == first.plan_ref
    for update in (
        {"batch_ref": _ref("forged", "execution-result-batch.v2")},
        {"query_fingerprints": ("f" * 64,)},
        {"budget": _budget(2, 2, 40)},
    ):
        with pytest.raises(ValidationError):
            _loop(anchor, (first, second.model_copy(update=update)))


def test_anchor_deadline_and_limits_cannot_widen_the_server_budget():
    anchor = _anchor()
    for change in (
        {"deadline_at": NOW + timedelta(minutes=1)},
        {"max_parallel_tools": 4},
        {"max_evidence_replans": 2},
    ):
        with pytest.raises(ValidationError):
            ExecutionLoopAnchorV1.model_validate(anchor.model_dump() | change)


def test_child_batch_is_resolved_without_rebinding_its_plan_or_results():
    from app.tests.test_execution_result_contract_v2 import _batch, _result

    batch = _batch(_result())
    step = _step(
        _anchor(),
        request_ref=batch.request_ref,
        plan_ref=batch.plan_ref,
        scope_grant_ref=batch.scope_grant_ref,
        runtime_lineage_ref=batch.runtime_lineage_ref,
        batch_ref=VersionedArtifactRefV1(
            artifact_id=batch.batch_id,
            artifact_schema_version=batch.schema_version,
            revision=batch.revision,
            artifact_hash=batch.batch_hash,
        ),
    )
    require_step_batch(step, batch)
    forged_plan = batch.plan_ref.model_copy(update={"execution_plan_id": "forged-root"})
    with pytest.raises(ValueError, match="exact child batch"):
        require_step_batch(step.model_copy(update={"plan_ref": forged_plan}), batch)
    # Even changing the batch identity cannot conceal its real child ToolResult.
    with pytest.raises(ValidationError, match="plan_ref must match"):
        require_step_batch(step, batch.model_copy(update={"plan_ref": forged_plan}))


@pytest.mark.parametrize(
    "field,value",
    [
        ("total_calls", -1),
        ("elapsed_ms", -1),
        ("calls_by_tool", {}),
    ],
)
def test_budget_rejects_inconsistent_or_negative_counts(field, value):
    payload = _budget().model_dump()
    payload["execution"][field] = value
    with pytest.raises(ValidationError):
        ExecutionLoopBudgetSnapshotV1.model_validate(payload)


@pytest.mark.parametrize("calls,models,elapsed", [(4, 3, 100), (2, 4, 100), (2, 3, 15001)])
def test_loop_rejects_cumulative_budget_overrun(calls, models, elapsed):
    with pytest.raises(ValidationError, match="original shared budget"):
        _loop(budget=_budget(calls, models, elapsed))


def test_shorter_absolute_deadline_prevents_success_but_preserves_honest_timeout():
    anchor = ExecutionLoopAnchorV1.model_validate(
        _anchor().model_dump()
        | {
            "deadline_at": NOW + timedelta(seconds=5),
        }
    )
    with pytest.raises(ValidationError, match="original shared budget"):
        _loop(anchor, budget=_budget(elapsed=6000))
    timeout = ExecutionLoopBudgetSnapshotV1.model_validate(
        _budget(elapsed=6000).model_dump()
        | {
            "execution": _budget(elapsed=6000).execution.model_dump()
            | {
                "state": "limited",
                "reason_code": "ELAPSED_BUDGET_EXHAUSTED",
            },
        }
    )
    assert _loop(anchor, budget=timeout, stop_reason="budget_exhausted").budget == timeout
    with pytest.raises(ValidationError, match="successful completion"):
        _loop(anchor, budget=timeout)
    first = _step(anchor, status="failed", budget=timeout)
    with pytest.raises(ValidationError, match="another step"):
        _loop(anchor, (first, _step(anchor, 2)))
    with pytest.raises(ValidationError, match="become active"):
        _loop(
            _anchor(),
            (first,),
            budget=_budget(elapsed=6000).model_copy(
                update={
                    "execution": _budget(elapsed=6000).execution.model_copy(
                        update={"elapsed_ms": 6001}
                    ),
                }
            ),
            stop_reason="budget_exhausted",
        )


def test_resolved_child_usage_cannot_be_hidden_by_flat_cumulative_counts():
    from app.tests.test_execution_result_contract_v2 import _batch, _result

    batch = _batch(_result())
    step = _step(
        _anchor(),
        2,
        request_ref=batch.request_ref,
        plan_ref=batch.plan_ref,
        scope_grant_ref=batch.scope_grant_ref,
        runtime_lineage_ref=batch.runtime_lineage_ref,
        batch_ref=VersionedArtifactRefV1(
            artifact_id=batch.batch_id,
            artifact_schema_version=batch.schema_version,
            revision=batch.revision,
            artifact_hash=batch.batch_hash,
        ),
    )
    require_step_batch(step, batch, previous_budget=_budget())
    with pytest.raises(ValueError, match="previous cumulative budget"):
        require_step_batch(step, batch)
    with pytest.raises(ValueError, match="actual child dispatch usage"):
        require_step_batch(
            step.model_copy(update={"budget": _budget(1, 2)}), batch, previous_budget=_budget()
        )
    reused = step.model_copy(
        update={"status": "reused", "reused_step_index": 1, "budget": _budget(1, 2)}
    )
    require_step_batch(reused, batch, previous_budget=_budget())
    with pytest.raises(ValueError, match="actual child dispatch usage"):
        require_step_batch(
            reused.model_copy(update={"budget": _budget(2, 2)}), batch, previous_budget=_budget()
        )


def _planner_request():
    anchor = _anchor()
    return ExecutionPlannerRequestV1(
        anchor_ref=anchor.to_ref(),
        directive_ref=anchor.directive_ref,
        step_index=2,
        observations=(
            SafeToolObservationV1(
                artifact_id="observed",
                step_index=1,
                status="empty",
                data_origin="synthetic",
                result_ref=_ref("result", "tool-result.v2"),
            ),
        ),
        budget=_budget(),
    )


def test_planner_response_binds_exactly_to_the_actual_observation_input():
    request = _planner_request()
    assert ExecutionPlannerRequestV1.model_validate_json(request.model_dump_json()) == request
    assert (
        ExecutionPlannerRequestV1.model_validate(
            request.model_dump()
            | {
                "step_index": 1,
                "observations": (),
            }
        ).observations
        == ()
    )
    proposal = ExecutionStepProposalV1(
        artifact_id="next",
        step_index=2,
        action="execute",
        queries=(_candidate(),),
        observation_refs=tuple(o.to_ref() for o in request.observations),
    )
    require_planner_response(request, proposal)
    for change in (
        {"step_index": 3},
        {"observation_refs": (_ref("unseen", "safe-tool-observation.v1"),)},
    ):
        with pytest.raises(ValueError, match="actually presented"):
            require_planner_response(request, proposal.model_copy(update=change))


@pytest.mark.parametrize(
    "change",
    [
        {"step_index": 1},
        {"step_index": 3},
        {"observations": ()},
        {"model_purpose": "answer"},
        {"provider": "cloud"},
        {"scope_grant": {}},
        {"catalog_entry_refs": (_ref("not-catalog", "source-binding.v1"),)},
    ],
)
def test_planner_input_rejects_unobserved_steps_and_new_authority(change):
    with pytest.raises(ValidationError):
        ExecutionPlannerRequestV1.model_validate(_planner_request().model_dump() | change)
