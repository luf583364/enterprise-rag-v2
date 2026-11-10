"""Real knowledge adapters and five-layer Chat, with synthetic adjacent sources/models."""

from datetime import timedelta
import json
from types import SimpleNamespace

import pytest

from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.analysis.knowledge_semantic_analysis import (
    KnowledgeQuestionAnswerStrategy,
    KnowledgeSemanticEntailmentVerifier,
)
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.execution.plan_executor import PlanExecutor
from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.retrieval.errors import RetrievalOperationalError
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.schemas.chat import ChatRequest
from app.schemas.events import CitationsEvent, DoneEvent
from app.tests import test_multi_goal_route_entry_v1 as route_fixtures
from app.tests import test_multi_goal_runtime_handoff as runtime_fixtures
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_multi_goal_scope_issuance import _query_context
from app.tests.test_route_plan_cutover import (
    _FixedRoutePlanService,
    _ForbiddenTool,
    _answer_text,
    _collect,
    _enable_shared_context,
)


def _setup(
    tmp_path, monkeypatch, query, source_text, *, transient=False, persistent=False, adaptive=False
):
    import app.application.conversation.chat_service as chat

    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr(route_fixtures, "_GOAL_REGISTRY", registry)
    monkeypatch.setattr(runtime_fixtures, "_GOAL_REGISTRY", registry)
    document_registry = runtime_fixtures._registry_for_documents

    def knowledge_registry():
        original = document_registry()
        # This scenario grants KB reads, rather than the fixture's exact-document selections.
        return original.model_copy(
            update={
                "sources": [
                    source.model_copy(update={"document_ids": ()}) for source in original.sources
                ]
            }
        )

    monkeypatch.setattr(route_fixtures, "_registry_for_documents", knowledge_registry)
    monkeypatch.setattr(runtime_fixtures, "_registry_for_documents", knowledge_registry)

    def case():
        candidate, envelope, packet = _query_context(((query, "knowledge.question_answer"),))
        envelope = envelope.model_copy(
            update={
                "workspace_preference": "auto",
                "requested_resources": RequestedResources(selection_mode="auto"),
            }
        )
        return candidate, envelope, packet

    monkeypatch.setattr(route_fixtures, "_case", case)
    base_retrieval = runtime_fixtures._Retrieval

    class Retrieval(base_retrieval):
        attempts = 0

        def retrieve_raw(self, current_query, kb, **kwargs):
            assert current_query == query
            self.calls.append((kb, kwargs))
            ref = kwargs["snapshot_ref"]
            if kb == "kb-a":
                self.attempts += 1
                if persistent or transient and self.attempts == 1:
                    raise RetrievalOperationalError("RETRIEVAL_TIMEOUT")
            document = "doc-a" if kb == "kb-a" else "doc-b"
            lineage = KnowledgeBaseEvidenceLineageV1(
                source_kind="chunk",
                kb_id=kb,
                kb_release_id=ref.release_id,
                content_version_id=ref.content_version_id,
                document_index_version_id=ref.document_index_version_id,
                document_id=document,
                document_revision_id=f"revision-{document}",
                chunk_id=f"chunk-{document}",
                content_hash="a" * 64,
            )
            return SimpleNamespace(
                kb_id=kb,
                pack=EvidencePack(
                    query=current_query,
                    index_version=ref.document_index_version_id,
                    items=[
                        EvidenceItem(
                            text=source_text,
                            kb_id=kb,
                            file_id=document,
                            index_version=ref.document_index_version_id,
                            source_type="chunk",
                            knowledge_base_lineage=lineage,
                        )
                    ]
                    if kb == "kb-a"
                    else [],
                ),
            )

    monkeypatch.setattr(runtime_fixtures, "_Retrieval", Retrieval)
    handoff, _, retrieval, tool = runtime_fixtures._handoff_runtime(tmp_path)
    if adaptive:
        from app.application.execution.goal_knowledge_search_tool import GoalKnowledgeSearchTool

        tool = GoalKnowledgeSearchTool(
            tool._tool,
            snapshots=tool._snapshots,
            registry=tool._registry,
            clock=tool._clock,
            adaptive_recovery_enabled=True,
        )
    runtime = CurrentOrchestrationRuntime(
        PlanExecutor(
            (),
            goal_tools=(tool,),
            goal_execution_enabled=True,
            goal_feedback_enabled=True,
            goal_adaptive_recovery_enabled=adaptive,
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        clock=lambda: NOW + timedelta(seconds=1),
        goal_resolver=GoalExecutionResolver(
            RoutePlanValidator(registry), clock=lambda: NOW + timedelta(seconds=1)
        ),
        goal_validator=MultiGoalRoutePlanValidator(registry),
        knowledge_undated_content_v1=True,
    )
    _enable_shared_context(monkeypatch)
    settings = chat.get_settings()
    monkeypatch.setattr(
        chat,
        "get_settings",
        lambda: SimpleNamespace(
            flags=settings.flags.model_copy(update={"goal_execution_feedback_v1": True})
        ),
    )

    class FixtureDateTime(chat.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=4)

    monkeypatch.setattr(chat, "datetime", FixtureDateTime)
    return handoff, runtime, retrieval


class _Completion:
    provider_id = "test"
    provider_version = "synthetic-no-network"

    def __init__(self, text):
        self.text, self.operations = text, []

    def complete(self, request):
        self.operations.append(request.operation)
        payload = json.loads(request.prompt.rsplit("\n", 1)[-1])
        if request.operation == "knowledge_answer":
            return json.dumps(
                {
                    "answer_kind": "direct_answer",
                    "missing_conditions": [],
                    "claims": [
                        {
                            "text": self.text,
                            "evidence_ids": [payload["EVIDENCE"][0]["evidence_id"]],
                            "risk_level": "low",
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
                    for claim in payload["CLAIMS"]
                ]
            }
        )


def _chat(handoff, runtime, completion, **kwargs):
    return _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query),
        query_envelope=handoff.envelope,
        route_plan_service=_FixedRoutePlanService(
            RoutePlanningResult(
                status="planned", authorization_outcome="full", multi_goal_handoff=handoff
            )
        ),
        goal_orchestration_runtime=runtime,
        goal_evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        goal_knowledge_strategy=KnowledgeQuestionAnswerStrategy(completion),
        goal_knowledge_verifier=KnowledgeSemanticEntailmentVerifier(completion),
        goal_analysis_budget=AnalysisBudget(
            max_claims=8, max_comparison_cells=8, max_output_tokens=2048, max_duration_ms=10_000
        ),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        **kwargs,
    )


@pytest.mark.parametrize(
    "query,text",
    [
        ("介绍一下东华能源", "东华能源样本资料描述了清洁能源与新材料业务。"),
        ("介绍一下东华能源的碳纤维的优势", "样本资料列出的东华能源碳纤维优势为工艺稳定。"),
        ("介绍一下样本材料公司的产品优势", "样本材料公司资料列出的产品优势为工艺稳定。"),
    ],
)
@pytest.mark.parametrize("transient", [False, True])
def test_company_questions_use_one_knowledge_goal_and_verified_delivery(
    tmp_path,
    monkeypatch,
    query,
    text,
    transient,
):
    handoff, runtime, retrieval = _setup(tmp_path, monkeypatch, query, text, transient=transient)
    assert len(handoff.route.goals) == 1
    assert handoff.route.goals[0].goal_type == "knowledge.question_answer"
    assert not handoff.route.goals[0].depends_on_goal_ids
    completion = _Completion(text)
    events = _chat(handoff, runtime, completion)
    assert text in _answer_text(events)
    assert len([event for event in events if isinstance(event, DoneEvent)]) == 1
    assert any(event.items for event in events if isinstance(event, CitationsEvent))
    assert retrieval.attempts == (2 if transient else 1)
    assert completion.operations  # Recovery does not bypass Analysis/verification.
    assert not runtime._goal_replay


@pytest.mark.parametrize(
    ("has_process", "allow_partial"), [(False, True), (True, True), (False, False)]
)
def test_one_policy_goal_with_two_answer_requirements(
    tmp_path, monkeypatch, has_process, allow_partial
):
    import app.application.conversation.chat_service as chat

    query = "公司的年假有几天？具体怎么申请？"
    days = "合成制度规定每年可休8天。"
    process = "向值班组提交申请表。"
    source = days + (process if has_process else "")
    handoff, runtime, retrieval = _setup(tmp_path, monkeypatch, query, source)
    monkeypatch.setattr(_FixedRoutePlanService, "subject_clarification_enabled", True)
    settings = chat.get_settings()
    monkeypatch.setattr(
        chat,
        "get_settings",
        lambda: SimpleNamespace(
            flags=settings.flags.model_copy(update={"goal_analysis_quality_v1": True})
        ),
    )

    class PolicyCompletion(_Completion):
        def complete(self, request):
            if "ANSWER_COVERAGE" in request.prompt:
                payload = json.loads(request.prompt.rsplit("\n", 1)[-1])
                assert payload["USER_QUESTION"] == query
                return json.dumps(
                    {
                        "outcome": "complete" if has_process else "incomplete",
                        "claim_ids": [c["claim_id"] for c in payload["CLAIMS"]],
                    }
                )
            return super().complete(request)

    events = _chat(
        handoff, runtime, PolicyCompletion(source), goal_fact_partial_delivery_enabled=allow_partial
    )
    text = _answer_text(events)
    assert len(handoff.route.goals) == retrieval.attempts == 1
    assert (days in text) == (has_process or allow_partial)
    assert (process in text) == has_process
    assert ("部分回答" in text) == (not has_process and allow_partial)
    assert any(event.items for event in events if isinstance(event, CitationsEvent)) == (
        has_process or allow_partial
    )


def test_persistent_retrieval_failure_stops_before_answer_generation(tmp_path, monkeypatch):
    handoff, runtime, retrieval = _setup(
        tmp_path, monkeypatch, "介绍一下样本材料公司", "不能泄漏的合成检索正文", persistent=True
    )
    completion = _Completion("不能泄漏的合成检索正文")
    events = _chat(handoff, runtime, completion)
    assert "知识检索超时" in _answer_text(events)
    assert "不能泄漏" not in _answer_text(events)
    assert retrieval.attempts == 2
    assert completion.operations == []
    assert all(not event.items for event in events if isinstance(event, CitationsEvent))


@pytest.mark.anyio
@pytest.mark.parametrize("changed", ["authorization", "snapshot"])
async def test_recovery_revalidates_current_access_before_a_second_read(
    tmp_path,
    monkeypatch,
    changed,
):
    from app.application.execution.execution_control_context import ExecutionScopeViolation
    from app.domain.retrieval.snapshot_validation import SnapshotEvidenceMismatch

    handoff, runtime, retrieval = _setup(
        tmp_path, monkeypatch, "介绍一下样本材料公司", "合成资料", transient=True, adaptive=True
    )
    original = retrieval.revalidate_snapshot_access

    def current_access(**kwargs):
        if retrieval.attempts:
            if changed == "snapshot":
                raise SnapshotEvidenceMismatch()
            raise ExecutionScopeViolation("CURRENT_ACCESS_DENIED")
        return original(**kwargs)

    monkeypatch.setattr(retrieval, "revalidate_snapshot_access", current_access)
    with pytest.raises(ExecutionScopeViolation, match="GOAL_EXECUTION_PERMISSION_DENIED"):
        await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    assert retrieval.attempts == 1
