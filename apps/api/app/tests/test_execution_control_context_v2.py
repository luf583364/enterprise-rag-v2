from __future__ import annotations

from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.application.execution.execution_control_context import (
    EXECUTION_CONTROL_CONTEXT_V2_SCHEMA_VERSION,
    ExecutionScopeViolation,
    bind_execution_plan_v2,
    build_execution_control_context,
    build_execution_control_context_v2,
)
from app.domain.agent_run.execution_plan import (
    EXECUTION_SCOPE_BINDING_V2_SCHEMA_VERSION,
    ExecutionNode,
    ExecutionPlan,
    ExecutionScopeBindingV2,
)
from app.domain.agent_run.execution_result import RequestRef
from app.domain.agent_run.governed_analytics_query_spec import (
    GovernedAnalyticsQuerySpecV1,
    QueryExecutionBudgetV1,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.tests._execution_control_fixtures import NOW, bound_plan
from app.tests.test_governed_monthly_sales_execution import (
    _compiled,
    _profile,
)


def _plan(compiled) -> ExecutionPlan:
    node = ExecutionNode(
        node_id="analytics",
        tool_name="descriptive_analytics",
        capability_id="descriptive_analytics",
        source_ids=compiled.scope_grant.authorized_source_ids,
        requirement_ids=["data_fact"],
    )
    return ExecutionPlan(
        execution_id="execution:p0-sales-v2",
        shape="single",
        nodes=[node],
        dependencies={node.node_id: []},
        approved_capabilities=["descriptive_analytics"],
        source_binding_id=compiled.source_binding.binding_id,
        required_evidence_ids=["data_fact"],
        requirement_types={"data_fact": "analytics_data_view"},
        max_calls=1,
        max_elapsed_ms=5_000,
    )


def _request(compiled) -> RequestRef:
    grant = compiled.scope_grant
    return RequestRef(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        agent_run_id="run:p0-sales-v2",
        actor_id=grant.actor_id,
        workspace=grant.workspace,
        query_envelope_hash="a" * 64,
        context_packet_id="context:p0-sales-v2",
        context_packet_revision=1,
    )


def _bind(compiled, plan, request, **changes):
    values = {
        "binding_id": "execution-binding:p0-sales-v2",
        "grant": compiled.scope_grant,
        "request_ref": request,
        "runtime_ref": compiled.runtime_lineage,
        "query_spec": compiled.query_spec,
        "data_profiles": (compiled.data_profile,),
        "source_bindings": (compiled.source_binding,),
        "row_policies": (compiled.row_policy,),
        "field_policies": (compiled.field_policy,),
        "route_plan_id": "route:p0-sales-v2",
        "route_plan_revision": 1,
        "route_plan_hash": "b" * 64,
    }
    values.update(changes)
    return bind_execution_plan_v2(plan, **values)


def _case():
    compiled = _compiled()
    plan = _plan(compiled)
    request = _request(compiled)
    binding = _bind(compiled, plan, request)
    context = build_execution_control_context_v2(
        plan,
        context_id="execution-context:p0-sales-v2",
        binding=binding,
        grant=compiled.scope_grant,
        query_spec=compiled.query_spec,
        data_profiles=(compiled.data_profile,),
        source_bindings=(compiled.source_binding,),
        row_policies=(compiled.row_policy,),
        field_policies=(compiled.field_policy,),
        validated_at=compiled.scope_grant.issued_at,
    )
    return compiled, plan, request, binding, context


def _child_grant(parent: AuthorizedScopeGrant, **changes) -> AuthorizedScopeGrant:
    values = parent.model_dump(exclude={"schema_version", "grant_version"})
    values.update(
        grant_id="grant:p0-sales-monthly:retry-2",
        issued_at=parent.issued_at + timedelta(seconds=1),
        parent_grant_hash=parent.grant_hash,
    )
    values.update(changes)
    return AuthorizedScopeGrant.model_validate(values)


def _child_spec(parent: GovernedAnalyticsQuerySpecV1, grant: AuthorizedScopeGrant):
    payload = parent.model_dump(mode="json", exclude={"schema_version", "content_hash"})
    payload.update(
        revision=parent.revision + 1,
        parent_spec_ref=parent.to_ref().model_dump(mode="json"),
        scope_grant_ref=grant.to_execution_ref().model_dump(mode="json"),
        budget=QueryExecutionBudgetV1(
            timeout_ms=parent.budget.timeout_ms,
            row_limit=parent.budget.row_limit,
            byte_budget=parent.budget.byte_budget,
        ).model_dump(mode="json"),
    )
    return GovernedAnalyticsQuerySpecV1.model_validate(
        {
            **payload,
            "schema_version": parent.schema_version,
            "content_hash": canonical_sha256(payload),
        }
    )


def test_v2_binding_and_context_seal_full_runtime_and_artifact_hashes() -> None:
    compiled, plan, _, binding, context = _case()

    assert binding.schema_version == EXECUTION_SCOPE_BINDING_V2_SCHEMA_VERSION
    assert binding.to_ref().artifact_hash == binding.content_hash
    assert binding.plan_ref.execution_plan_hash == canonical_sha256(plan)
    assert binding.scope_grant_ref.grant_hash == compiled.scope_grant.grant_hash
    assert binding.runtime_ref == compiled.runtime_lineage
    assert binding.runtime_ref.lineage_hash == binding.runtime_ref.computed_lineage_hash
    assert binding.data_profile_refs == (compiled.data_profile.to_ref(),)
    assert binding.source_binding_refs == (compiled.source_binding.to_ref(),)
    assert binding.row_policy_refs == (compiled.row_policy.to_ref(),)
    assert binding.field_policy_refs == (compiled.field_policy.to_ref(),)
    assert context.schema_version == EXECUTION_CONTROL_CONTEXT_V2_SCHEMA_VERSION
    assert context.content_hash
    assert context.to_ref().artifact_id == context.context_id
    assert context.to_ref().artifact_schema_version == context.schema_version
    assert context.to_ref().revision == context.revision
    assert context.to_ref().artifact_hash == context.content_hash
    context.assert_can_invoke(
        plan.nodes[0],
        source_ids=compiled.scope_grant.authorized_source_ids,
        at=compiled.scope_grant.issued_at,
    )


def test_v2_rejects_binding_or_query_spec_hash_tamper() -> None:
    compiled, _, _, binding, _ = _case()
    binding_payload = binding.model_dump(mode="json")
    binding_payload["content_hash"] = "0" * 64
    with pytest.raises(ValidationError, match="binding v2 content hash mismatch"):
        ExecutionScopeBindingV2.model_validate(binding_payload)

    spec_payload = compiled.query_spec.model_dump(mode="json")
    spec_payload["content_hash"] = "0" * 64
    with pytest.raises(ValidationError, match="query spec content hash mismatch"):
        GovernedAnalyticsQuerySpecV1.model_validate(spec_payload)


def test_v2_rejects_profile_source_binding_and_policy_closure_tamper() -> None:
    compiled, plan, request, binding, _ = _case()
    other_profile = _profile(content_fingerprint="f" * 64)
    with pytest.raises(ValidationError, match="DataProfile closure mismatch"):
        build_execution_control_context_v2(
            plan,
            context_id="execution-context:wrong-profile",
            binding=binding,
            grant=compiled.scope_grant,
            query_spec=compiled.query_spec,
            data_profiles=(other_profile,),
            source_bindings=(compiled.source_binding,),
            row_policies=(compiled.row_policy,),
            field_policies=(compiled.field_policy,),
            validated_at=compiled.scope_grant.issued_at,
        )

    bad_source = compiled.source_binding.model_copy(update={"content_hash": "0" * 64})
    with pytest.raises(ExecutionScopeViolation, match="EXECUTION_V2_BINDING_INVALID"):
        _bind(compiled, plan, request, source_bindings=(bad_source,))

    other_policy = compiled.row_policy.model_copy(update={"content_hash": "0" * 64})
    with pytest.raises(ExecutionScopeViolation, match="EXECUTION_V2_BINDING_INVALID"):
        _bind(compiled, plan, request, row_policies=(other_policy,))


def test_v2_retry_keeps_plan_and_accepts_only_child_grant_bound_narrower_spec() -> None:
    compiled, plan, request, _, parent = _case()
    grant = _child_grant(compiled.scope_grant)
    spec = _child_spec(compiled.query_spec, grant)

    binding = _bind(
        compiled,
        plan,
        request,
        grant=grant,
        query_spec=spec,
        revision=2,
        parent_context=parent,
    )
    context = build_execution_control_context_v2(
        plan,
        context_id="execution-context:p0-sales-v2:retry-2",
        binding=binding,
        grant=grant,
        query_spec=spec,
        data_profiles=(compiled.data_profile,),
        source_bindings=(compiled.source_binding,),
        row_policies=(compiled.row_policy,),
        field_policies=(compiled.field_policy,),
        validated_at=grant.issued_at,
    )

    assert binding.plan_ref == parent.binding.plan_ref
    assert binding.parent_binding_ref == parent.binding.to_ref()
    assert spec.is_same_or_narrower_retry_of(compiled.query_spec) is False
    spec.require_same_or_narrower_retry_of_v2(
        compiled.query_spec,
        current_scope_grant_ref=grant.to_execution_ref(),
    )
    assert context.binding.scope_grant_ref == grant.to_execution_ref()


def test_v2_retry_rejects_old_grant_ref_missing_parent_hash_or_scope_expansion() -> None:
    compiled, plan, request, _, parent = _case()
    child = _child_grant(compiled.scope_grant)
    child_spec = _child_spec(compiled.query_spec, child)
    with pytest.raises(ExecutionScopeViolation, match="EXECUTION_RETRY_PLAN_CHANGED"):
        _bind(
            compiled,
            plan.model_copy(update={"max_calls": 2}),
            request,
            grant=child,
            query_spec=child_spec,
            revision=2,
            parent_context=parent,
        )

    old_grant_spec = _child_spec(compiled.query_spec, compiled.scope_grant)
    with pytest.raises(ExecutionScopeViolation, match="QUERY_SPEC_BROADENED"):
        _bind(
            compiled,
            plan,
            request,
            grant=child,
            query_spec=old_grant_spec,
            revision=2,
            parent_context=parent,
        )

    no_parent_hash = _child_grant(compiled.scope_grant, parent_grant_hash=None)
    no_parent_spec = _child_spec(compiled.query_spec, no_parent_hash)
    with pytest.raises(ExecutionScopeViolation, match="SCOPE_BROADENED"):
        _bind(
            compiled,
            plan,
            request,
            grant=no_parent_hash,
            query_spec=no_parent_spec,
            revision=2,
            parent_context=parent,
        )

    expanded = _child_grant(
        compiled.scope_grant,
        authorized_source_ids=tuple(
            sorted((*compiled.scope_grant.authorized_source_ids, "extra-source"))
        ),
    )
    expanded_spec = _child_spec(compiled.query_spec, expanded)
    with pytest.raises(ExecutionScopeViolation, match="SCOPE_BROADENED"):
        _bind(
            compiled,
            plan,
            request,
            grant=expanded,
            query_spec=expanded_spec,
            revision=2,
            parent_context=parent,
        )


def test_v1_binding_and_context_remain_unchanged() -> None:
    legacy_plan = bound_plan(
        [ExecutionNode(node_id="lookup", tool_name="business_lookup", requirement_ids=["record"])]
    )

    legacy = build_execution_control_context(legacy_plan, validated_at=NOW)

    assert legacy.plan.scope_binding is not None
    assert "schema_version" not in type(legacy).model_fields
    assert "content_hash" not in type(legacy).model_fields
    assert legacy.binding.runtime_ref.contract_version == "tool-result.v1"
