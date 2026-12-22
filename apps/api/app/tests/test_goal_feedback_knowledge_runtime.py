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
    tmp_path,
    monkeypatch,
    query,
    source_text,
    *,
    transient=False,
    persistent=False,
    adaptive=False,
    compact_candidates=None,
    workspace=None,
    full_text_enabled=False,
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
                "workspace_preference": workspace
                or ("knowledge" if compact_candidates is not None else "auto"),
                "requested_resources": RequestedResources(selection_mode="auto"),
                "delivery_preference": envelope.delivery_preference.model_copy(
                    update={"mode": "answer"}
                ),
            }
        )
        if compact_candidates is not None:
            envelope = envelope.model_copy(
                update={
                    "request_context": envelope.request_context.model_copy(
                        update={"received_at": NOW}
                    ),
                }
            )
        return candidate, envelope, packet

    monkeypatch.setattr(route_fixtures, "_case", case)
    if compact_candidates is not None:
        from app.domain.agent_run.understanding import SemanticUnderstanding
        from app.domain.context.rewriter import LlmSemanticUnderstander
        from app.tests.test_semantic_task_context import Generator

        def compact_runtime(*args, **kwargs):
            fixtures = route_fixtures._runtime(*args, **kwargs)
            routing = fixtures[0]
            routing._semantic_task_context_enabled = True
            routing._document_full_text_goal_enabled = full_text_enabled
            if full_text_enabled:
                routing._resource_authorization_runtime = SimpleNamespace(
                    decorate=lambda **values: SimpleNamespace(
                        grant=values["grant"].model_copy(
                            update={"knowledge_query_capability_granted": True},
                        )
                    ),
                )
            routing._understanding = SemanticUnderstanding(
                LlmSemanticUnderstander(Generator(compact_candidates), contract_version="v2"),
                contract_version="v2",
            )
            return fixtures

        monkeypatch.setattr(runtime_fixtures, "_runtime", compact_runtime)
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
                    if kb == "kb-a" and source_text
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
                        **(
                            {"checks": ["supported"] * len(claim["parts"])}
                            if "parts" in claim
                            else {}
                        ),
                        "relevance": "answers_question",
                        "evidence_ids": claim["evidence_ids"],
                    }
                    for claim in payload["CLAIMS"]
                ]
            }
        )


def _chat(
    handoff,
    runtime,
    completion,
    *,
    request=None,
    entry=_collect,
    subject_clarification=False,
    **kwargs,
):
    return entry(
        request or ChatRequest(message=handoff.envelope.query_input.raw_query),
        query_envelope=handoff.envelope,
        route_plan_service=_FixedRoutePlanService(
            RoutePlanningResult(
                status="planned", authorization_outcome="full", multi_goal_handoff=handoff
            )
        ),
        goal_orchestration_runtime=runtime,
        goal_evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        goal_knowledge_strategy=KnowledgeQuestionAnswerStrategy(
            completion, subject_clarification_v1=subject_clarification
        ),
        goal_knowledge_verifier=KnowledgeSemanticEntailmentVerifier(
            completion, subject_clarification_v1=subject_clarification
        ),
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
    ("query", "subject", "source"),
    [
        ("介绍一下东华能源", "东华能源", "东华能源的合成资料介绍了清洁能源业务。"),
        (
            "介绍一下东华能源的碳纤维产业",
            "东华能源",
            "合成资料记载，东华能源的碳纤维产业覆盖原丝制备与碳化工序。",
        ),
        (
            "从知识库资料介绍下青栖集团的新材料产业",
            "青栖集团",
            "青栖集团的合成资料将特种树脂列为新材料业务。",
        ),
        (
            "介绍一下公司的合同管理制度",
            "合同管理制度",
            "合成资料规定，公司的合同管理制度要求签署前完成法务审核。",
        ),
        (
            "青栖设备集团的储能业务有哪些特点？",
            "储能业务",
            "合成资料记载，青栖设备集团的储能业务采用模块化电池系统。",
        ),
        ("请简要介绍青栖设备集团。", "青栖设备集团", "青栖设备集团的合成资料记载了设备制造业务。"),
        ("介绍一下松丘设备集团", "松丘设备集团", ""),
    ],
)
def test_company_introduction_uses_verified_retrieval_when_model_requests_summary(
    tmp_path,
    monkeypatch,
    query,
    subject,
    source,
):
    from app.tests.test_semantic_task_context import proposal

    candidate = proposal(query, "knowledge.question_answer", output="summary")
    candidate["requirements"][0].update(
        document_answer_purpose="document_content",
        subjects=[
            {"subject_id": "company", "label": subject, "needs_identity_confirmation": False}
        ],
    )
    handoff, runtime, retrieval = _setup(
        tmp_path,
        monkeypatch,
        query,
        source,
        compact_candidates=[candidate],
        workspace="auto",
        full_text_enabled=True,
    )
    assert handoff.document_decision is None
    assert handoff.route.clarification is None
    (goal,) = handoff.route.goals
    assert goal.output_intent == "answer" and goal.standalone_query == query
    assert goal.subjects[0].display_label == subject
    runtime._business_date_reader = SimpleNamespace(active_date_for=lambda _: NOW.date())
    runtime._knowledge_content_topic_match_v1 = True
    completion = _Completion(source)
    events = _chat(handoff, runtime, completion)
    assert retrieval.attempts == 1
    if not source:
        assert "未检索到证据" in _answer_text(events)
        assert not completion.operations
        return
    assert source in _answer_text(events)
    assert any(
        item.file_id == "doc-a"
        for event in events
        if isinstance(event, CitationsEvent)
        for item in event.items
    )
    assert "knowledge_verify" in completion.operations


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


@pytest.mark.parametrize(
    ("source", "reason", "expected"),
    [
        (
            "甲版规定每班限额80吨。乙版同日对同一班次规定限额95吨。",
            "conflicting_evidence",
            "未解决的冲突",
        ),
        ("2023年每班限额为80吨。", "time_unverified", "不能证明所要求时间"),
        ("2026年试验方案仅计划改造计量装置，未载明限额。", "missing_fact", "资料不足"),
        ("", None, "未检索到证据"),
    ],
)
def test_knowledge_chat_distinguishes_missing_conflicting_and_stale_evidence(
    tmp_path,
    monkeypatch,
    source,
    reason,
    expected,
):
    handoff, runtime, _ = _setup(
        tmp_path, monkeypatch, "这些资料能确认每班限额是多少吨吗？", source
    )

    class InsufficientCompletion(_Completion):
        def complete(self, request):
            self.operations.append(request.operation)
            assert request.operation == "knowledge_answer"
            return json.dumps(
                {
                    "answer_kind": "insufficient",
                    "claims": [],
                    "missing_conditions": [],
                    "insufficient_reason": reason,
                }
            )

    completion = InsufficientCompletion("")
    events = _chat(handoff, runtime, completion)
    answer = _answer_text(events)
    assert expected in answer
    assert "80吨" not in answer and "95吨" not in answer
    assert completion.operations == (["knowledge_answer"] if source else [])
    assert all(not event.items for event in events if isinstance(event, CitationsEvent))
    assert sum(isinstance(event, DoneEvent) for event in events) == 1


@pytest.mark.parametrize("case", ["rate", "single", "paraphrase", "zero", "conflict"])
def test_recovered_knowledge_request_reaches_real_evidence_and_delivery(
    tmp_path, monkeypatch, case
):
    from datetime import date

    from app.tests.test_semantic_task_context import proposal

    cases = {
        "rate": ("北站灌装线一小时可以灌装多少瓶？", "北站灌装线的每小时灌装能力是64瓶。"),
        "single": (
            "青栖设备集团本部主线一天能装配多少台？",
            "青栖设备集团本部主线的日装配能力为72台。",
        ),
        "paraphrase": (
            "一天里青栖设备集团的主生产线可以组装多少件设备？",
            "青栖设备集团本部主线的日装配能力为72台。",
        ),
        "zero": (
            "松丘包装记录中，工位 QS-713 在 2026-11-08 的试验包装量是多少千克？",
            "记录日期：2026-11-08；工位编号：QS-713；试验包装量：0千克。",
        ),
        "conflict": (
            "青栖冷却站 2026年11月8日晚班实测出水温度是多少？",
            "青栖冷却站2026年11月8日晚班，同一工况的记录甲为17摄氏度，记录乙为19摄氏度。",
        ),
    }
    query, source = cases[case]
    test_clock = NOW.replace(month=11, day=10)
    monkeypatch.setitem(globals(), "NOW", test_clock)
    monkeypatch.setattr(route_fixtures, "NOW", test_clock)
    monkeypatch.setattr(runtime_fixtures, "NOW", test_clock)
    accepted = proposal(query, "knowledge.question_answer", output="answer")
    accepted["requirements"][0]["document_answer_purpose"] = "document_content"
    if case in {"rate", "paraphrase"}:
        duration = "一小时" if case == "rate" else "一天里"
        offset = query.index(duration)
        accepted["requirements"][0]["constraints"] = [
            {
                "kind": "time",
                "value_candidate": duration,
                "span": {"start": offset, "end": offset + len(duration)},
            },
        ]
        candidates = [accepted]
    elif case in {"single", "zero"}:
        candidates = [{**accepted, "confidence": 0.45}, accepted]
    else:
        candidates = [proposal(query, None, reason="CAPABILITY_NOT_AVAILABLE"), accepted]
    handoff, runtime, retrieval = _setup(
        tmp_path,
        monkeypatch,
        query,
        source,
        compact_candidates=candidates,
    )
    runtime._business_date_reader = SimpleNamespace(active_date_for=lambda _: date(2026, 11, 8))

    class Completion(_Completion):
        def complete(self, request):
            if request.operation == "knowledge_answer":
                payload = json.loads(request.prompt.rsplit("\n", 1)[-1])
                assert payload["USER_QUESTION"] == query
            if case == "conflict":
                self.operations.append(request.operation)
                assert request.operation == "knowledge_answer"
                return json.dumps(
                    {
                        "answer_kind": "insufficient",
                        "claims": [],
                        "missing_conditions": [],
                        "insufficient_reason": "conflicting_evidence",
                    }
                )
            return super().complete(request)

    completion = Completion(source)
    events = _chat(handoff, runtime, completion)
    assert retrieval.attempts == 1
    assert handoff.route.goals[0].standalone_query == query
    (local,) = handoff.resolved.goal_resolutions
    if case in {"rate", "single", "paraphrase"}:
        assert local.time_scope is None
    else:
        assert local.time_scope.start == local.time_scope.end == date(2026, 11, 8)
        assert any(ref.kind == "time" for ref in handoff.route.goals[0].constraint_refs)
    answer = _answer_text(events)
    citations = [
        item for event in events if isinstance(event, CitationsEvent) for item in event.items
    ]
    if case == "conflict":
        assert "未解决的冲突" in answer and "摄氏度" not in answer
        assert not citations
    else:
        assert source in answer and [item.file_id for item in citations] == ["doc-a"]
        assert "knowledge_verify" in completion.operations


@pytest.mark.anyio
@pytest.mark.parametrize("outcome", ["completed", "limited", "refused", "failed", "clarification"])
async def test_main_agent_delegates_knowledge_and_preserves_terminal_result(
    tmp_path, monkeypatch, outcome
):
    from fastapi.responses import StreamingResponse
    from app.application.conversation.chat_service import run_chat_stream
    from app.application.orchestration import bounded_agent_online as online
    from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
    from app.tests.test_bounded_chat_agent import Adapter, setup
    import app.application.conversation.chat_service as chat

    query = "样本冷却站的每班产量上限是多少？"
    source = "样本冷却站的每班产量上限为72吨。" if outcome in {"completed", "limited"} else ""
    handoff, runtime, retrieval = _setup(
        tmp_path, monkeypatch, query, source, persistent=outcome == "failed"
    )
    if outcome == "completed":
        runtime._business_date_reader = SimpleNamespace(active_date_for=lambda _: NOW.date())
    flags = chat.get_settings().flags.model_copy(update={"execution_progress_sse_v1": True})
    monkeypatch.setattr(chat, "get_settings", lambda: SimpleNamespace(flags=flags))
    completion = _Completion(source)
    request = ChatRequest(
        message=query,
        session_id=handoff.envelope.conversation_context.conversation_session_id,
        client_correlation_id="knowledge-local",
        expected_session_revision=0,
        execution_progress_version="execution-task-progress.v2",
    )
    store, run_id = setup(tmp_path, request)
    calls = []

    def legacy(request, **kwargs):
        calls.append(request.message)
        if outcome == "clarification":
            import time
            from app.domain.observability.sink import NullSink

            return chat._route_plan_terminal_events(
                request=request,
                request_id=handoff.envelope.request_context.request_id,
                started=time.monotonic(),
                disposition="clarify",
                message="请补充可核验的版本依据。",
                reason="ROUTE_PLAN_CLARIFY",
                sink=NullSink(),
                badcase_store=None,
                release_id=None,
                terminal_stage="routing",
                authorization_outcome="unavailable",
                workspace_trace_id=None,
            )
        return _chat(handoff, runtime, completion, request=request, entry=run_chat_stream, **kwargs)

    adapter = Adapter(
        [
            ("search_enterprise_knowledge", {"query": "检索不相干的名称"}),
            (None, {"content": "不可交付的主模型草稿"}),
        ]
    )
    agent = BoundedChatAgent(
        store=store,
        run_id=run_id,
        guard=lambda: [],
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda ref: None,
    )
    events = []

    async def wire():
        async for event in agent.stream(
            request,
            runtime=SimpleNamespace(resolve=lambda *args: adapter),
            sources=None,
            legacy=legacy,
            request_id_override=handoff.envelope.request_context.request_id,
        ):
            events.append(event)
            yield "data: " + event.model_dump_json() + "\n\n"

    async def invoke():
        return StreamingResponse(wire())

    service = SimpleNamespace(current_revision=lambda _: 0, fail_turn=lambda *a, **k: None)
    await online.execute(store, run_id, invoke, lambda: None, service, False)
    answer = _answer_text(events)
    expected = {
        "completed": source,
        "limited": source,
        "refused": "未检索到证据",
        "failed": "知识检索超时",
        "clarification": "请补充可核验的版本依据。",
    }[outcome]
    assert calls == [query]
    assert expected in answer and "不可交付的主模型草稿" not in answer
    assert any(event.items for event in events if isinstance(event, CitationsEvent)) == bool(source)
    assert retrieval.attempts == {"failed": 2, "clarification": 0}.get(outcome, 1)
    expected_status = "limited" if outcome == "clarification" else outcome
    assert [event.progress.status for event in events if event.type == "task_progress"][
        -1
    ] == expected_status
    assert sum(isinstance(event, DoneEvent) for event in events) == 1
    restored = type(store)(store.root).read(run_id)
    assert restored["execution_progress"]["status"] == expected_status
    assert (
        "".join(event["content"] for event in restored["events"] if event["type"] == "answer_delta")
        == answer
    )
    assert [event for event in restored["events"] if event["type"] == "citations"] == [
        event.model_dump(mode="json") for event in events if isinstance(event, CitationsEvent)
    ]
    assert (restored["error"] == "AGENT_DELIVERY_REFUSED") == (outcome == "refused")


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
