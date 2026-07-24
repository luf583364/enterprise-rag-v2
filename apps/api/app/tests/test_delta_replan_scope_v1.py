from app.domain.agent_run.delta_replanner import (
    CallAttemptRef,
    DeltaBudget,
    DeltaRequirement,
    DeltaReplanner,
    EvidenceRequirementDelta,
    call_fingerprint,
)
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.agent_run.execution_result import ArtifactRef, TemporalScope
from app.domain.agent_run.plan_validator import PlanValidationError, PlanValidator
from app.tests._evidence_ingress_fixtures import NOW
from app.tests._execution_control_fixtures import bound_plan, tool_context


def _parent_and_delta():
    prerequisite = ExecutionNode(
        node_id="resolve-company",
        tool_name="business_lookup",
        capability_id="business_lookup",
        requirement_ids=["company-resolved"],
        source_ids=("sales_smoke",),
        entity_refs=("company-1",),
    )
    target = ExecutionNode(
        node_id="lookup-orders",
        tool_name="business_lookup",
        capability_id="business_lookup",
        depends_on=["resolve-company"],
        requirement_ids=["orders-required"],
        source_ids=("sales_smoke",),
        entity_refs=("company-1",),
    )
    parent = bound_plan(
        [prerequisite, target],
        max_calls=3,
        entities=("company-1",),
        source_ids=("sales_smoke",),
        knowledge_base_ids=(),
        requirement_types={
            "company-resolved": "business_record",
            "orders-required": "business_record",
        },
    )
    control = tool_context(
        parent,
        entities=("company-1",),
        source_ids=("sales_smoke",),
    ).control
    grant_hash = control.binding.scope_grant_ref.grant_hash
    prerequisite_fp = call_fingerprint(prerequisite, grant_hash=grant_hash)
    target_fp = call_fingerprint(target, grant_hash=grant_hash)
    delta = EvidenceRequirementDelta(
        delta_id="delta-orders",
        request_ref=control.binding.request_ref,
        parent_plan_ref=control.plan_ref,
        parent_bundle_ref=ArtifactRef(
            artifact_id="bundle-1", revision=1, artifact_hash="1" * 64
        ),
        scope_grant_ref=control.binding.scope_grant_ref,
        runtime_ref=control.binding.runtime_ref,
        unresolved_requirements=(
            DeltaRequirement(
                requirement_id="orders-required",
                evidence_kind="business_record",
                allowed_evidence_kinds=("business_record",),
                subject_refs=("company-1",),
                temporal_scope=TemporalScope(),
                required_freshness="policy_defined",
                missing_dimensions=("evidence",),
            ),
        ),
        previous_attempts=(
            CallAttemptRef(
                node_id="resolve-company",
                call_fingerprint=prerequisite_fp,
                status="ok",
                result_hash="2" * 64,
            ),
            CallAttemptRef(
                node_id="lookup-orders",
                call_fingerprint=target_fp,
                status="failed",
                result_hash="3" * 64,
            ),
        ),
        forbidden_call_fingerprints=(prerequisite_fp,),
        remaining_budget=DeltaBudget(
            remaining_calls=1, remaining_elapsed_ms=500
        ),
        generated_at=NOW,
        expires_at=control.binding.scope_grant_ref.expires_at,
    )
    return parent, delta, prerequisite_fp, target_fp


def _validator() -> PlanValidator:
    return PlanValidator(
        approved_capabilities={"business_lookup"},
        approved_source_bindings={None},  # type: ignore[arg-type]
    )


def test_delta_reuses_proven_dependency_and_only_runs_minimal_target() -> None:
    parent, delta, prerequisite_fp, target_fp = _parent_and_delta()

    result = DeltaReplanner().plan_delta(parent, delta, planned_at=NOW)
    plan = _validator().validate_delta(parent, delta, result)

    assert [node.node_id for node in plan.nodes] == ["lookup-orders"]
    assert plan.nodes[0].depends_on == []
    assert plan.scope_binding == parent.scope_binding
    assert plan.approved_capabilities == ["business_lookup"]
    assert result.selected_call_fingerprints == (target_fp,)
    assert result.preserved_dependency_refs[0].call_fingerprint == prerequisite_fp


def test_terminal_target_fingerprint_is_not_executed_again() -> None:
    parent, delta, _, target_fp = _parent_and_delta()
    blocked = delta.model_copy(
        update={
            "forbidden_call_fingerprints": tuple(
                sorted((*delta.forbidden_call_fingerprints, target_fp))
            )
        }
    )

    result = DeltaReplanner().plan_delta(parent, blocked, planned_at=NOW)

    assert result.status == "stopped"
    assert result.plan is None


def test_delta_scope_mismatch_is_refused_before_planning() -> None:
    parent, delta, _, _ = _parent_and_delta()
    mismatched = delta.model_copy(
        update={
            "request_ref": delta.request_ref.model_copy(
                update={"actor_id": "other-user"}
            )
        }
    )

    result = DeltaReplanner().plan_delta(parent, mismatched, planned_at=NOW)

    assert result.status == "refused"
    assert result.reason_codes == ("DELTA_SCOPE_MISMATCH",)


def test_delta_validator_rejects_changed_governed_node_scope() -> None:
    parent, delta, _, _ = _parent_and_delta()
    result = DeltaReplanner().plan_delta(parent, delta, planned_at=NOW)
    assert result.plan is not None
    changed_node = result.plan.nodes[0].model_copy(
        update={"source_ids": ("other-source", "sales_smoke")}
    )
    changed_plan = result.plan.model_copy(update={"nodes": [changed_node]})
    tampered = result.model_copy(update={"plan": changed_plan})

    try:
        _validator().validate_delta(parent, delta, tampered)
    except PlanValidationError as exc:
        assert "governed field" in str(exc)
    else:  # pragma: no cover - makes fail-closed behavior explicit
        raise AssertionError("changed Delta node scope must be rejected")
