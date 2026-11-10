"""Explicit shared-time provenance without cross-goal slot guessing."""

from __future__ import annotations

import json
from datetime import date

import pytest

from app.application.query_routing.route_clarification_service import _resolved_goal_states
from app.domain.agent_run.resolver import DeterministicResolver
from app.domain.agent_run.understanding import (
    MultiGoalUnderstandingError,
    parse_understanding_candidate_v2,
)
from app.tests.test_multi_goal_slot_isolation import _REGISTRY, _packet


def _candidate(
    query: str,
    goal_texts: tuple[str, ...],
    *,
    source_text: str = "2024年分别",
    target_ids: tuple[str, ...] | None = None,
    scope_end: int | None = None,
    unmapped_text: str | None = None,
):
    goals = []
    for ordinal, text in enumerate(goal_texts, start=1):
        start = query.index(text)
        goals.append(
            {
                "candidate_id": f"g{ordinal}",
                "ordinal": ordinal,
                "goal_type": "business.descriptive_analysis",
                "objective": text,
                "standalone_query": query,
                "requirement_span": {"start": start, "end": start + len(text)},
                "output_intent": "answer",
                "confidence": 0.95,
            }
        )
    source_start = query.index(source_text)
    unmapped = []
    if unmapped_text:
        start = query.index(unmapped_text)
        unmapped.append(
            {
                "candidate_id": "u1",
                "ordinal": len(goals) + 1,
                "requirement_span": {"start": start, "end": start + len(unmapped_text)},
                "safe_reason_code": "CAPABILITY_NOT_AVAILABLE",
            }
        )
    payload = {
        "schema_version": "understanding-candidate.v2",
        "workspace_candidate": "business",
        "task_candidate": "multi_goal",
        "goal_candidates": goals,
        "unmapped_requirements": unmapped,
        "shared_constraints": [
            {
                "kind": "time",
                "source_span": {"start": source_start, "end": source_start + len(source_text)},
                "scope_span": {"start": source_start, "end": scope_end or len(query)},
                "target_candidate_ids": target_ids
                or tuple(f"g{i}" for i in range(1, len(goals) + 1)),
            }
        ],
        "deliverable_spec": {"response_mode": "answer_only"},
        "confidence": 0.95,
    }
    return parse_understanding_candidate_v2(json.dumps(payload), effective_query=query)


def _resolve(query: str, candidate):
    return DeterministicResolver(reference_date=date(2026, 9, 24)).resolve_goals(
        candidate, _packet(query), goal_registry=_REGISTRY
    )


def test_verified_shared_time_is_inherited_by_two_goals_with_one_origin() -> None:
    query = "2024年分别；分析东丽销售订单数；分析其他公司销售订单数"
    candidate = _candidate(query, ("分析东丽销售订单数", "分析其他公司销售订单数"))
    resolved = _resolve(query, candidate).goal_resolutions

    assert len(resolved) == 2
    assert [goal.time_scope.start.year for goal in resolved] == [2024, 2024]
    assert all(not goal.missing_requirements for goal in resolved)
    origins = {goal.inherited_constraint_origins for goal in resolved}
    assert origins == {(f"shared:time:{candidate.shared_constraints[0].source_span.text_sha256}",)}


def test_shared_scope_does_not_reach_an_independent_third_goal() -> None:
    query = "2024年分别；分析东丽销售；分析其他公司销售；分析第三公司销售"
    boundary = query.index("；分析第三公司销售")
    candidate = _candidate(
        query,
        ("分析东丽销售", "分析其他公司销售", "分析第三公司销售"),
        target_ids=("g1", "g2"),
        scope_end=boundary,
    )
    resolved = _resolve(query, candidate).goal_resolutions

    assert [goal.time_scope.start.year if goal.time_scope else None for goal in resolved] == [
        2024,
        2024,
        None,
    ]
    assert resolved[2].inherited_constraint_origins == ()
    assert "time_scope" in resolved[2].missing_requirements


def test_scope_must_name_every_contained_goal_and_no_unmapped_requirement() -> None:
    query = "2024年分别；分析东丽销售；分析其他公司销售；分析第三公司销售"
    with pytest.raises(MultiGoalUnderstandingError, match="SHARED_CONDITION_TARGET_MISMATCH"):
        _candidate(
            query, ("分析东丽销售", "分析其他公司销售", "分析第三公司销售"), target_ids=("g1", "g2")
        )

    query = "2024年分别；分析东丽销售；分析其他公司销售；导出未注册清单"
    with pytest.raises(MultiGoalUnderstandingError, match="SHARED_CONDITION_SCOPE_AMBIGUOUS"):
        _candidate(query, ("分析东丽销售", "分析其他公司销售"), unmapped_text="导出未注册清单")


def test_missing_marker_or_extra_action_cannot_hide_an_unmapped_purpose() -> None:
    query = "2024年；分析东丽销售；分析其他公司销售"
    with pytest.raises(MultiGoalUnderstandingError, match="SHARED_CONDITION_SCOPE_AMBIGUOUS"):
        _candidate(query, ("分析东丽销售", "分析其他公司销售"), source_text="2024年")

    query = "2024年分别导出清单；分析东丽销售；分析其他公司销售"
    with pytest.raises(MultiGoalUnderstandingError, match="SHARED_CONDITION_SCOPE_AMBIGUOUS"):
        _candidate(query, ("分析东丽销售", "分析其他公司销售"), source_text="2024年分别导出清单")


def test_local_time_conflict_is_not_overwritten_by_shared_time() -> None:
    query = "2024年分别；分析东丽2025年销售；分析其他公司销售"
    candidate = _candidate(query, ("分析东丽2025年销售", "分析其他公司销售"))
    first, second = _resolve(query, candidate).goal_resolutions

    assert first.time_scope is None
    assert "time_scope" in first.missing_requirements
    assert "SHARED_TIME_CONFLICT" in first.conflicts
    assert first.inherited_constraint_origins == ()
    assert second.time_scope.start.year == 2024


def test_ambiguous_shared_time_and_forged_span_are_rejected() -> None:
    query = "2024年和2025年分别；分析东丽销售；分析其他公司销售"
    candidate = _candidate(
        query, ("分析东丽销售", "分析其他公司销售"), source_text="2024年和2025年分别"
    )
    with pytest.raises(MultiGoalUnderstandingError, match="SHARED_CONDITION_UNRESOLVED"):
        _resolve(query, candidate)

    query = "2024年分别；分析东丽销售；分析其他公司销售"
    candidate = _candidate(query, ("分析东丽销售", "分析其他公司销售"))
    shared = candidate.shared_constraints[0]
    forged = shared.model_copy(
        update={"source_span": shared.source_span.model_copy(update={"start": 1})}
    )
    candidate = candidate.model_copy(update={"shared_constraints": (forged,)})
    with pytest.raises(MultiGoalUnderstandingError, match="SHARED_CONDITION_SPAN_MISMATCH"):
        _resolve(query, candidate)


def test_ten_goal_inheritance_preserves_each_instance() -> None:
    texts = tuple(f"分析企业{i:02d}销售" for i in range(10))
    query = "2024年分别；" + "；".join(texts)
    resolved = _resolve(query, _candidate(query, texts)).goal_resolutions
    assert len(resolved) == 10
    assert all(goal.time_scope.start.year == 2024 for goal in resolved)
    assert len({goal.candidate_id for goal in resolved}) == 10


def test_pending_projection_retains_shared_origin_per_goal() -> None:
    query = "2024年分别；分析东丽销售；分析其他公司销售"
    resolved = _resolve(query, _candidate(query, ("分析东丽销售", "分析其他公司销售")))
    states = _resolved_goal_states(
        resolved,
        {"g1": "goal-1", "g2": "goal-2"},
        {"g1": "requirement-1", "g2": "requirement-2"},
    )

    assert states[0].inherited_constraint_origins == states[1].inherited_constraint_origins
    assert states[0].inherited_constraint_origins == (
        f"shared:time:{resolved.candidate.shared_constraints[0].source_span.text_sha256}",
    )
    assert states[0].model_dump()["inherited_constraint_origins"] == (
        f"shared:time:{resolved.candidate.shared_constraints[0].source_span.text_sha256}",
    )
