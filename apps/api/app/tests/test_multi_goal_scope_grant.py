"""Dormant v3 grant invariants; no authorization issuer or route cutover."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from pathlib import Path

from app.domain.query_routing.goal_registry import GoalRegistry
from app.domain.query_routing.scope_grant import (
    AuthorizationScopeSealV1,
    AuthorizedScopeGrant,
    AuthorizedScopeGrantV3,
    ScopeBroadeningError,
    assert_scope_not_broadened,
)
from app.domain.query_routing.route_plan_validator import (
    RoutePlanValidationError,
    RoutePlanValidator,
)
from app.tests.test_authorized_scope_grant import _grant
from app.tests.test_route_plan_validator import _plan


def _v3(**overrides: object) -> AuthorizedScopeGrantV3:
    base = _grant(authorized_entity_ids=("company-a", "company-b"))
    payload = base.model_dump(mode="json") | {
        "schema_version": "authorized-scope-grant.v3",
        "grant_version": "authorized-scope-grant.v3",
        "query_envelope_hash": "a" * 64,
        "release_id": "release-test-v1",
        "goal_registry_version": "goal-registry-test-v1",
        "goal_grants": [
            {
                "goal_id": "goal:1",
                "goal_type": "business.descriptive_analysis",
                "outcome": "authorized",
                "authorized_capability_ids": ["descriptive_analytics"],
                "authorized_source_ids": ["sales_smoke"],
                "authorized_entity_ids": ["company-a"],
                "row_policy_refs": ["row-policy:analyst-smoke-v1"],
                "field_policy_refs": ["field-policy:analyst-smoke-v1"],
            },
            {
                "goal_id": "goal:2",
                "goal_type": "business.descriptive_analysis",
                "outcome": "authorized",
                "authorized_capability_ids": ["descriptive_analytics"],
                "authorized_source_ids": ["sales_smoke"],
                "authorized_entity_ids": ["company-b"],
                "row_policy_refs": ["row-policy:analyst-smoke-v1"],
                "field_policy_refs": ["field-policy:analyst-smoke-v1"],
            },
            {
                "goal_id": "goal:3",
                "goal_type": "delivery.report_request",
                "outcome": "authorized",
                "authorized_capability_ids": ["report_generation"],
            },
        ],
    }
    payload.update(overrides)
    return AuthorizedScopeGrantV3.model_validate(payload)


def test_same_type_goals_have_distinct_scopes_and_hash_identity() -> None:
    grant = _v3()
    assert len(grant.goal_grants) == 3
    assert grant.goal_grants[0].authorized_entity_ids == ("company-a",)
    assert grant.goal_grants[1].authorized_entity_ids == ("company-b",)
    assert grant.release_id == "release-test-v1"
    assert (
        grant.grant_hash
        == AuthorizedScopeGrantV3.model_validate(grant.model_dump(mode="json")).grant_hash
    )
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        AuthorizedScopeGrant.model_validate(grant.model_dump(mode="json"))


def test_goal_scope_cannot_broaden_request_or_duplicate_instance() -> None:
    grant = _v3()
    goals = [item.model_dump(mode="json") for item in grant.goal_grants]
    goals[0]["authorized_entity_ids"] = ["hidden-company"]
    with pytest.raises(ValidationError, match="goal scope broadens request authorized_entity_ids"):
        _v3(goal_grants=goals)
    goals[0] = goals[1]
    with pytest.raises(ValidationError, match="goal grant ids must be unique"):
        _v3(goal_grants=goals)


def test_one_denied_instance_cannot_become_partial_execution() -> None:
    grant = _v3()
    goals = [item.model_dump(mode="json") for item in grant.goal_grants]
    goals[1] = {
        "goal_id": "goal:2",
        "goal_type": "business.descriptive_analysis",
        "outcome": "denied",
    }
    with pytest.raises(ValidationError, match="mixed authorized and denied goals cannot proceed"):
        _v3(goal_grants=goals)
    goals[1]["authorized_entity_ids"] = ["company-b"]
    with pytest.raises(ValidationError, match="denied goal cannot carry authorized scope"):
        _v3(goal_grants=goals)


def test_denied_request_has_no_authorized_instance_or_resource() -> None:
    grant = _v3()
    denied = _v3(
        authorized_goal_types=(),
        authorized_capability_ids=(),
        authorized_source_ids=(),
        authorized_entity_ids=(),
        row_policy_refs=(),
        field_policy_refs=(),
        scope_outcome="denied",
        denied_reason_codes=("SCOPE_NOT_AVAILABLE",),
        goal_grants=[
            {"goal_id": item.goal_id, "goal_type": item.goal_type, "outcome": "denied"}
            for item in grant.goal_grants
        ],
    )
    assert denied.scope_outcome == "denied"
    assert all(item.outcome == "denied" for item in denied.goal_grants)
    assert denied.authorized_source_ids == ()


def test_v3_cannot_use_old_route_or_execution_ref_before_wiring() -> None:
    grant = _v3()
    with pytest.raises(ValueError, match="RoutePlan binding unavailable"):
        grant.to_ref()
    with pytest.raises(ValueError, match="execution binding unavailable"):
        grant.to_execution_ref()


def test_retry_cannot_change_grant_version_or_broaden_goal_instance() -> None:
    previous = _v3()
    goals = [item.model_dump(mode="json") for item in previous.goal_grants]
    goals[0]["authorized_entity_ids"] = ["company-a", "company-b"]
    current = _v3(
        grant_id="grant-2",
        parent_grant_hash=previous.grant_hash,
        goal_grants=goals,
    )
    with pytest.raises(ScopeBroadeningError, match="broadened goal goal:1 authorized_entity_ids"):
        assert_scope_not_broadened(previous, current)
    with pytest.raises(ScopeBroadeningError, match="contract version"):
        assert_scope_not_broadened(_grant(), previous)
    changed_release = _v3(
        grant_id="grant-3", parent_grant_hash=previous.grant_hash, release_id="release-other"
    )
    with pytest.raises(ScopeBroadeningError, match="release_id"):
        assert_scope_not_broadened(previous, changed_release)


def test_document_clarification_scope_seal_accepts_only_same_fresh_scope() -> None:
    previous = _grant(
        knowledge_base_ids=("kb-a", "kb-b"),
        document_ids=("doc-a", "doc-b"),
    )
    seal = AuthorizationScopeSealV1.from_grant(previous)
    current = _grant(
        grant_id="grant-2",
        request_id="req-2",
        trace_id="req-2",
        knowledge_base_ids=("kb-a", "kb-b"),
        document_ids=("doc-a", "doc-b"),
    )
    seal.require_same_fresh_scope(current, now=previous.issued_at)
    assert seal.original_grant_ref.grant_hash == previous.grant_hash
    assert "doc-a" not in seal.model_dump_json()
    assert "kb-a" not in seal.model_dump_json()


@pytest.mark.parametrize(
    "changed",
    [
        {"knowledge_base_ids": ("kb-a", "kb-c")},
        {"document_ids": ("doc-a", "doc-c")},
        {"document_ids": ("doc-a",)},
        {"authorized_source_ids": ("other-source",)},
        {"authorized_entity_ids": ("other-company",)},
        {"authorized_capability_ids": ("descriptive_analytics",)},
        {"row_policy_refs": ("row-policy:changed",)},
        {"field_policy_refs": ("field-policy:changed",)},
        {"role": "admin"},
        {"source_binding_version": "binding-v2"},
    ],
)
def test_document_clarification_scope_seal_fails_closed_on_change(changed: dict) -> None:
    previous = _grant(
        knowledge_base_ids=("kb-a", "kb-b"),
        document_ids=("doc-a", "doc-b"),
    )
    seal = AuthorizationScopeSealV1.from_grant(previous)
    current_fields = {
        "grant_id": "grant-2",
        "request_id": "req-2",
        "trace_id": "req-2",
        "knowledge_base_ids": ("kb-a", "kb-b"),
        "document_ids": ("doc-a", "doc-b"),
    } | changed
    current = _grant(**current_fields)
    with pytest.raises(ScopeBroadeningError, match="scope changed"):
        seal.require_same_fresh_scope(current, now=previous.issued_at)


def test_document_clarification_scope_seal_rejects_reuse_and_expiry() -> None:
    previous = _grant()
    seal = AuthorizationScopeSealV1.from_grant(previous)
    with pytest.raises(ScopeBroadeningError, match="fresh grant"):
        seal.require_same_fresh_scope(previous, now=previous.issued_at)
    current = _grant(grant_id="grant-2", request_id="req-2", trace_id="req-2")
    with pytest.raises(ScopeBroadeningError, match="ceiling expired"):
        seal.require_same_fresh_scope(current, now=previous.expires_at)
    with pytest.raises(ValueError, match="legacy full request grant"):
        AuthorizationScopeSealV1.from_grant(_v3())


def test_old_route_validator_rejects_v3_grant_and_forged_v3_ref() -> None:
    registry = GoalRegistry.from_yaml(
        Path(__file__).resolve().parents[2] / "config" / "goal_registry.example.yaml"
    )
    plan = _plan(registry)
    with pytest.raises(RoutePlanValidationError, match="GRANT_VERSION_UNSUPPORTED"):
        RoutePlanValidator(registry).validate(plan, grant=_v3())
    raw = plan.model_dump(mode="json")
    raw["scope"]["authorized_scope_grant_ref"]["grant_version"] = "authorized-scope-grant.v3"
    with pytest.raises(RoutePlanValidationError, match="GRANT_VERSION_UNSUPPORTED"):
        RoutePlanValidator(registry).validate(raw)


@pytest.mark.parametrize("count", [8, 10])
def test_grant_contract_keeps_repeated_goal_instances(count: int) -> None:
    entities = tuple(f"company-{index:02d}" for index in range(count))
    goals = [
        {
            "goal_id": f"goal:{index}",
            "goal_type": "business.descriptive_analysis",
            "outcome": "authorized",
            "authorized_capability_ids": ["descriptive_analytics"],
            "authorized_source_ids": ["sales_smoke"],
            "authorized_entity_ids": [entity],
        }
        for index, entity in enumerate(entities)
    ]
    grant = _v3(
        requested_goal_types=("business.descriptive_analysis",),
        authorized_goal_types=("business.descriptive_analysis",),
        authorized_capability_ids=("descriptive_analytics",),
        authorized_entity_ids=entities,
        goal_grants=goals,
    )
    assert len(grant.goal_grants) == count
    assert len({item.goal_id for item in grant.goal_grants}) == count
    assert len({item.authorized_entity_ids for item in grant.goal_grants}) == count
