"""Full revisions execute under the current Grant instead of copying old proof."""

from datetime import timedelta
import asyncio
import json
from hashlib import sha256
from types import SimpleNamespace

import pytest

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.conversation.goal_continuation_service import (
    capture_completed_goals,
    goal_semantics_hash,
)
from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
from app.application.evidence.goal_revision_full_text_evidence import (
    build_goal_revision_full_text_evidence,
)
from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
from app.application.orchestration.orchestration_runtime import GoalExecutionOutcomeV1
from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.domain.agent_run.execution_result import DocumentExcerptsPayload
from app.domain.agent_run.goal_continuation import (
    CompletedGoalRecordV1,
    GoalContinuationCheckpointV1,
    GoalContinuationRefV1,
    GoalExecutionBatchV2,
    continuation_authority_hash,
    goal_requires_current_execution,
)
from app.domain.agent_run.goal_execution_plan import GoalNodeScopeBindingV1
from app.domain.agent_run.goal_execution_result import GoalToolResultV1
from app.domain.agent_run.knowledge_revision_full_text import KnowledgeRevisionTextChunkV1
from app.domain.knowledge_base.business_date_review import DocumentBusinessDateReviewV1
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_knowledge_revision_full_text import _case
from app.tests.test_route_plan_cutover import (
    _FixedRoutePlanService,
    _ForbiddenTool,
    _answer_text,
    _collect,
    _enable_shared_context,
)


def _checkpoint(context, result, *, payload=None):
    node_scope = context.scope_for(result.node_id)
    old_scope = GoalNodeScopeBindingV1.build(
        **node_scope.model_dump(exclude={"content_hash", "goal_grant"})
        | {
            "goal_grant": node_scope.goal_grant,
            "request_id": "previous-request",
            "parent_grant_hash": "a" * 64,
        }
    )
    old_result = GoalToolResultV1.build(
        **result.model_dump(exclude={"content_hash", "schema_version"})
        | {
            "request_id": "previous-request",
            "trace_id": "previous-request",
            "parent_grant_hash": "a" * 64,
            "node_scope_hash": old_scope.content_hash,
            "typed_payload": payload or result.typed_payload,
        }
    )
    return GoalContinuationCheckpointV1.build(
        checkpoint_id="checkpoint:legacy-fulltext",
        original_request_id="previous-request",
        route_plan_id=context.route.route_plan_id,
        actor_id=context.grant.actor_id,
        conversation_session_id="session-1",
        authority_hash=continuation_authority_hash(context.grant),
        records=(
            CompletedGoalRecordV1(
                scope=old_scope,
                result=old_result,
                goal_semantics_hash=goal_semantics_hash(context, result.goal_id),
            ),
        ),
        created_at=NOW + timedelta(seconds=2),
        expires_at=NOW + timedelta(minutes=1),
    )


def _sources(outcome_source):
    snapshots = AuthorizedKnowledgeBaseSnapshotService(
        outcome_source, clock=lambda: NOW + timedelta(seconds=3)
    )

    def reviewed(identity, _ref):
        return (
            DocumentBusinessDateReviewV1(
                document_id=identity.document_id,
                revision_id=identity.revision_id,
                content_hash=identity.content_hash,
                effective_date=NOW.date(),
                reviewed_by="reviewer:test",
                reviewed_at=NOW,
            ),
            "d" * 64,
        )

    return snapshots, SimpleNamespace(active_date_review_for_identity=reviewed)


@pytest.mark.anyio
async def test_old_fulltext_is_not_saved_or_restored_and_real_read_produces_new_receipt():
    handoff, runtime, blobs, source, _, _ = _case(b"current approved revision\n")
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    context = GoalToolExecutionContext(outcome.compilation, handoff.route, handoff.grant)
    result = outcome.batch.results[0]
    pending = SimpleNamespace(
        current_request_id=context.request_id,
        actor_id=context.grant.actor_id,
        route_plan_id=context.route.route_plan_id,
        original_request_id="previous-request",
        conversation_session_id="session-1",
        expires_at=NOW + timedelta(minutes=1),
    )
    assert goal_requires_current_execution("knowledge_document_full_text")
    assert goal_requires_current_execution("business_lookup")
    assert not goal_requires_current_execution("knowledge_search")
    assert (
        capture_completed_goals(
            context, outcome.batch, pending=pending, now=NOW + timedelta(seconds=2)
        )
        is None
    )
    old_text = "previous checkpoint text must never reach the answer"
    part = KnowledgeRevisionTextChunkV1(
        ordinal=1,
        char_start=0,
        char_end=len(old_text),
        text=old_text,
        text_hash=sha256(old_text.encode()).hexdigest(),
    )
    old_doc = type(result.typed_payload.documents[0]).model_validate(
        result.typed_payload.documents[0].model_dump()
        | {
            "chunks": (part,),
            "decoded_char_count": len(old_text),
            "decoded_text_hash": part.text_hash,
        }
    )
    old_payload = type(result.typed_payload)(documents=(old_doc,))
    checkpoint = _checkpoint(context, result, payload=old_payload)
    binding = await runtime._executor.published_goal_tools[0].bind_request(context, handoff)
    fresh = await runtime._executor.execute_goals(
        context,
        continuation=checkpoint,
        original_request_id="previous-request",
        conversation_session_id="session-1",
        current_source_versions=binding.source_versions,
        bound_tools=(binding.tool,),
    )
    assert fresh.schema_version == "goal-execution-batch.v1" and fresh.used_calls == 1
    assert blobs.calls == 2
    assert (
        "".join(part.text for part in fresh.results[0].typed_payload.documents[0].chunks)
        == "current approved revision\n"
    )
    receipt = binding.revision_receipt_for(fresh.results[0])
    assert receipt.result_hash == fresh.results[0].content_hash
    assert receipt.result_hash != checkpoint.records[0].result.content_hash
    current = GoalExecutionOutcomeV1(
        outcome.compilation,
        fresh,
        knowledge_scopes=binding.knowledge_scopes,
        revision_read_receipts=(receipt,),
    )
    snapshots, dates = _sources(source)
    evidence = build_goal_revision_full_text_evidence(
        handoff, current, snapshots, dates, NOW + timedelta(seconds=3)
    )
    assert evidence.entries[0].outcome == "ready" and old_text not in evidence.model_dump_json()
    assert (
        capture_completed_goals(
            context, fresh, pending=pending, previous=checkpoint, now=NOW + timedelta(seconds=2)
        )
        is None
    )
    # Even a syntactically valid rewritten old result cannot masquerade as a new read.
    copied = GoalToolResultV1.build(
        **fresh.results[0].model_dump(exclude={"content_hash", "schema_version"})
        | {"typed_payload": old_payload}
    )
    copied_batch = GoalExecutionBatchV2.build(
        **fresh.model_dump(exclude={"content_hash", "schema_version", "disposition"})
        | {
            "results": (copied,),
            "continuation_refs": (
                GoalContinuationRefV1(
                    checkpoint_id=checkpoint.checkpoint_id,
                    checkpoint_hash=checkpoint.content_hash,
                    goal_id=copied.goal_id,
                    original_request_id="previous-request",
                    original_result_hash=checkpoint.records[0].result.content_hash,
                    original_grant_hash=checkpoint.records[0].result.parent_grant_hash,
                    current_result_hash=copied.content_hash,
                    outcome="reused",
                ),
            ),
        }
    )
    with pytest.raises(ValueError, match="GOAL_FULLTEXT_ORIGINAL_READ_PROOF_UNAVAILABLE"):
        build_goal_revision_full_text_evidence(
            handoff,
            GoalExecutionOutcomeV1(
                outcome.compilation,
                copied_batch,
                knowledge_scopes=binding.knowledge_scopes,
                revision_read_receipts=(receipt,),
            ),
            snapshots,
            dates,
            NOW + timedelta(seconds=3),
        )


@pytest.mark.anyio
async def test_legacy_catalog_is_not_seeded_and_current_manifest_is_read_again(monkeypatch):
    handoff, runtime, blobs, _, _, access = _case(
        b"unprovable PDF bytes",
        name="policy.pdf",
        media_type="application/pdf",
        include_answer_goal=True,
        other_output_intent="document_catalog",
    )
    original = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    context = GoalToolExecutionContext(original.compilation, handoff.route, handoff.grant)
    catalog_result = next(
        result for result in original.batch.results if result.tool_name == "knowledge_catalog"
    )
    checkpoint = _checkpoint(context, catalog_result)
    assert goal_requires_current_execution("knowledge_catalog")
    pending = SimpleNamespace(
        current_request_id=context.request_id,
        actor_id=context.grant.actor_id,
        route_plan_id=context.route.route_plan_id,
        original_request_id="previous-request",
        conversation_session_id="session-1",
        expires_at=NOW + timedelta(minutes=1),
    )
    assert (
        capture_completed_goals(
            context, original.batch, pending=pending, now=NOW + timedelta(seconds=2)
        )
        is None
    )
    bindings = [
        await tool.bind_request(context, handoff) for tool in runtime._executor.published_goal_tools
    ]
    catalog = next(binding for binding in bindings if binding.tool.tool_name == "knowledge_catalog")
    captures = []
    original_capture = catalog.tool._snapshots.capture

    def capture_manifest(**kwargs):
        captures.append(kwargs)
        return original_capture(**kwargs)

    monkeypatch.setattr(catalog.tool._snapshots, "capture", capture_manifest)
    fresh = await runtime._executor.execute_goals(
        context,
        continuation=checkpoint,
        original_request_id="previous-request",
        conversation_session_id="session-1",
        current_source_versions={
            goal: refs for binding in bindings for goal, refs in binding.source_versions.items()
        },
        bound_tools=tuple(binding.tool for binding in bindings),
    )
    assert fresh.schema_version == "goal-execution-batch.v1" and fresh.used_calls == 2
    current = next(result for result in fresh.results if result.tool_name == "knowledge_catalog")
    assert (
        current.status == "ok" and current.content_hash != checkpoint.records[0].result.content_hash
    )
    assert current.request_id == handoff.grant.request_id
    assert current.typed_payload.snapshot_hash == catalog.knowledge_scopes[0].snapshot.snapshot_hash
    assert captures and all(call["grant"] == handoff.grant for call in captures)
    assert blobs.calls == 0 and access.calls == []
    assert (
        capture_completed_goals(
            context, fresh, pending=pending, previous=checkpoint, now=NOW + timedelta(seconds=2)
        )
        is None
    )


async def _mixed_case():
    handoff, runtime, blobs, source, _, access = _case(include_answer_goal=True)
    compilation = runtime._goal_compiler.compile(
        route=handoff.route,
        grant=handoff.grant,
        envelope=handoff.envelope,
        packet=handoff.packet,
        resolved=handoff.resolved,
        goal_ids=handoff.goal_ids,
        document_decision=handoff.document_decision,
        max_calls=2,
        max_elapsed_ms=20_000,
    )
    context = GoalToolExecutionContext(compilation, handoff.route, handoff.grant)
    bindings = [
        await tool.bind_request(context, handoff) for tool in runtime._executor.published_goal_tools
    ]
    versions = {
        goal: refs for binding in bindings for goal, refs in binding.source_versions.items()
    }
    scope = next(
        scope for scope in compilation.node_scopes if scope.capability_id == "knowledge_search"
    )
    seed = GoalToolResultV1.build(
        node_id=scope.node_id,
        goal_id=scope.goal_id,
        requirement_id=scope.requirement_id,
        request_id=scope.request_id,
        trace_id=handoff.grant.trace_id,
        actor_id=scope.actor_id,
        release_id=scope.release_id,
        parent_grant_hash=scope.parent_grant_hash,
        node_scope_hash=scope.content_hash,
        capability_id=scope.capability_id,
        tool_name="knowledge_search",
        status="ok",
        typed_payload=DocumentExcerptsPayload(excerpts=()),
        source_versions={"kb:kb-a": "old-release"},
        started_at=NOW,
        completed_at=NOW,
        duration_ms=0,
    )
    checkpoint = _checkpoint(context, seed)
    return (
        handoff,
        runtime,
        blobs,
        source,
        access,
        compilation,
        context,
        bindings,
        versions,
        checkpoint,
    )


async def _execute_mixed(case):
    handoff, runtime, _, _, _, compilation, context, bindings, versions, checkpoint = case
    batch = await runtime._executor.execute_goals(
        context,
        continuation=checkpoint,
        original_request_id="previous-request",
        conversation_session_id="session-1",
        current_source_versions=versions,
        bound_tools=tuple(binding.tool for binding in bindings),
    )
    full = next(binding for binding in bindings if binding.revision_receipt_for is not None)
    return GoalExecutionOutcomeV1(
        compilation,
        batch,
        knowledge_scopes=tuple(scope for binding in bindings for scope in binding.knowledge_scopes),
        revision_read_receipts=(full.revision_receipt_for(batch.results[0]),),
    )


@pytest.mark.anyio
async def test_new_fulltext_in_v2_mixed_batch_reaches_original_view_with_terminal_old_goal():
    case = await _mixed_case()
    handoff, _, blobs, source, access, compilation, *_ = case
    outcome = await _execute_mixed(case)
    batch = outcome.batch
    assert type(batch) is GoalExecutionBatchV2 and batch.used_calls == 1
    assert batch.continuation_refs[0].outcome == "unavailable"
    assert batch.results[1].status == "failed" and blobs.calls == 1 and access.calls == []
    snapshots, dates = _sources(source)
    evidence = build_goal_revision_full_text_evidence(
        handoff, outcome, snapshots, dates, NOW + timedelta(seconds=3)
    )
    assert evidence.eligible_goal_ids == (handoff.route.goals[0].goal_id,)
    view = EvidenceAssembler.build_goal_document_evidence_view_v4(
        handoff.route,
        compilation,
        batch,
        handoff.grant,
        evidence,
        built_at=NOW + timedelta(seconds=4),
        scopes=outcome.knowledge_scopes,
    )
    status = build_goal_evidence_status_batch(
        handoff.route,
        compilation,
        batch,
        handoff.grant,
        assessed_at=NOW + timedelta(seconds=4),
        view=view,
        scopes=outcome.knowledge_scopes,
    )
    assert [entry.outcome for entry in status.entries] == ["ready", "failed"]
    assert view.chunk_view is None and {item.goal_id for item in view.items} == {
        handoff.route.goals[0].goal_id
    }


def test_fresh_v2_fulltext_runs_executor_during_formal_chat_and_delivers_only_current_source(
    monkeypatch,
):
    import app.application.conversation.chat_service as chat_service
    from app.application.analysis.knowledge_semantic_analysis import (
        KnowledgeQuestionAnswerStrategy,
        KnowledgeSemanticEntailmentVerifier,
    )
    from app.domain.agent_run.analysis import AnalysisBudget
    from app.domain.evidence.normalizers import default_normalizer_registry
    from app.schemas.chat import ChatRequest
    from app.schemas.events import CitationsEvent, DoneEvent, RouteEvent

    _enable_shared_context(monkeypatch)
    case = asyncio.run(_mixed_case())
    handoff, _, blobs, source, access, *_ = case
    snapshots, dates = _sources(source)

    class FixtureDateTime(chat_service.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=4)

    monkeypatch.setattr(chat_service, "datetime", FixtureDateTime)

    class Runtime:
        calls = 0
        last_outcome = None

        async def execute_goal_handoff(self, current, **kwargs):
            assert current == handoff
            assert blobs.calls == 0
            self.calls += 1
            self.last_outcome = await _execute_mixed(case)
            return self.last_outcome

        def release(self, request_id):
            assert request_id == handoff.grant.request_id

    class RouteService(_FixedRoutePlanService):
        terminated = []

        def terminate_multi_goal_handoff(self, value):
            self.terminated.append(value)

    class Completion:
        provider_id = "test"
        provider_version = "no-network"

        def complete(self, request):
            packet = json.loads(request.prompt.rsplit("\n", 1)[-1])
            if request.operation == "knowledge_answer":
                return json.dumps(
                    {
                        "answer_kind": "direct_answer",
                        "missing_conditions": [],
                        "claims": [
                            {
                                "text": "complete source",
                                "evidence_ids": [packet["EVIDENCE"][0]["evidence_id"]],
                                "risk_level": "high",
                            }
                        ],
                    }
                )
            return json.dumps(
                {
                    "decisions": [
                        {
                            "claim_id": claim["claim_id"],
                            "outcome": "supported",
                            "relevance": "answers_question",
                            "evidence_ids": claim["evidence_ids"],
                        }
                        for claim in packet["CLAIMS"]
                    ]
                }
            )

    runtime = Runtime()
    routing = RouteService(
        RoutePlanningResult(
            status="planned", authorization_outcome="full", multi_goal_handoff=handoff
        )
    )
    completion = Completion()
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query, kb_id="kb-a"),
        query_envelope=handoff.envelope,
        route_plan_service=routing,
        goal_orchestration_runtime=runtime,
        goal_document_full_text_enabled=True,
        goal_revision_date_reader=dates,
        goal_catalog_snapshot_service=snapshots,
        goal_evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        goal_knowledge_strategy=KnowledgeQuestionAnswerStrategy(completion),
        goal_knowledge_verifier=KnowledgeSemanticEntailmentVerifier(completion),
        goal_analysis_budget=AnalysisBudget(
            max_claims=4, max_comparison_cells=1, max_output_tokens=1024, max_duration_ms=5000
        ),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    assert runtime.calls == 1 and type(runtime.last_outcome.batch) is GoalExecutionBatchV2
    assert runtime.last_outcome.revision_read_receipts and blobs.calls == 1 and access.calls == []
    assert isinstance(events[-1], DoneEvent) and routing.terminated == []
    route = next(event for event in events if isinstance(event, RouteEvent))
    assert route.reason == "multi_goal_delivery_v1" and "complete source" in _answer_text(events)
    citations = [event for event in events if isinstance(event, CitationsEvent)]
    assert len(citations) == 1 and len(citations[0].items) == 1
    assert citations[0].items[0].file_id == "doc-a"


def test_fulltext_format_failure_keeps_real_catalog_success_in_formal_chat(monkeypatch):
    import app.application.conversation.chat_service as chat_service
    from app.domain.evidence.normalizers import default_normalizer_registry
    from app.schemas.chat import ChatRequest
    from app.schemas.events import CitationsEvent, DoneEvent, RouteEvent

    _enable_shared_context(monkeypatch)
    handoff, runtime, blobs, source, _, access = _case(
        b"unprovable PDF bytes",
        name="policy.pdf",
        media_type="application/pdf",
        include_answer_goal=True,
        other_output_intent="document_catalog",
    )
    snapshots, dates = _sources(source)

    class FixtureDateTime(chat_service.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=4)

    monkeypatch.setattr(chat_service, "datetime", FixtureDateTime)

    class RouteService(_FixedRoutePlanService):
        terminated = []

        def terminate_multi_goal_handoff(self, value):
            self.terminated.append(value)

    routing = RouteService(
        RoutePlanningResult(
            status="planned", authorization_outcome="full", multi_goal_handoff=handoff
        )
    )
    catalog = runtime._executor._goal_tools["knowledge_catalog"]
    captured = []
    original_execute = runtime.execute_goal_handoff

    async def capture_execution(*args, **kwargs):
        outcome = await original_execute(*args, **kwargs)
        captured.append(outcome)
        return outcome

    monkeypatch.setattr(runtime, "execute_goal_handoff", capture_execution)
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query, kb_id="kb-a"),
        query_envelope=handoff.envelope,
        route_plan_service=routing,
        goal_orchestration_runtime=runtime,
        goal_document_full_text_enabled=True,
        goal_revision_date_reader=dates,
        goal_catalog_snapshot_service=snapshots,
        goal_document_catalog_enabled=True,
        goal_catalog_topic_reader=catalog._topic_review_reader,
        goal_evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    assert isinstance(events[-1], DoneEvent) and routing.terminated == []
    assert blobs.calls == 0 and access.calls == []
    assert len(captured) == 1
    cached = captured[0]
    assert cached.batch.used_calls == 2 and [result.status for result in cached.batch.results] == [
        "failed",
        "ok",
    ]
    assert (
        cached.batch.results[0].error_code == "KNOWLEDGE_FULLTEXT_PARSER_COMPLETENESS_UNAVAILABLE"
    )
    assert cached.revision_read_receipts == ()
    route = next(event for event in events if isinstance(event, RouteEvent))
    assert route.reason == "multi_goal_delivery_v1"
    assert "policy.pdf" in _answer_text(events) and "unprovable PDF bytes" not in _answer_text(
        events
    )
    assert all(not event.items for event in events if isinstance(event, CitationsEvent))
