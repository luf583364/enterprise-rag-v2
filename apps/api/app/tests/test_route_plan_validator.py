from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.domain.query_routing.goal_registry import GoalRegistry
from app.domain.query_routing.query_envelope import DeliveryPreference, RequestedResources
from app.domain.query_routing.route_plan import (
    ClarificationRequest,
    EvidenceRequirement,
    GoalSpec,
    PolicySummary,
    QueryResolution,
    RequestRef,
    RoutePlan,
    RoutePlanLineage,
    RouteScope,
    ScopeIntent,
)
from app.domain.query_routing.route_plan_validator import (
    RoutePlanValidationError,
    RoutePlanValidator,
)
from app.tests.test_authorized_scope_grant import _grant as scope_grant

NOW = datetime(2026, 7, 20, 8, 30, tzinfo=UTC)


def _grant():
    return scope_grant(
        requested_goal_types=("business.order.lookup", "delivery.report_request"),
        authorized_goal_types=("business.order.lookup", "delivery.report_request"),
        authorized_capability_ids=("business_lookup", "report_generation"),
    )


@pytest.fixture
def registry() -> GoalRegistry:
    path = Path(__file__).resolve().parents[2] / "config" / "goal_registry.example.yaml"
    return GoalRegistry.from_yaml(path)


def _goal(
    goal_id: str = "goal-order",
    *,
    ordinal: int = 1,
    goal_type: str = "business.order.lookup",
    domain: str = "business",
    resolved_slot_refs: tuple[str, ...] = ("slot:business_identifier:order-1",),
    evidence_kinds: tuple[str, ...] = ("business_record",),
    depends_on_goal_ids: tuple[str, ...] = (),
) -> GoalSpec:
    return GoalSpec(
        goal_id=goal_id,
        ordinal=ordinal,
        domain=domain,
        goal_type=goal_type,
        objective="查询业务结果",
        standalone_query="查询订单 RD12345678",
        entity_refs=("entity:order:RD12345678",),
        resolved_slot_refs=resolved_slot_refs,
        evidence_requirements=tuple(
            EvidenceRequirement(
                requirement_id=f"requirement-{goal_id}-{index}",
                evidence_kind=kind,
                required=True,
                must_cite=True,
            )
            for index, kind in enumerate(evidence_kinds, start=1)
        ),
        depends_on_goal_ids=depends_on_goal_ids,
        confidence=0.98,
        reason_codes=("DETERMINISTIC_SLOT",),
    )


def _report_goal(*, ordinal: int = 2, depends_on: tuple[str, ...] = ("goal-order",)) -> GoalSpec:
    return _goal(
        "goal-report",
        ordinal=ordinal,
        goal_type="delivery.report_request",
        resolved_slot_refs=("slot:report_scope:report-1",),
        evidence_kinds=(),
        depends_on_goal_ids=depends_on,
    )


def _plan(registry: GoalRegistry, *, goals: tuple[GoalSpec, ...] | None = None) -> RoutePlan:
    return RoutePlan(
        route_plan_id="route-plan-1",
        revision=1,
        disposition="proceed",
        request_ref=RequestRef(
            request_id="req-1",
            trace_id="req-1",
            query_envelope_hash="b" * 64,
            context_packet_id="context-1",
            context_packet_revision=1,
        ),
        query_resolution=QueryResolution(
            effective_query="查询订单 RD12345678 并生成报表",
            dialogue_act="request_information",
            conversation_action="new_query",
            relation_type="standalone",
        ),
        goals=goals or (_goal(), _report_goal()),
        scope=RouteScope(
            scope_intent=ScopeIntent(
                requested_resource_refs=RequestedResources(),
                inferred_entity_refs=("entity:order:RD12345678",),
                derivation="deterministic_slot",
            ),
            authorized_scope_grant_ref=_grant().to_ref(),
            scope_outcome="full",
        ),
        delivery_intent=DeliveryPreference(mode="report", stream=False),
        policy_summary=PolicySummary(
            semantic_confidence=0.98,
            deterministic_rule_hits=("business_identifier",),
            goal_registry_version=registry.registry_version,
            slot_schema_version="slot-schema.v1",
            policy_snapshot_version="policy.v1",
        ),
        lineage=RoutePlanLineage(),
    )


def test_valid_composite_plan_has_stable_topological_ordinals(registry: GoalRegistry) -> None:
    plan = _plan(registry)

    validated = RoutePlanValidator(registry).validate(plan, grant=_grant())

    assert validated == plan
    assert validated.goals[1].depends_on_goal_ids == ("goal-order",)


@pytest.mark.parametrize(
    ("update", "message"),
    [
        ({"goal_type": "future.unimplemented.goal"}, "UNREGISTERED_GOAL_TYPE"),
        ({"domain": "knowledge"}, "GOAL_DOMAIN_MISMATCH"),
        ({"evidence_requirements": ()}, "MISSING_REQUIRED_EVIDENCE_KIND"),
    ],
)
def test_registry_semantics_fail_closed(
    registry: GoalRegistry,
    update: dict[str, object],
    message: str,
) -> None:
    invalid_goal = _goal().model_copy(update=update)
    plan = _plan(registry, goals=(invalid_goal,))

    with pytest.raises(RoutePlanValidationError, match=message):
        RoutePlanValidator(registry).validate(plan, grant=_grant())


def test_unsupported_evidence_kind_is_rejected(registry: GoalRegistry) -> None:
    knowledge_evidence = EvidenceRequirement(
        requirement_id="requirement-wrong-kind",
        evidence_kind="temporary_attachment",
    )
    invalid_goal = _goal().model_copy(update={"evidence_requirements": (knowledge_evidence,)})

    with pytest.raises(RoutePlanValidationError, match="EVIDENCE_KIND_NOT_ALLOWED"):
        RoutePlanValidator(registry).validate(
            _plan(registry, goals=(invalid_goal,)), grant=_grant()
        )


def test_proceed_requires_registry_blocking_slot_refs(registry: GoalRegistry) -> None:
    unresolved = _goal(resolved_slot_refs=())

    with pytest.raises(RoutePlanValidationError, match="BLOCKING_SLOT_UNRESOLVED"):
        RoutePlanValidator(registry).validate(_plan(registry, goals=(unresolved,)), grant=_grant())


def test_clarify_carries_unresolved_registry_slots(registry: GoalRegistry) -> None:
    payload = _plan(registry, goals=(_goal(resolved_slot_refs=()),)).model_dump(mode="json")
    payload.update(
        {
            "disposition": "clarify",
            "policy_summary": {
                **payload["policy_summary"],
                "missing_requirements": ["business_identifier"],
            },
            "clarification": ClarificationRequest(
                clarification_id="clarification-1",
                pending_route_state_ref="pending-1",
                missing_requirements=("business_identifier",),
                safe_question="请提供订单号、运单号或牌号。",
                attempt=1,
                max_attempts=2,
                expires_at=NOW + timedelta(minutes=10),
                resume_token="opaque-token",
            ).model_dump(mode="json"),
        }
    )

    validated = RoutePlanValidator(registry).validate(payload)

    assert validated.disposition == "clarify"


def test_registry_version_and_ordinal_sequence_are_exact(registry: GoalRegistry) -> None:
    version_mismatch = _plan(registry).model_copy(
        update={
            "policy_summary": _plan(registry).policy_summary.model_copy(
                update={"goal_registry_version": "stale-version"}
            )
        }
    )
    ordinal_gap = _plan(
        registry,
        goals=(_goal(), _report_goal(ordinal=3)),
    )

    with pytest.raises(RoutePlanValidationError, match="GOAL_REGISTRY_VERSION_MISMATCH"):
        RoutePlanValidator(registry).validate(version_mismatch)
    with pytest.raises(RoutePlanValidationError, match="GOAL_ORDINAL_SEQUENCE_INVALID"):
        RoutePlanValidator(registry).validate(ordinal_gap)


def test_dependency_must_precede_dependent_goal(registry: GoalRegistry) -> None:
    first = _report_goal(ordinal=1, depends_on=("goal-order",))
    second = _goal(ordinal=2)
    plan = _plan(registry, goals=(first, second))

    with pytest.raises(RoutePlanValidationError, match="GOAL_DEPENDENCY_ORDER_INVALID"):
        RoutePlanValidator(registry).validate(plan)


@pytest.mark.parametrize(
    "field",
    ["tool_id", "sql", "table_name", "connector", "top-k", "model_parameters"],
)
def test_serialized_plan_rejects_forbidden_execution_fields(
    registry: GoalRegistry,
    field: str,
) -> None:
    payload = _plan(registry).model_dump(mode="json")
    payload["goals"][0][field] = "forbidden"

    with pytest.raises(RoutePlanValidationError, match="FORBIDDEN_EXECUTION_FIELD"):
        RoutePlanValidator(registry).validate(payload)


def test_disposition_contract_is_revalidated_for_raw_payload(registry: GoalRegistry) -> None:
    payload = _plan(registry).model_dump(mode="json")
    payload["goals"] = []

    with pytest.raises(ValidationError, match="proceed requires at least one goal"):
        RoutePlanValidator(registry).validate(payload)


def test_validator_module_has_no_runtime_or_provider_dependency() -> None:
    import inspect
    import app.domain.query_routing.route_plan_validator as validator_module

    source = inspect.getsource(validator_module)
    assert "app.infrastructure" not in source
    assert "app.application" not in source
    assert "domain.db" not in source
    assert "domain.agent_run" not in source
