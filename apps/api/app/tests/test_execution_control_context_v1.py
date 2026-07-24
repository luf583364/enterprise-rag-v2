from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.application.execution_control_context import (
    ExecutionScopeViolation,
    bind_execution_plan,
    build_execution_control_context,
)
from app.domain.agent_run.execution_plan import ExecutionNode
from app.tests._execution_control_fixtures import (
    NOW,
    bound_plan,
    grant_for_binding,
)


def test_bound_context_carries_request_plan_grant_runtime_and_policy_refs() -> None:
    plan = bound_plan(
        [
            ExecutionNode(
                node_id="lookup",
                tool_name="business_lookup",
                source_ids=("sales_smoke",),
                entity_refs=("company-1",),
                requirement_ids=["record"],
            )
        ],
        entities=("company-1",),
    )

    context = build_execution_control_context(plan, validated_at=NOW)

    assert context.agent_run_id == "run-1"
    assert context.binding.scope_grant_ref.grant_hash
    assert context.binding.row_policy_refs == ("row-v1",)
    assert context.plan_ref.execution_plan_hash


def test_unbound_expired_or_tampered_plan_fails_closed() -> None:
    node = ExecutionNode(node_id="lookup", tool_name="business_lookup", requirement_ids=["record"])
    bound = bound_plan([node])

    with pytest.raises(ExecutionScopeViolation, match="EXECUTION_PLAN_NOT_SCOPE_BOUND"):
        build_execution_control_context(
            bound.model_copy(update={"scope_binding": None}), validated_at=NOW
        )
    with pytest.raises(ValidationError, match="expired"):
        build_execution_control_context(bound, validated_at=NOW + timedelta(minutes=6))

    binding = bound.scope_binding
    assert binding is not None
    tampered_binding = binding.model_copy(update={"actor_id": "other-user"})
    tampered = bound.model_copy(update={"scope_binding": tampered_binding})
    with pytest.raises(ValidationError, match="actor identity mismatch"):
        build_execution_control_context(tampered, validated_at=NOW)


def test_actor_and_workspace_mismatch_are_rejected_during_binding() -> None:
    node = ExecutionNode(node_id="lookup", tool_name="business_lookup", requirement_ids=["record"])
    with pytest.raises(ExecutionScopeViolation, match="ACTOR_SCOPE_MISMATCH"):
        bound_plan([node], request_actor_id="other-user")
    with pytest.raises(ExecutionScopeViolation, match="WORKSPACE_SCOPE_MISMATCH"):
        bound_plan([node], request_workspace="business")


def test_node_capability_and_source_are_validated_before_runtime() -> None:
    with pytest.raises(ValidationError, match="approved capabilities must exactly match"):
        build_execution_control_context(
            bound_plan(
                [
                    ExecutionNode(
                        node_id="lookup",
                        tool_name="business_lookup",
                        capability_id="descriptive_analytics",
                        requirement_ids=["record"],
                    )
                ]
            ).model_copy(
                update={
                    "nodes": [
                        ExecutionNode(
                            node_id="lookup",
                            tool_name="business_lookup",
                            capability_id="unknown-capability",
                            requirement_ids=["record"],
                        )
                    ]
                }
            ),
            validated_at=NOW,
        )


@pytest.mark.parametrize(
    ("runtime_field", "value", "expected_code"),
    [
        (
            "capability_registry_version",
            "cap-other",
            "CAPABILITY_REGISTRY_VERSION_MISMATCH",
        ),
        (
            "runtime_data_profile_version",
            "profile-other",
            "DATA_PROFILE_VERSION_MISMATCH",
        ),
        (
            "source_binding_version",
            "binding-other",
            "SOURCE_BINDING_VERSION_MISMATCH",
        ),
    ],
)
def test_runtime_versions_must_match_the_grant(
    runtime_field,
    value,
    expected_code,
) -> None:
    plan = bound_plan(
        [
            ExecutionNode(
                node_id="lookup",
                tool_name="business_lookup",
                requirement_ids=["record"],
            )
        ]
    )
    binding = plan.scope_binding
    assert binding is not None

    with pytest.raises(ExecutionScopeViolation, match=expected_code):
        bind_execution_plan(
            plan.model_copy(update={"scope_binding": None}),
            grant=grant_for_binding(binding),
            request_ref=binding.request_ref,
            runtime_ref=binding.runtime_ref.model_copy(
                update={runtime_field: value}
            ),
            route_plan_id=binding.route_plan_id,
            route_plan_revision=binding.route_plan_revision,
            route_plan_hash=binding.route_plan_hash,
        )
