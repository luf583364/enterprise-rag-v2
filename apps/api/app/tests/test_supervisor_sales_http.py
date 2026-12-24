"""In-process sales delivery with synthetic identity, model replies and LF rows."""

from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
import json
from types import SimpleNamespace

import pytest

from app.api import bounded_agent as ba
from app.api import chat, chat_model_runtime
from app.application.execution.governed_analytics_tool_v2 import GovernedAnalyticsToolV2
from app.application.orchestration import bounded_agent_online as online
from app.application.orchestration import bounded_chat_agent as bca
from app.application.orchestration.governed_analytics_chat_primary import (
    request_catalog_for_execution_input,
)
from app.application.query_routing.route_clarification_service import RouteClarificationService
from app.core.config import FeatureFlags, Settings
from app.core.flags import require_flag
from app.infrastructure.persistence.sqlite_pending_route_store import SqlitePendingRouteStore
from app.tests import test_chat_network_runtime as net
from app.tests.test_bounded_chat_agent import Adapter
from app.tests.test_chat_network_runtime import chat_harness, configured, harness, routed
from app.tests.test_multi_goal_route_plan_v6 import (
    GoalDescriptiveAnalyticsTool,
    SqliteGoalContinuationStore,
    _Secrets,
    proposal,
    provider,
    runtime,
)
from app.tests.test_multi_goal_runtime_handoff import (
    CurrentOrchestrationRuntime,
    GoalExecutionResolver,
    MultiGoalRoutePlanValidator,
    PlanExecutor,
)
from app.tests.test_supervisor_http_sse_bridge import _events

# The base network fixture stubs this boundary. Restore the production pipeline.
RUN_CHAT_STREAM = chat.run_chat_stream


@pytest.fixture
def sales_http(chat_harness, provider, tmp_path, monkeypatch, request):
    # Use the published synthetic network policy and a real per-test SQLite session store.
    h = chat_harness
    mp = monkeypatch
    app = h.client.app
    c = h.container
    app.include_router(ba.router)
    h.settings.office_artifact_root = tmp_path / "office"
    app.dependency_overrides[require_flag("bounded_chat_agent_v1")] = lambda: None
    mp.setattr(chat, "run_chat_stream", RUN_CHAT_STREAM)
    from app.tests.test_bounded_supervisor_config import ENABLED_PROFILE

    flags = FeatureFlags(
        _env_file=None,
        **ENABLED_PROFILE,
        bounded_supervisor_v1=True,
        sales_logistics_analytics_v1=True,
        execution_progress_sse_v1=True,
        delivery_view_model_v1=True,
        delivery_view_sse_v1=hasattr(request, "param"),
    )
    assert not flags.multi_goal_order_lookup_v1 and not flags.lf_order_shipment_detail_v1
    mp.setattr(Settings, "flags", property(lambda _: flags))
    h.actor = h.current = replace(
        h.actor,
        capability_keys=frozenset({"network.external_model.use", "business.analytics.execute"}),
    )
    ids = SimpleNamespace(
        store=SimpleNamespace(get_session=lambda x: h.auth if x == h.auth.session_id else None),
        authorization=SimpleNamespace(resolve=lambda _: h.actor),
    )
    for mod in (ba, chat):
        mp.setattr(mod, "get_identity_service", lambda *_: ids)
    for mod in (ba, bca):
        mp.setattr(mod, "get_settings", lambda: h.settings)
    mp.setattr(ba, "get_container", lambda: c)
    # Synthetic identity, rule decisions, model proposal and rows feed the real
    # router, executor, evidence, analysis, delivery, run journal and session history.
    q = "2024年2月销售额"
    task = proposal(q, "business.descriptive_analysis", output="summary")
    svc, model, *_ = runtime(q, tasks=[task])
    gr = svc._goal_routing
    from app.application.access.resource_authorization_runtime_service import (
        ResourceAuthorizationRuntimeService,
    )

    gr._resource_authorization_runtime = ResourceAuthorizationRuntimeService(mode="legacy")
    gr._analysis_clarification_enabled = True
    gr._understanding._understander._analysis_clarification_enabled = True
    gr._compact_date_range_enabled = True

    order_rows = getattr(request, "param", None)
    h.metric_checks = []

    def check_metric(envelope, metrics):
        assert envelope.actor_context.actor_id == h.actor.actor_id
        assert envelope.actor_context.authorization_revision == h.actor.authorization_revision
        h.metric_checks.append(metrics)
        allowed = {("sales_amount_total",)}
        if order_rows is not None:
            allowed.update({("sales_order_count",), ("sales_order_count", "sales_amount_total")})
        if metrics not in allowed or not h.actor.has_capability("business.analytics.execute"):
            raise PermissionError("synthetic scope denied")

    gr.attach_data_query_rule_guard(
        check_metric, enable_single_lf_projection=True, goal_analytics_available=True
    )

    def now():
        return datetime.now(UTC)

    gr._clock = svc._clock = now
    svc._clarification = RouteClarificationService(
        SqlitePendingRouteStore(h.sessions, original_context_secrets=_Secrets())
    )
    svc._multi_goal_execution_enabled = True
    svc._goal_continuation_references = SqliteGoalContinuationStore(
        h.sessions, _Secrets(), enabled=True
    )
    c.route_plan_service = svc
    from app.application.knowledge_base.knowledge_scope_registry_provider import (
        StaticScopeRegistryProvider,
    )
    from app.domain.query_routing.scope_registry_provider import source_binding_version

    c.scope_registry_provider = StaticScopeRegistryProvider(gr._agent_registry)
    h.runtime = h.runtime.model_copy(
        update={"source_binding_version": source_binding_version(gr._agent_registry)}
    )
    c.release_id = h.runtime.release_id
    calls = []

    def fetch(compiled, *, cancellation_token):
        calls.append((compiled.query_id, compiled.params))
        if compiled.query_id == "sales_order_count_by_month" and order_rows is not None:
            return order_rows
        return [
            (start[:7], Decimal(n))
            for start, n in [("2024-01-12", 887), ("2024-02-29", 413), ("2024-03-01", 955)]
            if compiled.params[0] <= start < compiled.params[1]
        ]

    tool = GovernedAnalyticsToolV2(
        request_catalog_factory=request_catalog_for_execution_input,
        executor=SimpleNamespace(execute=fetch),
        runtime_closure_provider=provider,
        clock=now,
    )
    adapter = GoalDescriptiveAnalyticsTool(
        tool, closure_provider=provider, query_access_guard=check_metric, clock=now
    )
    from app.application.analysis.knowledge_semantic_analysis import (
        KnowledgeQuestionAnswerStrategy,
        KnowledgeSemanticEntailmentVerifier,
    )
    from app.application.evidence.evidence_assembler import EvidenceAssembler
    from app.domain.agent_run.analysis import AnalysisBudget
    from app.domain.evidence.normalizers import default_normalizer_registry

    def unused(*args, **kw):
        raise AssertionError("unexpected knowledge call")

    c.goal_knowledge_strategy = KnowledgeQuestionAnswerStrategy(unused)
    c.goal_knowledge_verifier = KnowledgeSemanticEntailmentVerifier(unused)
    from app.tests.audit_fakes import RecordingAuditSink

    c.observability_sink = RecordingAuditSink()
    c.evidence_ingress = EvidenceAssembler(default_normalizer_registry())
    c.goal_analysis_budget = AnalysisBudget(
        max_claims=24, max_comparison_cells=256, max_output_tokens=8192, max_duration_ms=10000
    )
    c.goal_execution_resolver = GoalExecutionResolver(svc._validator, clock=now)
    _install_runtime(c, (adapter,))
    scripted = Adapter([])
    prepare = chat_model_runtime.prepare_chat_models

    def models(*a, **kw):
        runtime, sources = prepare(*a, **kw)
        mp.setattr(type(runtime), "resolve", lambda *a, **kw: scripted)
        return runtime, sources

    mp.setattr(chat_model_runtime, "prepare_chat_models", models)
    body = net._payload(h, message=q, stream=True)
    body["execution_progress_version"] = "execution-task-progress.v2"
    return h, body, calls, model, scripted


def _install_runtime(container, tools):
    routing = container.route_plan_service._goal_routing
    container.goal_orchestration_runtime = CurrentOrchestrationRuntime(
        PlanExecutor((), goal_tools=tools, goal_execution_enabled=True, clock=routing._clock),
        clock=routing._clock,
        goal_resolver=container.goal_execution_resolver,
        goal_validator=MultiGoalRoutePlanValidator(routing._goal_registry),
        business_date_reader=getattr(container, "knowledge_base_business_date_review_store", None),
    )


def test_sales_http_without_order_dependencies(sales_http):
    h, body, calls, model, scripted = sales_http
    response = h.client.post("/api/chat", json=body)
    assert response.status_code == 200
    events = _events(response.text)
    run_id = response.headers["x-agent-run-id"]
    state = online.store_for(h.settings).read(run_id)
    assert state["runner_id"] == online.SUPERVISOR_RUNNER and state["supervisor_plan"]
    history = h.client.get("/api/sessions/" + body["session_id"] + "/messages").json()
    assert calls == [("sales_amount_total_by_month", ("2024-02-01", "2024-03-01"))]
    assert state["status"] == "completed", history[-1]["content"]
    assert len(history) == 2 and history[-1]["delivery_status"] == "complete"
    answer = "".join(e["content"] for e in events if e["type"] == "answer_delta")
    assert answer == history[-1]["content"] and answer.count("413 CNY") == 2
    assert "887" not in answer and "955" not in answer
    citations = next(e["items"] for e in events if e["type"] == "citations")
    assert len(citations) == 2 and len({c["citation_id"] for c in citations}) == 2
    assert [c["citation_id"] for c in citations] == [
        c["citation_id"] for c in history[-1]["citations"]
    ]
    assert history[-1]["request_id"] == events[0]["request_id"]
    assert len(model.calls) == 1 and not scripted.inputs
    assert events[-1]["type"] == "done" and not any(e["type"] == "error" for e in events)
    replay = h.client.get("/api/chat/agent-runs/" + run_id + "/events?after=2")
    assert _events(replay.text) == events[2:]
    duplicate = h.client.post("/api/chat", json=body)
    assert duplicate.headers["x-agent-run-id"] == run_id and _events(duplicate.text) == events
    assert len(calls) == len(model.calls) == 1
    assert h.client.get("/api/sessions/" + body["session_id"] + "/messages").json() == history
    # Keep the identity but revoke the grants after completion.
    h.actor = h.current = replace(
        h.actor,
        authorization_revision=h.actor.authorization_revision + 1,
        capability_keys=frozenset(),
    )
    for tail in ["", "/events"]:
        denied = h.client.get("/api/chat/agent-runs/" + run_id + tail)
        assert denied.status_code == 403 and "413 CNY" not in denied.text


@pytest.mark.parametrize(
    "sales_http,expected",
    [
        ([("2024-02", 27)], "销售订单数 27 单\n销售额 413 元"),
        ([("2024-02", 0)], "销售订单数 0 单\n销售额 413 元"),
        ([], None),
    ],
    indirect=["sales_http"],
)
def test_inline_monthly_delivery_matches_execution_and_history(sales_http, expected):
    from app.tests.supervisor_delivery_evidence import read_chat_delivery

    h, body, calls, model, scripted = sales_http
    body.update(
        workspace_mode="auto",
        message="请在对话中给我2024年2月销售月报，列出销售订单数和销售总额，每项一行。",
    )
    response = h.client.post("/api/chat", json=body)
    delivery = read_chat_delivery(h, body, response)
    period = ("2024-02-01", "2024-03-01")
    assert calls == [
        ("sales_order_count_by_month", period),
        ("sales_amount_total_by_month", period),
    ]
    assert ("sales_order_count", "sales_amount_total") in h.metric_checks
    assert ("sales_order_count",) in h.metric_checks and ("sales_amount_total",) in h.metric_checks
    assert not model.calls and not scripted.inputs
    events = _events(response.text)
    assert [e["route"] for e in events if e["type"] == "route"] == ["db"]
    assert not any(e["type"] in {"retrieval", "artifact", "report"} for e in events)
    assert not any(h.settings.office_artifact_root.rglob("*.*"))
    if expected:
        delivery.require_completed()
        assert delivery.text == expected
        assert len(delivery.citations) == 4
        assert delivery.view_citations == delivery.citations
    else:
        assert "0 单" not in delivery.text and "413" in delivery.text
        # An empty provider response cannot certify no matching records.
        assert "1. 销售订单数" in delivery.text and "统计结果未通过校验" in delivery.text
        assert "没有匹配记录" not in delivery.text and len(delivery.citations) == 2
    replay = h.client.post("/api/chat", json=body)
    assert _events(replay.text) == events and len(calls) == 2


def test_inline_monthly_denied_selection_does_not_fetch_any_metric(sales_http):
    from app.tests.supervisor_delivery_evidence import read_chat_delivery

    h, body, calls, model, scripted = sales_http
    body.update(
        workspace_mode="auto",
        message="2024年2月销售月报发在这里，只写销售额和销售订单数。",
    )
    response = h.client.post("/api/chat", json=body)
    delivery = read_chat_delivery(h, body, response)
    assert h.metric_checks == [("sales_amount_total", "sales_order_count")]
    assert not model.calls and not scripted.inputs and not calls and not delivery.citations
    assert "413" not in delivery.text and "无数据" not in delivery.text


_TRAVEL_FACT = "报销时需要提交出差审批单。"


@pytest.mark.parametrize(
    "instruction,notice",
    [("只列销售额", "固定指标"), ("先不要查", "暂停"), ("不要查询数据库，只要报告", "暂停")],
)
def test_monthly_constraints_survive_ordinary_semantic_routing(sales_http, instruction, notice):
    h, body, calls, model, scripted = sales_http
    query = body["message"] = f"生成2024年2月销售月报，{instruction}"
    model.tasks = iter([proposal(query, "business.descriptive_analysis", output="summary")])
    response = h.client.post("/api/chat", json=body)
    assert response.status_code == 200
    events = _events(response.text)
    text = "".join(e["content"] for e in events if e["type"] == "answer_delta")
    assert not calls and len(model.calls) <= 1 and not scripted.inputs
    assert notice in text and "413" not in text
    assert not any(e["type"] == "citations" and e["items"] for e in events)


@pytest.fixture
def mixed_http(sales_http, monkeypatch, request):
    """Real goal tools with one synthetic KB release and a reviewed business date."""
    from app.application.knowledge_base.knowledge_scope_registry_provider import (
        StaticScopeRegistryProvider,
    )
    from app.domain.query_routing.scope_registry_provider import source_binding_version
    from app.tests import test_multi_goal_runtime_handoff as kb
    from app.tests.test_multi_goal_document_identity import _record_with_documents

    h, *_ = sales_http
    c = h.container
    routing = c.route_plan_service._goal_routing
    flags = FeatureFlags(
        _env_file=None,
        **(
            h.settings.flags.model_dump()
            | dict(kb_business_date_review_v1=True, knowledge_base_release_pipeline=True)
        ),
    )
    monkeypatch.setattr(Settings, "flags", property(lambda _: flags))
    registry = routing._agent_registry
    first = registry.sources[0].model_copy(update={"knowledge_base_ids": frozenset({"kb-a"})})
    routing._agent_registry = registry.model_copy(
        update={"sources": [first, *registry.sources[1:]]}
    )
    c.scope_registry_provider = StaticScopeRegistryProvider(routing._agent_registry)
    h.runtime = h.runtime.model_copy(
        update={"source_binding_version": source_binding_version(routing._agent_registry)}
    )
    snapshot = c.route_plan_service._knowledge_snapshot_service
    snapshot._source.records = (_record_with_documents("kb-a", (("doc-a", "报销办法.pdf", True),)),)
    snapshot._clock = routing._clock
    reviewed = routing._clock().date()
    dates = SimpleNamespace(
        active_date_for=lambda line: reviewed if line.document_id == "doc-a" else None
    )
    c.knowledge_base_business_date_review_store = dates
    runtime = c.goal_orchestration_runtime
    retrievals = []
    operations = []

    class Retrieval(kb._Retrieval):
        def retrieve_raw(self, query, kb_id, **kwargs):
            retrievals.append((query, kb_id))
            ref = kwargs["snapshot_ref"]
            line = kb.KnowledgeBaseEvidenceLineageV1(
                source_kind="chunk",
                kb_id=kb_id,
                kb_release_id=ref.release_id,
                content_version_id=ref.content_version_id,
                document_index_version_id=ref.document_index_version_id,
                document_id="doc-a",
                document_revision_id="revision-doc-a",
                chunk_id="chunk-doc-a",
                content_hash="a" * 64,
            )
            item = kb.EvidenceItem(
                text=_TRAVEL_FACT,
                kb_id=kb_id,
                file_id=line.document_id,
                index_version=ref.document_index_version_id,
                source_type="chunk",
                knowledge_base_lineage=line,
            )
            pack = kb.EvidencePack(
                query=query,
                index_version=item.index_version,
                items=[] if getattr(request, "param", None) == "empty" else [item],
            )
            return SimpleNamespace(kb_id=kb_id, pack=pack)

    class Completion:
        provider_id = provider_version = "synthetic"

        def complete(self, request):
            operations.append(request.operation)
            payload = json.loads(request.prompt.rsplit("\n", 1)[-1])
            if request.operation == "knowledge_answer":
                (source,) = payload["EVIDENCE"]
                assert _TRAVEL_FACT in request.prompt and "413 CNY" not in request.prompt
                return json.dumps(
                    dict(
                        answer_kind="direct_answer",
                        missing_conditions=[],
                        claims=[
                            dict(
                                text=_TRAVEL_FACT,
                                evidence_ids=[source["evidence_id"]],
                                risk_level="high",
                            )
                        ],
                    )
                )
            assert request.operation == "knowledge_verify"
            (claim,) = payload["CLAIMS"]
            (source,) = payload["EVIDENCE"]
            assert claim["evidence_ids"] == [source["evidence_id"]]
            parts = claim.get("parts", [])
            assert len(parts) == claim.get("check_count", 0)
            text = "".join(parts) if parts else claim["text"]
            assert text == source["text"] == _TRAVEL_FACT
            return json.dumps(
                dict(
                    decisions=[
                        dict(
                            claim_id=claim["claim_id"],
                            outcome="supported",
                            relevance="answers_question",
                            evidence_ids=claim["evidence_ids"],
                            **({"checks": ["supported"] * len(parts)} if parts else {}),
                        )
                    ]
                )
            )

    search = kb.GoalKnowledgeSearchTool(
        kb.KnowledgeSearchTool(
            Retrieval(), membership_verifier=kb._Membership(), clock=routing._clock
        ),
        snapshots=snapshot,
        registry=c.scope_registry_provider,
        clock=routing._clock,
    )
    _install_runtime(c, (*runtime._executor.published_goal_tools, search))
    c.goal_knowledge_strategy = kb.KnowledgeQuestionAnswerStrategy(Completion())
    c.goal_knowledge_verifier = kb.KnowledgeSemanticEntailmentVerifier(Completion())
    return *sales_http, retrievals, operations


@pytest.mark.parametrize("mixed_http", ["empty"], indirect=True)
@pytest.mark.parametrize("knowledge_first", [False, True])
@pytest.mark.parametrize("presentation", ["brief", "standard"])
def test_only_empty_search_leaves_independent_verified_total_visible(
    mixed_http, knowledge_first, presentation
):
    h, body, calls, model, scripted, retrievals, operations = mixed_http
    sales = "2024年2月销售额"
    body["workspace_mode"] = "auto"
    question = "查询企业知识库中的出差补贴标准"
    parts = (question, sales) if knowledge_first else (sales, question)
    query = body["message"] = "；".join(parts)
    task = proposal(query, "business.descriptive_analysis", output="summary")
    (amount,) = task["requirements"]
    amount["analysis_answer"] = {"operation": "total", "presentation": presentation}
    (knowledge,) = proposal(question, "knowledge.question_answer", output="answer")["requirements"]
    knowledge.update(
        source_category="企业知识库", objective=question, document_answer_purpose="document_content"
    )
    task["requirements"] = [knowledge, amount] if knowledge_first else [amount, knowledge]
    for item, part in zip(task["requirements"], parts, strict=True):
        start = query.index(part)
        item["span"] = dict(start=start, end=start + len(part))
    model.tasks = iter([task])
    response = h.client.post("/api/chat", json=body)
    events = _events(response.text)
    text = "".join(e["content"] for e in events if e["type"] == "answer_delta")
    citations = next((e["items"] for e in events if e["type"] == "citations"), [])
    assert calls == [("sales_amount_total_by_month", ("2024-02-01", "2024-03-01"))]
    assert retrievals == [(question, "kb-a")]
    assert len(model.calls) == 1 and not operations and not scripted.inputs
    assert (text.index("未检索到相关资料") < text.index("413 CNY")) == knowledge_first
    assert question in text and _TRAVEL_FACT not in text
    assert "### 1." in text and "### 2." in text
    assert "暂无可交付" not in text
    if presentation == "brief":
        assert "2024-02-01 至 2024-02-29" in text and "| 月份 |" not in text
    else:
        assert r"| 2024\-02 | 413 CNY | 【2】 |" in text
    assert [item["source_type"] for item in citations] == ["db_row", "db_row"]
    history = h.client.get("/api/sessions/" + body["session_id"] + "/messages").json()
    assert history[-1]["content"] == text
    assert [c["citation_id"] for c in citations] == [
        c["citation_id"] for c in history[-1]["citations"]
    ]
    assert _events(h.client.post("/api/chat", json=body).text) == events
    assert len(calls) == len(retrievals) == len(model.calls) == 1


def test_synthetic_verifier_checks_split_claims_against_source(mixed_http, monkeypatch):
    h, *_ = mixed_http
    completion = h.container.goal_knowledge_verifier._completion.completion
    parts = ["提交申请后，", "保存回执。"]
    original = "".join(parts)
    monkeypatch.setitem(globals(), "_TRAVEL_FACT", original)
    source = dict(evidence_id="evidence-1", text=original)
    claim = dict(claim_id="claim-1", evidence_ids=["evidence-1"], parts=parts, check_count=2)

    def verify(proposed):
        request = SimpleNamespace(
            operation="knowledge_verify",
            prompt=json.dumps(dict(CLAIMS=[proposed], EVIDENCE=[source])),
        )
        return json.loads(completion.complete(request))["decisions"][0]

    assert verify(claim)["checks"] == ["supported", "supported"]
    for invalid in (
        dict(parts=[parts[0], "删除回执。"]),
        dict(check_count=1),
        dict(evidence_ids=["other-source"]),
    ):
        with pytest.raises(AssertionError):
            verify(claim | invalid)


@pytest.mark.parametrize("knowledge_first", [False, True])
@pytest.mark.parametrize("mode", ["direct", "repair", "lost_goal", "unreviewed", "channel"])
def test_sales_and_knowledge_reach_the_same_turn(mixed_http, knowledge_first, mode):
    h, body, calls, model, scripted, retrievals, operations = mixed_http
    sales = "2024年2月销售额"
    question = "差旅报销需要什么手续"
    if mode == "channel":
        body["workspace_mode"] = "auto"
        question = "从公司知识库中查" + question
    parts = (question, sales) if knowledge_first else (sales, question)
    query = body["message"] = "；".join(parts)
    task = proposal(query, "business.descriptive_analysis", output="summary")
    (amount,) = task["requirements"]
    (knowledge,) = proposal(question, "knowledge.question_answer", output="answer")["requirements"]
    knowledge["document_answer_purpose"] = "document_content"
    if mode == "channel":
        knowledge.update(source_category="公司知识库", objective=question)
    task["requirements"] = [knowledge, amount] if knowledge_first else [amount, knowledge]
    for item, part in zip(task["requirements"], parts, strict=True):
        start = query.index(part)
        item["span"] = dict(start=start, end=start + len(part))
    candidates = [task]
    if mode in {"repair", "lost_goal"}:
        invalid = deepcopy(task)
        invalid["requirements"][0 if knowledge_first else 1]["source_category"] = "差旅报销"
        if mode == "lost_goal":
            candidates = [proposal(query, "business.descriptive_analysis", output="summary")]
        candidates.insert(0, invalid)
    if mode == "unreviewed":
        h.container.knowledge_base_business_date_review_store.active_date_for = lambda _: None
    model.tasks = iter(candidates)
    response = h.client.post("/api/chat", json=body)
    assert response.status_code == 200
    events = _events(response.text)
    run_id = response.headers["x-agent-run-id"]
    state = online.store_for(h.settings).read(run_id)
    text = "".join(e["content"] for e in events if e["type"] == "answer_delta")
    citations = next((e["items"] for e in events if e["type"] == "citations"), [])
    assert len(model.calls) == len(candidates) and not scripted.inputs
    if mode == "lost_goal":
        assert not calls and not retrievals and not operations and not citations
        assert _TRAVEL_FACT not in text and "413 CNY" not in text
        return
    expected = [("sales_amount_total_by_month", ("2024-02-01", "2024-03-01"))]
    assert calls == expected and retrievals == [(question, "kb-a")]
    if mode == "unreviewed":
        assert state["status"] == "failed" and not operations and not citations
        assert "日期" in text and _TRAVEL_FACT not in text and "413 CNY" not in text
        return
    assert state["status"] == "completed", text
    assert operations == ["knowledge_answer", "knowledge_verify"]
    assert "887" not in text and "955" not in text
    assert (text.index(_TRAVEL_FACT) < text.index("413 CNY")) == knowledge_first
    assert [c["source_type"] for c in citations] == ["chunk", "db_row", "db_row"]
    assert len({c["citation_id"] for c in citations}) == 3
    history = h.client.get("/api/sessions/" + body["session_id"] + "/messages").json()
    assert len(history) == 2 and history[-1]["content"] == text
    assert [c["citation_id"] for c in citations] == [
        c["citation_id"] for c in history[-1]["citations"]
    ]
    assert _events(h.client.get(f"/api/chat/agent-runs/{run_id}/events").text) == events
    assert _events(h.client.post("/api/chat", json=body).text) == events
    assert calls == expected and retrievals == [(question, "kb-a")]
    assert len(model.calls) == len(candidates) and len(operations) == 2
