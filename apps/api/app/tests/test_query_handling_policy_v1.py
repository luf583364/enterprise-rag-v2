import pytest

from app.domain.agent_run.understanding import DeliverableSpec, UnderstandingCandidate
from app.domain.query_routing.query_handling_policy import (
    ExecutionCompatibility,
    GoalMappingFacts,
    PolicyAccessFacts,
    SlotResolutionFacts,
    decide_query_handling,
)


def _candidate(
    *,
    workspace_candidate: str = "business",
    intent_families: tuple[str, ...] = (),
    intent_subtypes: tuple[str, ...] = (),
    confidence: float = 0.9,
) -> UnderstandingCandidate:
    return UnderstandingCandidate(
        workspace_candidate=workspace_candidate,
        task_candidate="test_task",
        intent_families=intent_families,
        intent_subtypes=intent_subtypes,
        deliverable_spec=DeliverableSpec(response_mode="answer_only"),
        confidence=confidence,
    )


def _mapping(
    goal_types: tuple[str, ...],
    *,
    mapping_origin: str = "explicit_candidate",
) -> GoalMappingFacts:
    return GoalMappingFacts(
        goal_types=goal_types,
        mapping_origin=mapping_origin,
        all_registered=True,
        dag_valid=True,
    )


@pytest.mark.parametrize(
    ("candidate", "mapping", "execution", "access", "expected_action", "expected_reason"),
    [
        (
            _candidate(intent_families=("business_lookup",)),
            _mapping(("business.order.lookup",)),
            ExecutionCompatibility(outcome="available"),
            PolicyAccessFacts(outcome="full"),
            "route",
            "REGISTERED_GOAL_ROUTED",
        ),
        (
            _candidate(
                intent_families=("descriptive_analysis", "analytical_delivery"),
                intent_subtypes=("report_delivery",),
            ),
            _mapping(
                ("business.descriptive_analysis", "delivery.report_request"),
            ),
            ExecutionCompatibility(outcome="available"),
            PolicyAccessFacts(outcome="full"),
            "route_composite",
            "REGISTERED_COMPOSITE_GOALS_ROUTED",
        ),
        (
            _candidate(intent_families=("descriptive_analysis",)),
            _mapping(
                ("business.descriptive_analysis",),
                mapping_origin="taxonomy",
            ),
            ExecutionCompatibility(outcome="available"),
            PolicyAccessFacts(outcome="full"),
            "governed_plan",
            "TAXONOMY_GOAL_MAPPED",
        ),
        (
            _candidate(intent_families=("other",)),
            _mapping((), mapping_origin="none"),
            ExecutionCompatibility(outcome="not_applicable"),
            PolicyAccessFacts(outcome="not_evaluated"),
            "unsupported",
            "CAPABILITY_NOT_AVAILABLE",
        ),
        (
            _candidate(workspace_candidate="clarify", confidence=0.4),
            _mapping((), mapping_origin="none"),
            ExecutionCompatibility(outcome="not_applicable"),
            PolicyAccessFacts(outcome="not_evaluated"),
            "clarify",
            "SEMANTIC_CANDIDATE_UNAVAILABLE",
        ),
        (
            _candidate(intent_families=("business_lookup",)),
            _mapping(("business.order.lookup",)),
            ExecutionCompatibility(outcome="available"),
            PolicyAccessFacts(outcome="denied", reason_codes=("SCOPE_NOT_AVAILABLE",)),
            "reject",
            "SCOPE_NOT_AVAILABLE",
        ),
        (
            _candidate(intent_families=("general_conversation",)),
            _mapping(("conversation.social_reply",)),
            ExecutionCompatibility(outcome="available"),
            PolicyAccessFacts(outcome="full"),
            "direct_answer_no_tools",
            "DIRECT_ANSWER_NO_TOOLS",
        ),
    ],
)
def test_seven_controlled_actions_are_table_driven(
    candidate,
    mapping,
    execution,
    access,
    expected_action,
    expected_reason,
) -> None:
    decision = decide_query_handling(
        candidate=candidate,
        goal_mapping=mapping,
        slot_resolution=SlotResolutionFacts(),
        execution_compatibility=execution,
        policy_access=access,
    )

    assert decision.action == expected_action
    assert expected_reason in decision.reason_codes


def test_missing_slot_is_clarification_not_unsupported() -> None:
    decision = decide_query_handling(
        candidate=_candidate(intent_families=("descriptive_analysis",)),
        goal_mapping=_mapping(("business.descriptive_analysis",)),
        slot_resolution=SlotResolutionFacts(missing_requirements=("time_scope",)),
        execution_compatibility=ExecutionCompatibility(outcome="available"),
        policy_access=PolicyAccessFacts(outcome="not_evaluated"),
    )

    assert decision.action == "clarify"
    assert decision.reason_codes == ("REQUIRED_SLOT_MISSING",)
    assert decision.missing_requirements == ("time_scope",)


def test_authorization_denial_is_not_hidden_by_execution_incompatibility() -> None:
    decision = decide_query_handling(
        candidate=_candidate(
            intent_families=("business_lookup", "analytical_delivery"),
            intent_subtypes=("report_delivery",),
        ),
        goal_mapping=_mapping(("business.order.lookup", "delivery.report_request")),
        slot_resolution=SlotResolutionFacts(),
        execution_compatibility=ExecutionCompatibility(
            outcome="unavailable",
            reason_codes=("COMPOSITE_GOAL_MAPPING_NOT_AVAILABLE",),
        ),
        policy_access=PolicyAccessFacts(
            outcome="denied",
            reason_codes=("SCOPE_NOT_AVAILABLE",),
        ),
    )

    assert decision.action == "reject"
    assert decision.reason_codes == ("SCOPE_NOT_AVAILABLE",)


def test_lossy_composite_mapping_is_explicitly_unsupported() -> None:
    decision = decide_query_handling(
        candidate=_candidate(
            intent_families=("business_lookup", "analytical_delivery"),
            intent_subtypes=("report_delivery",),
        ),
        goal_mapping=_mapping(("business.order.lookup", "delivery.report_request")),
        slot_resolution=SlotResolutionFacts(),
        execution_compatibility=ExecutionCompatibility(
            outcome="unavailable",
            reason_codes=("COMPOSITE_GOAL_MAPPING_NOT_AVAILABLE",),
        ),
        policy_access=PolicyAccessFacts(outcome="full"),
    )

    assert decision.action == "unsupported"
    assert decision.reason_codes == ("COMPOSITE_GOAL_MAPPING_NOT_AVAILABLE",)
    assert decision.goal_types == (
        "business.order.lookup",
        "delivery.report_request",
    )


@pytest.mark.parametrize(
    "candidate",
    [
        _candidate(intent_families=("other",)),
        _candidate(
            intent_families=("analytical_delivery",),
            intent_subtypes=("causal_explanation",),
        ),
    ],
)
def test_unsupported_semantics_cannot_smuggle_a_registered_goal(candidate) -> None:
    decision = decide_query_handling(
        candidate=candidate,
        goal_mapping=_mapping(("business.descriptive_analysis",)),
        slot_resolution=SlotResolutionFacts(),
        execution_compatibility=ExecutionCompatibility(outcome="available"),
        policy_access=PolicyAccessFacts(outcome="full"),
    )

    assert decision.action == "unsupported"
    assert decision.reason_codes == ("CAPABILITY_NOT_AVAILABLE",)


def test_prohibited_policy_outcome_has_highest_priority() -> None:
    decision = decide_query_handling(
        candidate=_candidate(workspace_candidate="clarify", confidence=0.1),
        goal_mapping=_mapping((), mapping_origin="none"),
        slot_resolution=SlotResolutionFacts(missing_requirements=("entity",)),
        execution_compatibility=ExecutionCompatibility(outcome="not_applicable"),
        policy_access=PolicyAccessFacts(
            outcome="prohibited",
            reason_codes=("OPERATION_PROHIBITED",),
        ),
    )

    assert decision.action == "reject"
    assert decision.reason_codes == ("OPERATION_PROHIBITED",)
