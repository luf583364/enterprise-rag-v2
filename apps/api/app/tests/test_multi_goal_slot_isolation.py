"""Dormant v2 per-goal resolution: original spans, not request-wide guesses."""

from __future__ import annotations

import json
from datetime import date

import pytest

from app.application.query_routing.goal_routing_service import _taxonomy_candidate
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.resolver import DeterministicResolver, EntityReference
from app.domain.agent_run.understanding import (
    MultiGoalUnderstandingError,
    parse_understanding_candidate_v2,
)
from app.domain.context.query_plan import QueryPlan
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry


_REGISTRY = GoalRegistry(
    registry_version="test",
    goals=(
        GoalDefinition(goal_type="knowledge.question_answer", domain="knowledge"),
        GoalDefinition(
            goal_type="business.order.lookup",
            domain="business",
            blocking_slot_types=("business_identifier",),
        ),
        GoalDefinition(
            goal_type="business.descriptive_analysis",
            domain="business",
            blocking_slot_types=("time_scope",),
        ),
    ),
)


def _goal(query: str, text: str, ordinal: int, goal_type: str = "business.order.lookup") -> dict:
    start = query.index(text)
    return {
        "candidate_id": f"g{ordinal}",
        "ordinal": ordinal,
        "goal_type": goal_type,
        "objective": text,
        "standalone_query": query,  # deliberately broader than the original span
        "confidence": 0.95,
        "requirement_span": {"start": start, "end": start + len(text)},
        "output_intent": "answer",
    }


def _candidate(query: str, goals: list[dict], *, intent_families: list[str] | None = None):
    return parse_understanding_candidate_v2(
        json.dumps(
            {
                "schema_version": "understanding-candidate.v2",
                "workspace_candidate": "business",
                "task_candidate": "multi_goal",
                "intent_families": intent_families or [],
                "goal_candidates": goals,
                "unmapped_requirements": [],
                "deliverable_spec": {"response_mode": "answer_only"},
                "confidence": 0.95,
            }
        ),
        effective_query=query,
    )


def _packet(query: str) -> ContextPacket:
    return ContextPacket(
        context_packet_id="context:test",
        envelope=AgentRunEnvelope(
            request_id="request:test",
            raw_query=query,
            session_id=None,
            workspace_mode="business",
        ),
        effective_query=query,
        query_plan=QueryPlan(
            raw_query=query,
            action="pass_through",
            relation_type="standalone",
            effective_query=query,
            history_scope="none",
        ),
    )


def _resolve(query: str, candidate):
    return DeterministicResolver(reference_date=date(2026, 9, 24)).resolve_goals(
        candidate, _packet(query), goal_registry=_REGISTRY
    )


def test_order_and_time_are_isolated_from_other_goals_and_model_rewrites() -> None:
    query = "查订单 RD12345678；分析 2024年 销售订单数；查订单 RD87654321"
    candidate = _candidate(
        query,
        [
            _goal(query, "查订单 RD12345678", 1),
            _goal(query, "分析 2024年 销售订单数", 2, "business.descriptive_analysis"),
            _goal(query, "查订单 RD87654321", 3),
        ],
    )
    resolved = _resolve(query, candidate).goal_resolutions
    assert resolved[0].resolved_slot_refs != resolved[2].resolved_slot_refs
    assert resolved[0].time_scope is None
    assert resolved[1].time_scope.start == date(2024, 1, 1)
    assert resolved[2].time_scope is None
    assert all(not goal.missing_requirements for goal in resolved)


def test_approved_entities_and_dates_bind_to_their_own_goal_spans() -> None:
    class EntityRegistry:
        def resolve(self, mentions: list[str]) -> list[EntityReference]:
            query = mentions[0]
            if "东丽" in query:
                return [
                    EntityReference(
                        entity_id="company-toray", display_name="东丽", entity_type="company"
                    )
                ]
            if "其他公司" in query:
                return [
                    EntityReference(
                        entity_id="company-other", display_name="其他公司", entity_type="company"
                    )
                ]
            return []

    query = "分析东丽2024年销售；分析其他公司2025年销售"
    candidate = _candidate(
        query,
        [
            _goal(query, "分析东丽2024年销售", 1, "business.descriptive_analysis"),
            _goal(query, "分析其他公司2025年销售", 2, "business.descriptive_analysis"),
        ],
    )
    results = (
        DeterministicResolver(entity_registry=EntityRegistry(), reference_date=date(2026, 9, 24))
        .resolve_goals(candidate, _packet(query), goal_registry=_REGISTRY)
        .goal_resolutions
    )
    assert [item.entity_refs[0].entity_id for item in results] == ["company-toray", "company-other"]
    assert [item.time_scope.start.year for item in results] == [2024, 2025]


def test_overlapping_requirements_cannot_inherit_another_goals_conditions() -> None:
    query = "查订单 RD12345678 和 RD87654321"
    with pytest.raises(MultiGoalUnderstandingError, match="AMBIGUOUS_REQUIREMENT_SPANS"):
        _resolve(query, _candidate(query, [_goal(query, query, 1), _goal(query, query, 2)]))


def test_one_broad_goal_with_two_identifiers_has_explicit_missing_slot() -> None:
    query = "查订单 RD12345678 和 RD87654321"
    result = _resolve(query, _candidate(query, [_goal(query, query, 1)])).goal_resolutions[0]
    assert "AMBIGUOUS_BUSINESS_IDENTIFIER" in result.conflicts
    assert "business_identifier" in result.missing_requirements
    assert result.resolved_slot_refs == ()


def test_ten_same_type_goals_keep_ten_independent_identifier_refs() -> None:
    identifiers = [f"RD{index:08d}" for index in range(1, 11)]
    query = "查询订单：" + "、".join(identifiers)
    goals = [
        _goal(query, f"查询订单：{identifier}" if index == 1 else identifier, index)
        for index, identifier in enumerate(identifiers, start=1)
    ]
    resolved = _resolve(query, _candidate(query, goals)).goal_resolutions
    assert len(resolved) == 10
    assert len({goal.resolved_slot_refs for goal in resolved}) == 10
    assert all(not goal.missing_requirements for goal in resolved)


def test_request_summary_preserves_only_the_affected_goals_missing_slot() -> None:
    query = "查订单；另查订单 RD12345678"
    resolved = _resolve(
        query,
        _candidate(
            query,
            [
                _goal(query, "查订单", 1),
                _goal(query, "另查订单 RD12345678", 2),
            ],
        ),
    )
    assert resolved.missing_by_goal == (("g1", ("business_identifier",)),)
    assert resolved.goal_resolutions[1].missing_requirements == ()
    assert resolved.goal_resolutions[1].resolved_slot_refs


@pytest.mark.parametrize(
    "identifier", ["", "RD1234567", "RD12345678X", "RD12345678901234567", "EP12345678"]
)
def test_order_goal_requires_one_complete_rd_number_in_its_own_span(identifier: str) -> None:
    query = f"查订单 {identifier}；另查订单 RD87654321"
    result = _resolve(
        query,
        _candidate(
            query,
            [
                _goal(query, f"查订单 {identifier}", 1),
                _goal(query, "另查订单 RD87654321", 2),
            ],
        ),
    ).goal_resolutions
    assert "business_identifier" in result[0].missing_requirements
    assert not result[0].resolved_slot_refs
    assert result[1].missing_requirements == ()
    assert result[1].resolved_slot_refs


def test_model_candidate_identifier_cannot_override_original_goal_span() -> None:
    query = "查订单 RD12345678"
    goal = _goal(query, query, 1)
    goal["slot_candidates"] = [{"slot_type": "business_identifier", "value": "RD87654321"}]
    actual = _resolve(query, _candidate(query, [goal])).goal_resolutions[0]
    expected = _resolve(query, _candidate(query, [_goal(query, query, 1)])).goal_resolutions[0]
    assert actual.resolved_slot_refs == expected.resolved_slot_refs
    assert actual.conflicts == ("BUSINESS_IDENTIFIER_CANDIDATE_OVERRIDDEN",)


def test_unregistered_requirement_is_retained_without_taxonomy_fabrication() -> None:
    query = "导出产品清单"
    candidate = _candidate(
        query,
        [
            _goal(query, query, 1, "delivery.product_export"),
        ],
        intent_families=["business_lookup"],
    )
    result = _resolve(query, candidate)
    assert result.goal_resolutions == ()
    assert len(result.candidate.unmapped_requirements) == 1
    assert result.candidate.unmapped_requirements[0].safe_reason_code == "UNREGISTERED_GOAL"
    assert result.candidate.goal_candidates == ()
    with pytest.raises(MultiGoalUnderstandingError, match="MULTI_GOAL_TAXONOMY_FALLBACK_FORBIDDEN"):
        _taxonomy_candidate(candidate, query)


def test_resolver_rechecks_span_hash_against_current_packet() -> None:
    query = "查订单 RD12345678"
    candidate = _candidate(query, [_goal(query, query, 1)])
    with pytest.raises(MultiGoalUnderstandingError, match="REQUIREMENT_SPAN_MISMATCH"):
        _resolve("查订单 RD87654321", candidate)


def test_model_version_claim_stays_unresolved_until_catalog_basis_exists() -> None:
    query = "查最新制度"
    goal = _goal(query, query, 1, "knowledge.question_answer")
    goal["per_goal_constraints"] = [{"kind": "version", "value_candidate": "latest_effective"}]
    result = _resolve(query, _candidate(query, [goal])).goal_resolutions[0]
    assert result.version_intent == "unresolved"
    assert "version_basis" in result.missing_requirements


def test_latest_version_in_original_text_requires_basis_even_if_model_omits_constraint() -> None:
    query = "查最新制度"
    result = _resolve(
        query, _candidate(query, [_goal(query, query, 1, "knowledge.question_answer")])
    ).goal_resolutions[0]
    assert result.version_intent == "unresolved"
    assert "version_basis" in result.missing_requirements


def test_distinct_file_editions_each_stay_unresolved_without_catalog_identity() -> None:
    query = "查2023版差旅制度；查旧版差旅制度"
    result = _resolve(
        query,
        _candidate(
            query,
            [
                _goal(query, "查2023版差旅制度", 1, "knowledge.question_answer"),
                _goal(query, "查旧版差旅制度", 2, "knowledge.question_answer"),
            ],
        ),
    ).goal_resolutions
    assert len(result) == 2
    assert all(item.version_intent == "unresolved" for item in result)
    assert all("version_basis" in item.missing_requirements for item in result)
    assert result[0].candidate_id != result[1].candidate_id
