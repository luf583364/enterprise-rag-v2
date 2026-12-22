"""Original-plan selections reach the existing governed Analysis and Delivery."""

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from pydantic import TypeAdapter

from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.delivery.goal_delivery_projection import render_goal_delivery_text
from app.application.orchestration.goal_selection_delivery import finish_selected_knowledge
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_verification import SemanticVerificationDecisionV1
from app.domain.agent_run.goal_selection import GoalSelectionRequestV1, SelectionCoverageContextV1
from app.domain.agent_run.goal_selection_analysis import (
    GoalAnalysisRequestV6,
    GoalDeliveryProjectionV4,
)
from app.domain.evidence.goal_selection_coverage import require_selection_coverage
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.hashing import canonical_sha256
from app.application.analysis.knowledge_semantic_analysis import KnowledgeQuestionAnswerStrategy
from app.tests import test_multi_goal_route_entry_v1 as route_fixture
from app.tests import test_multi_goal_runtime_handoff as runtime_fixture
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV1


@pytest.fixture
def anyio_backend():
    return "asyncio"


def prepared_case(tmp_path, monkeypatch, *, mixed=True, original=None):
    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            *(
                (GoalDefinition(goal_type="business.descriptive_analysis", domain="business"),)
                if mixed
                else ()
            ),
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr(route_fixture, "_GOAL_REGISTRY", registry)
    monkeypatch.setattr(runtime_fixture, "_GOAL_REGISTRY", registry)
    with monkeypatch.context() as local:
        if original is not None:
            prepare = runtime_fixture._runtime

            def with_original(*args, **kwargs):
                parts = list(prepare(*args, **kwargs))
                from hashlib import sha256

                envelope, packet = parts[4:6]
                parts[4] = envelope.model_copy(
                    update={
                        "query_input": envelope.query_input.model_copy(
                            update={"raw_query": original}
                        )
                    }
                )
                parts[5] = packet.model_copy(
                    update={
                        "envelope": packet.envelope.model_copy(update={"raw_query": original}),
                        "effective_query": original,
                        "query_plan": packet.query_plan.model_copy(
                            update={"raw_query": original, "effective_query": original}
                        ),
                    }
                )
                boundary = original.rfind("总结《产品手册.pdf》")
                if boundary <= 0:
                    boundary = len(original) // 2
                for goal, (start, end) in zip(
                    parts[2].response["goal_candidates"],
                    ((0, boundary), (boundary, len(original))),
                    strict=True,
                ):
                    goal["requirement_span"] = {
                        "start": start,
                        "end": end,
                        "text_sha256": sha256(original[start:end].encode("utf-8")).hexdigest(),
                    }
                return tuple(parts)

            local.setattr(runtime_fixture, "_runtime", with_original)
        handoff, runtime, retrieval, _ = runtime_fixture._handoff_runtime(
            tmp_path, summary_first=mixed
        )
    runtime._goal_selection_enabled = True
    runtime._executor._goal_selection_enabled = True
    runtime._business_date_reader = SimpleNamespace(active_date_for=lambda _: NOW.date())
    compilation = runtime.compile_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    return handoff, runtime, retrieval, compilation


async def selected_case(tmp_path, monkeypatch, *, mixed=True):
    handoff, runtime, retrieval, compilation = prepared_case(tmp_path, monkeypatch, mixed=mixed)
    selected_goal = handoff.route.goals[-1]
    selection = GoalSelectionRequestV1.build(
        route=handoff.route,
        grant=handoff.grant,
        compilation=compilation,
        selected_goal_ids=(selected_goal.goal_id,),
    )
    before = canonical_sha256(
        TypeAdapter(MultiGoalRouteHandoffV1).dump_python(handoff, mode="json")
    )
    outcome = await runtime.execute_goal_handoff(
        handoff, max_calls=2, max_elapsed_ms=20_000, selection=selection
    )
    assert (
        canonical_sha256(TypeAdapter(MultiGoalRouteHandoffV1).dump_python(handoff, mode="json"))
        == before
    )
    assert outcome.compilation == compilation
    assert [result.goal_id for result in outcome.batch.results] == [selected_goal.goal_id]
    assert len(retrieval.calls) == 1
    assert outcome.admission_context is not None, [
        (result.status, result.capability_id, result.error_code) for result in outcome.batch.results
    ]
    assert all(
        scope.node_scope.goal_id == selected_goal.goal_id for scope in outcome.knowledge_scopes
    )
    return handoff, runtime, outcome, selected_goal


def finish(handoff, outcome, *, check_active=None, candidate_text=None):
    class Completion:
        provider_id = "synthetic"
        provider_version = "no-network"

        def complete(self, request):
            payload = json.loads(request.prompt.rsplit("\n", 1)[-1])
            assert all(
                item["goal_id"] == outcome.selection_context.selected_goal_ids[0]
                for item in payload["EVIDENCE"]
                if "goal_id" in item
            )
            evidence = payload["EVIDENCE"][0]
            return json.dumps(
                {
                    "answer_kind": "direct_answer",
                    "missing_conditions": [],
                    "claims": [
                        {
                            "text": candidate_text or evidence["text"],
                            "evidence_ids": [evidence["evidence_id"]],
                            "risk_level": "high",
                        }
                    ],
                }
            )

    class Verifier:
        def verify_goal_many(self, candidates, request, requirement_id, *, budget, timeout_ms):
            assert request.route_plan == handoff.route
            assert {entry.goal.goal_id for entry in request.entries} == set(
                outcome.selection_context.selected_goal_ids
            )
            return tuple(
                SemanticVerificationDecisionV1(
                    outcome="supported",
                    evidence_ids=candidate.evidence_ids,
                    reason_code="KNOWLEDGE_SEMANTIC_SUPPORTED",
                    verifier_id="synthetic",
                    verifier_version="v1",
                )
                for candidate in candidates.claims
            )

    return finish_selected_knowledge(
        handoff,
        outcome,
        assembler=EvidenceAssembler(default_normalizer_registry()),
        strategy=KnowledgeQuestionAnswerStrategy(Completion()),
        verifier=Verifier(),
        budget=AnalysisBudget(
            max_claims=4, max_comparison_cells=2, max_output_tokens=1024, max_duration_ms=5000
        ),
        clock=lambda: NOW + timedelta(seconds=5),
        check_active=check_active,
    )


@pytest.mark.anyio
@pytest.mark.parametrize("mixed", [False, True])
async def test_original_requirement_subset_is_verified_without_deferred_failure(
    tmp_path, monkeypatch, mixed
):
    handoff, _, outcome, goal = await selected_case(tmp_path, monkeypatch, mixed=mixed)
    result = finish(handoff, outcome)
    assert result.projection is not None
    assert result.status.outcome == "ready"
    assert [
        (entry.ordinal, entry.goal_id, entry.requirement_id) for entry in result.status.entries
    ] == [(goal.ordinal, goal.goal_id, goal.requirement_id)]
    assert result.analysis_request.route_plan == handoff.route
    assert result.analysis_request.route_hash == canonical_sha256(handoff.route)
    assert result.analysis_request.selection_context == outcome.selection_context
    assert result.analysis.outcome == "verified"
    assert result.projection.outcome == "ready"  # Selected task only, not whole request completion.
    assert len(result.analysis.entries) == len(result.projection.entries) == 1
    assert result.analysis.entries[0].ordinal == goal.ordinal == 2
    assert result.projection.citation_catalog == tuple(
        item.citation for item in result.analysis_request.evidence_view.items
    )
    assert result.analysis.entries[0].verified_claims[0].text in render_goal_delivery_text(
        result.projection
    )
    assert handoff.route.goals[0].goal_id in outcome.selection.deferred_goal_ids
    assert handoff.route.goals[0].goal_id not in {
        entry.goal_id for entry in result.analysis.entries
    }
    assert (
        GoalAnalysisRequestV6.model_validate_json(result.analysis_request.model_dump_json())
        == result.analysis_request
    )
    assert (
        GoalDeliveryProjectionV4.model_validate_json(result.projection.model_dump_json())
        == result.projection
    )


@pytest.mark.anyio
@pytest.mark.parametrize("changed", ["route", "grant", "requirement", "compilation", "batch"])
async def test_selection_coverage_rejects_foreign_or_changed_parent(tmp_path, monkeypatch, changed):
    handoff, _, outcome, goal = await selected_case(tmp_path, monkeypatch)
    context = outcome.selection_context
    if changed == "requirement":
        reference = context.requirement_refs[0].model_copy(
            update={"requirement_id": "foreign-requirement"}
        )
        values = {
            name: getattr(context, name)
            for name in type(context).model_fields
            if name not in {"content_hash", "requirement_refs"}
        }
        raw = SelectionCoverageContextV1.model_construct(**values, requirement_refs=(reference,))
        context = SelectionCoverageContextV1(
            **values,
            requirement_refs=(reference,),
            content_hash=canonical_sha256(raw.model_dump(mode="json")),
        )
    else:
        field = {
            "route": "parent_route_ref",
            "grant": "parent_grant_ref",
            "compilation": "parent_compilation_ref",
            "batch": "selection_ref",
        }[changed]
        ref = getattr(context, field).model_copy(update={"artifact_hash": "f" * 64})
        values = {
            name: getattr(context, name)
            for name in type(context).model_fields
            if name != "content_hash"
        }
        values[field] = ref
        context = SelectionCoverageContextV1(
            **values,
            content_hash=canonical_sha256(
                SelectionCoverageContextV1.model_construct(**values).model_dump(mode="json")
            ),
        )
    with pytest.raises(ValueError, match="GOAL_SELECTION_COVERAGE_"):
        require_selection_coverage(
            handoff.route,
            handoff.grant,
            context,
            compilation=outcome.compilation,
            batch=outcome.batch,
            assessed_at=NOW + timedelta(seconds=5),
        )


@pytest.mark.anyio
async def test_selected_analysis_cancellation_stops_before_generation(tmp_path, monkeypatch):
    handoff, _, outcome, _ = await selected_case(tmp_path, monkeypatch)

    def cancel():
        raise RuntimeError("AGENT_CANCELLED")

    with pytest.raises(RuntimeError, match="AGENT_CANCELLED"):
        finish(handoff, outcome, check_active=cancel)


@pytest.mark.anyio
async def test_independent_selections_share_original_analysis_budget_slices(tmp_path, monkeypatch):
    handoff, runtime, retrieval, compilation = prepared_case(tmp_path, monkeypatch, mixed=False)
    allocations = []
    for goal in handoff.route.goals:
        selection = GoalSelectionRequestV1.build(
            route=handoff.route,
            grant=handoff.grant,
            compilation=compilation,
            selected_goal_ids=(goal.goal_id,),
        )
        outcome = await runtime.execute_goal_handoff(
            handoff, max_calls=2, max_elapsed_ms=20_000, selection=selection
        )
        delivered = finish(handoff, outcome)
        assert delivered.analysis.outcome == "verified"
        assert delivered.analysis.entries[0].goal_id == goal.goal_id
        allocations.append(delivered.analysis.entries[0].allocated_budget)
    assert len(retrieval.calls) == 2
    for field, ceiling in (
        ("max_claims", 4),
        ("max_comparison_cells", 2),
        ("max_output_tokens", 1024),
        ("max_duration_ms", 5000),
    ):
        assert sum(getattr(allocation, field) for allocation in allocations) <= ceiling
        assert all(getattr(allocation, field) == ceiling // 2 for allocation in allocations)
