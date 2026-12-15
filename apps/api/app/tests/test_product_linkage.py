"""Synthetic regression for result-driven product queries; never connects to business DBs."""

from datetime import date
from types import SimpleNamespace

import pytest

from app.domain.db.lf_order_detail import (
    PRODUCT_TREND,
    PRODUCT_TREND_GOAL,
    ORDER_GRADE_GOAL,
    detail_catalog,
    product_trend_query,
)
from app.domain.analytics.product_knowledge_binding import ProductKnowledgeRegistry
from app.tests.test_lf_order_detail import facts, read


def seed_product(facts):
    for column in ("PRODUCT_NAME", "CATEGORY_NAME", "SALE_COUNT"):
        facts.execute(f"ALTER TABLE DISSUSER.LF_CESHI ADD COLUMN {column}")
    rows = [
        ("RD0000000123", "2025-05-01", "已完结", "TEST-PP", "PP", 10),
        ("RD0000000124", "2025-06-01", "已定流向", "TEST-PP", "PP", 15),
        ("RD0000000125", "2025-06-04", "已完结", "TEST-PP", "PP", 5),
        ("RD0000000126", "2025-06-01", "已完结", "OTHER-PP", "PP", 99),
        ("RD0000000127", "2025-06-01", "取消", "TEST-PP", "PP", 99),
    ]
    facts.executemany(
        "INSERT INTO DISSUSER.LF_CESHI (ORDER_NUM,ORDER_DATE,STATE_NAME,PRODUCT_NAME,CATEGORY_NAME,SALE_COUNT) VALUES (?,?,?,?,?,?)",
        rows,
    )
    facts.create_function(
        "TO_CHAR", 2, lambda value, fmt: value[:7] if value and fmt == "YYYY-MM" else value
    )


def test_trend_counts_order_grain_and_filters_grade_period_status(facts):
    seed_product(facts)
    facts.execute(
        "INSERT INTO DISSUSER.LF_CESHI SELECT * FROM DISSUSER.LF_CESHI WHERE ORDER_NUM='RD0000000123'"
    )
    page = read(
        facts, product_trend_query(detail_catalog(), "TEST-PP", date(2025, 5, 1), date(2025, 7, 1))
    )
    assert tuple(row[:4] for row in page.rows) == (
        ("2025-05", "TEST-PP", 1, 10),
        ("2025-06", "TEST-PP", 2, 20),
    )


@pytest.mark.parametrize(
    "change", ["SALE_COUNT=NULL", "SALE_COUNT=-1", "CATEGORY_NAME='PE'", "ORDER_DATE=NULL"]
)
def test_trend_quality_failure_is_not_zero_sales(facts, change):
    seed_product(facts)
    facts.execute(f"UPDATE DISSUSER.LF_CESHI SET {change} WHERE ORDER_NUM='RD0000000123'")
    with pytest.raises(ValueError, match="LF_DETAIL_QUALITY_UNVERIFIED"):
        read(
            facts,
            product_trend_query(detail_catalog(), "TEST-PP", date(2025, 5, 1), date(2025, 7, 1)),
        )


def test_product_binding_never_fuzzy_matches_or_enables_drafts():
    registry = ProductKnowledgeRegistry.model_validate(
        {
            "products": [
                dict(
                    product_master_id="pp",
                    source_product_ids=["TEST-PP"],
                    canonical_name="PP Test",
                    kb_id="kb",
                    version="v1",
                    status="enabled",
                )
            ]
        }
    )
    assert registry.resolve_source_exact("TEST-PP").product_master_id == "pp"
    with pytest.raises(ValueError, match="PRODUCT_BINDING_MISSING"):
        registry.resolve_source_exact("TEST-PP-OTHER")
    with pytest.raises(ValueError, match="PRODUCT_BINDING_MISSING"):
        registry.resolve_source_exact("TESTPP")
    registry.products[0].status = "draft"
    with pytest.raises(ValueError, match="PRODUCT_BINDING_NOT_ENABLED"):
        registry.resolve_source_exact("TEST-PP")


def test_source_identity_is_not_normalized_or_overridden_by_a_name():
    registry = ProductKnowledgeRegistry.model_validate(
        {
            "products": [
                dict(
                    product_master_id="one",
                    source_product_ids=["AB-12"],
                    canonical_name="产品甲",
                    kb_id="kb",
                    version="1",
                    status="enabled",
                ),
                dict(
                    product_master_id="two",
                    source_product_ids=["AB12"],
                    canonical_name="产品乙",
                    kb_id="kb",
                    version="1",
                    status="enabled",
                ),
            ]
        }
    )
    assert registry.resolve("产品甲", source_product_id="AB12").identity.product_master_id == "two"
    assert registry.resolve_source_exact("AB-12").product_master_id == "one"
    assert registry.resolve("产品甲", source_product_id="ab12").status == "not_found"
    assert registry.resolve("产品甲").identity.product_master_id == "one"


@pytest.mark.parametrize("grouping, expected_calls", [("月度", 1), ("按周", 0), ("按天", 0)])
def test_chat_known_product_does_not_invent_preceding_order_lookup(
    tmp_path, monkeypatch, facts, grouping, expected_calls
):
    from app.tests import test_multi_goal_route_entry_v1 as entry
    from app.tests.test_lf_detail_chat import synthetic_detail_runtime, run_planned
    from app.tests.test_multi_goal_scope_issuance import _query_context
    from app.tests.test_route_plan_cutover import _answer_text, _enable_shared_context
    from app.tests.test_authorized_knowledge_base_snapshot import NOW
    from app.domain.query_routing.goal_registry import GoalRegistry, GoalDefinition
    from app.domain.query_routing.query_envelope import RequestedResources

    seed_product(facts)
    facts.execute("UPDATE DISSUSER.LF_CESHI SET PRODUCT_NAME='T9999' WHERE PRODUCT_NAME='TEST-PP'")
    candidate, envelope, packet = _query_context(
        ((f"查询牌号T9999在2025年5月1日至2025年6月30日的{grouping}销量", PRODUCT_TREND_GOAL),)
    )
    envelope = envelope.model_copy(
        update={"requested_resources": RequestedResources(selection_mode="auto")}
    )
    monkeypatch.setattr(entry, "_case", lambda: (candidate, envelope, packet))
    registry = GoalRegistry(
        registry_version="direct-product.v1",
        goals=(
            GoalDefinition(
                goal_type=PRODUCT_TREND_GOAL,
                domain="business",
                required_evidence_kinds=("business_record",),
                allowed_evidence_kinds=("business_record",),
                blocking_slot_types=("time_scope",),
            ),
        ),
    )
    monkeypatch.setattr(entry, "_GOAL_REGISTRY", registry)
    routing, plans, *_ = entry._runtime(tmp_path, enabled=True)
    plans._multi_goal_execution_enabled = True
    runtime, reader, calls = synthetic_detail_runtime(facts, routing, monkeypatch, NOW)
    _enable_shared_context(monkeypatch)
    planned = plans.plan(envelope=envelope, packet=packet)
    assert planned.multi_goal_handoff is not None
    assert planned.multi_goal_handoff.pending_state is None
    events = run_planned(planned, plans, envelope, packet, runtime, reader)
    answer = _answer_text(events)
    assert [query.query_id for query in calls] == [PRODUCT_TREND] * expected_calls, answer
    if expected_calls:
        assert calls[0].params[0] == "T9999"
        assert "T9999" in answer
    else:
        assert "粒度" in answer, answer


def test_chat_order_grade_drives_monthly_product_sales(tmp_path, monkeypatch, facts):
    from app.tests import test_multi_goal_route_entry_v1 as entry
    from app.tests.test_lf_detail_chat import synthetic_detail_runtime, run_planned
    from app.tests.test_multi_goal_scope_issuance import _query_context
    from app.tests.test_route_plan_cutover import _answer_text, _enable_shared_context
    from app.tests.test_authorized_knowledge_base_snapshot import NOW
    from app.domain.query_routing.goal_registry import GoalRegistry, GoalDefinition
    from app.domain.query_routing.query_envelope import RequestedResources

    seed_product(facts)
    candidate, envelope, packet = _query_context(
        (
            ("查订单RD0000000123的牌号", ORDER_GRADE_GOAL),
            ("统计该牌号2025年5月1日至2025年6月30日的销售趋势", PRODUCT_TREND_GOAL),
        )
    )
    a, b = candidate.goal_candidates
    candidate = candidate.model_copy(
        update={
            "goal_candidates": (
                a,
                b.model_copy(update={"depends_on_candidate_ids": (a.candidate_id,)}),
            )
        }
    )
    envelope = envelope.model_copy(
        update={"requested_resources": RequestedResources(selection_mode="auto")}
    )
    registry = GoalRegistry(
        registry_version="test-linkage.v1",
        goals=tuple(
            GoalDefinition(
                goal_type=kind,
                domain="business",
                required_evidence_kinds=("business_record",),
                allowed_evidence_kinds=("business_record",),
                blocking_slot_types=("time_scope",)
                if kind == PRODUCT_TREND_GOAL
                else ("business_identifier",),
            )
            for kind in (ORDER_GRADE_GOAL, PRODUCT_TREND_GOAL)
        ),
    )
    monkeypatch.setattr(entry, "_case", lambda: (candidate, envelope, packet))
    monkeypatch.setattr(entry, "_GOAL_REGISTRY", registry)
    routing, plans, *_ = entry._runtime(tmp_path, enabled=True)
    plans._multi_goal_execution_enabled = True
    runtime, reader, calls = synthetic_detail_runtime(facts, routing, monkeypatch, NOW)
    check = reader.access.require_detail

    def with_cutoff(*args, **kwargs):
        value = check(*args, **kwargs)
        value.data_as_of = "2025-06-30"
        return value

    reader.access.require_detail = with_cutoff
    _enable_shared_context(monkeypatch)
    planned = plans.plan(envelope=envelope, packet=packet)
    assert planned.multi_goal_handoff is not None, (planned.status, planned.reason_codes)
    assert planned.multi_goal_handoff.pending_state is None, (
        planned.multi_goal_handoff.resolved.goal_resolutions
    )
    events = run_planned(planned, plans, envelope, packet, runtime, reader)
    answer = _answer_text(events).replace("\\-", "-").replace("\\.", ".")
    assert [q.query_id for q in calls] == ["lf_order_grade_detail_v1", PRODUCT_TREND], answer
    assert calls[1].params[0] == "TEST-PP"
    assert "100.00%" in answer and "吨" in answer and "OTHER-PP" not in answer, answer


def test_chat_order_grade_drives_governed_product_knowledge(tmp_path, monkeypatch, facts):
    from app.tests import test_multi_goal_route_entry_v1 as entry
    from app.tests.test_lf_detail_chat import synthetic_detail_runtime, run_planned
    from app.tests.test_multi_goal_scope_issuance import _query_context
    from app.tests.test_route_plan_cutover import _answer_text, _enable_shared_context
    from app.tests.test_authorized_knowledge_base_snapshot import NOW
    from app.domain.query_routing.goal_registry import GoalRegistry, GoalDefinition
    from app.domain.query_routing.query_envelope import RequestedResources

    seed_product(facts)
    candidate, envelope, packet = _query_context(
        (
            ("查订单RD0000000123的牌号", ORDER_GRADE_GOAL),
            ("解释该牌号的性能", "knowledge.question_answer"),
        )
    )
    a, b = candidate.goal_candidates
    candidate = candidate.model_copy(
        update={
            "goal_candidates": (
                a,
                b.model_copy(update={"depends_on_candidate_ids": (a.candidate_id,)}),
            )
        }
    )
    envelope = envelope.model_copy(
        update={"requested_resources": RequestedResources(selection_mode="auto")}
    )
    monkeypatch.setattr(entry, "_case", lambda: (candidate, envelope, packet))
    registry = GoalRegistry(
        registry_version="test-product-knowledge.v1",
        goals=(
            GoalDefinition(
                goal_type=ORDER_GRADE_GOAL,
                domain="business",
                required_evidence_kinds=("business_record",),
                allowed_evidence_kinds=("business_record",),
                blocking_slot_types=("business_identifier",),
            ),
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                required_evidence_kinds=("governed_document",),
                allowed_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr(entry, "_GOAL_REGISTRY", registry)
    original_registry = entry._registry_for_documents

    def kb_registry():
        registry = original_registry()
        return registry.model_copy(
            update={
                "sources": [
                    source.model_copy(update={"document_ids": ()}) for source in registry.sources
                ]
            }
        )

    monkeypatch.setattr(entry, "_registry_for_documents", kb_registry)
    routing, plans, *_ = entry._runtime(tmp_path, enabled=True)
    plans._multi_goal_execution_enabled = True
    routing.product_linkage_enabled = True
    source = plans._knowledge_snapshot_service._source
    source.read_authorized_release_records = lambda ids: tuple(
        r for r in source.records if r.knowledge_base.kb_id in ids
    )
    runtime, reader, calls = synthetic_detail_runtime(facts, routing, monkeypatch, NOW)
    check = reader.access.require_detail

    def with_cutoff(*args, **kwargs):
        value = check(*args, **kwargs)
        value.data_as_of = "2025-06-30"
        return value

    reader.access.require_detail = with_cutoff
    _enable_shared_context(monkeypatch)
    planned = plans.plan(envelope=envelope, packet=packet)
    assert planned.multi_goal_handoff is not None, (planned.status, planned.reason_codes)
    assert planned.multi_goal_handoff.pending_state is None, (
        planned.multi_goal_handoff.resolved.goal_resolutions
    )
    from app.tests.test_multi_goal_runtime_handoff import _Retrieval, _Membership, _PinnedRegistry
    from app.tests.test_goal_feedback_knowledge_runtime import _chat, _Completion
    from app.application.execution.goal_knowledge_search_tool import GoalKnowledgeSearchTool
    from app.application.execution.agent_tools import KnowledgeSearchTool
    from app.application.execution.plan_executor import PlanExecutor
    from app.tests.test_route_plan_cutover import _FixedRoutePlanService
    import app.application.conversation.chat_service as chat

    retrieval = _Retrieval()
    products = ProductKnowledgeRegistry.model_validate(
        {
            "products": [
                dict(
                    product_master_id="pp",
                    source_product_ids=["TEST-PP"],
                    canonical_name="PP Test",
                    kb_id="kb-a",
                    version="v1",
                    status="enabled",
                )
            ]
        }
    )
    search = GoalKnowledgeSearchTool(
        KnowledgeSearchTool(retrieval, membership_verifier=_Membership(), clock=reader.clock),
        snapshots=plans._knowledge_snapshot_service,
        registry=_PinnedRegistry(planned.multi_goal_handoff.grant.source_binding_version),
        clock=reader.clock,
        result_binding_enabled=True,
        product_registry=products,
        product_dependency_reader=lambda: reader,
    )
    from app.application.execution.goal_execution_resolver import GoalExecutionResolver
    from app.application.query_routing.multi_goal_route_plan_validator import (
        MultiGoalRoutePlanValidator,
    )
    from app.domain.query_routing.route_plan_validator import RoutePlanValidator

    runtime = type(runtime)(
        PlanExecutor(
            (),
            goal_tools=(*runtime._executor.published_goal_tools, search),
            goal_execution_enabled=True,
            goal_result_binding_enabled=True,
            clock=reader.clock,
        ),
        clock=reader.clock,
        goal_resolver=GoalExecutionResolver(RoutePlanValidator(registry), clock=reader.clock),
        goal_validator=MultiGoalRoutePlanValidator(registry),
        knowledge_undated_content_v1=True,
    )
    runtime._business_date_reader = SimpleNamespace(active_date_for=lambda _: NOW.date())
    monkeypatch.setattr(
        _FixedRoutePlanService, "terminate_multi_goal_handoff", lambda *_: None, raising=False
    )
    settings = chat.get_settings()
    monkeypatch.setattr(
        chat,
        "get_settings",
        lambda: SimpleNamespace(
            flags=settings.flags.model_copy(
                update={"product_linkage_v1": True, "goal_result_binding_v1": True}
            )
        ),
    )
    captured = []
    execute = runtime.execute_goal_handoff

    async def record(*args, **kwargs):
        result = await execute(*args, **kwargs)
        captured.append(result)
        return result

    monkeypatch.setattr(runtime, "execute_goal_handoff", record)
    events = _chat(
        planned.multi_goal_handoff,
        runtime,
        _Completion("governed excerpt"),
        lf_detail_execution=reader,
    )
    answer = _answer_text(events)
    assert "governed excerpt" in answer, (
        [d.model_dump() for d in captured[0].compilation.decisions],
        [(r.goal_id, r.status, r.error_code) for r in captured[0].batch.results],
    )
    assert len(calls) == 1 and len(retrieval.calls) == 1
    assert retrieval.calls[0][1]["metadata_filter"] == {
        "product_master_id": "pp",
        "document_validity_status": "active",
    }


def test_chat_order_grade_preserves_partial_delivery_when_product_knowledge_fails(
    tmp_path, monkeypatch, facts
):
    from app.tests import test_multi_goal_route_entry_v1 as entry
    from app.tests.test_lf_detail_chat import synthetic_detail_runtime
    from app.tests.test_multi_goal_scope_issuance import _query_context
    from app.tests.test_route_plan_cutover import (
        _answer_text,
        _enable_shared_context,
        _FixedRoutePlanService,
    )
    from app.tests.test_authorized_knowledge_base_snapshot import NOW
    from app.domain.query_routing.goal_registry import GoalRegistry, GoalDefinition
    from app.domain.query_routing.query_envelope import RequestedResources
    from app.schemas.events import CitationsEvent, RouteEvent

    seed_product(facts)
    candidate, envelope, packet = _query_context(
        (
            ("查订单RD0000000123的牌号", ORDER_GRADE_GOAL),
            ("解释该牌号的性能", "knowledge.question_answer"),
        )
    )
    a, b = candidate.goal_candidates
    candidate = candidate.model_copy(
        update={
            "goal_candidates": (
                a,
                b.model_copy(update={"depends_on_candidate_ids": (a.candidate_id,)}),
            ),
        }
    )
    envelope = envelope.model_copy(
        update={"requested_resources": RequestedResources(selection_mode="auto")}
    )
    monkeypatch.setattr(entry, "_case", lambda: (candidate, envelope, packet))
    registry = GoalRegistry(
        registry_version="test-product-knowledge.v1",
        goals=(
            GoalDefinition(
                goal_type=ORDER_GRADE_GOAL,
                domain="business",
                required_evidence_kinds=("business_record",),
                allowed_evidence_kinds=("business_record",),
                blocking_slot_types=("business_identifier",),
            ),
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                required_evidence_kinds=("governed_document",),
                allowed_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr(entry, "_GOAL_REGISTRY", registry)
    original_registry = entry._registry_for_documents
    monkeypatch.setattr(
        entry,
        "_registry_for_documents",
        lambda: original_registry().model_copy(
            update={
                "sources": [
                    s.model_copy(update={"document_ids": ()}) for s in original_registry().sources
                ]
            }
        ),
    )
    routing, plans, *_ = entry._runtime(tmp_path, enabled=True)
    plans._multi_goal_execution_enabled = True
    routing.product_linkage_enabled = True
    source = plans._knowledge_snapshot_service._source
    source.read_authorized_release_records = lambda ids: tuple(
        r for r in source.records if r.knowledge_base.kb_id in ids
    )
    runtime, reader, calls = synthetic_detail_runtime(facts, routing, monkeypatch, NOW)
    check = reader.access.require_detail

    def with_cutoff(*args, **kwargs):
        value = check(*args, **kwargs)
        value.data_as_of = "2025-06-30"
        return value

    reader.access.require_detail = with_cutoff
    _enable_shared_context(monkeypatch)
    planned = plans.plan(envelope=envelope, packet=packet)
    assert planned.multi_goal_handoff is not None
    from app.tests.test_multi_goal_runtime_handoff import _Membership, _PinnedRegistry, _Retrieval
    from app.tests.test_goal_feedback_knowledge_runtime import _chat, _Completion
    from app.application.execution.goal_knowledge_search_tool import GoalKnowledgeSearchTool
    from app.application.execution.agent_tools import KnowledgeSearchTool
    from app.application.execution.plan_executor import PlanExecutor
    from app.application.execution.goal_execution_resolver import GoalExecutionResolver
    from app.application.query_routing.multi_goal_route_plan_validator import (
        MultiGoalRoutePlanValidator,
    )
    from app.domain.query_routing.route_plan_validator import RoutePlanValidator
    import app.application.conversation.chat_service as chat

    class _FailingRetrieval(_Retrieval):
        def retrieve_raw(self, query, kb, **kwargs):
            self.calls.append((kb, kwargs))
            raise RuntimeError("synthetic vector store unavailable")

    retrieval = _FailingRetrieval()
    products = ProductKnowledgeRegistry.model_validate(
        {
            "products": [
                dict(
                    product_master_id="pp",
                    source_product_ids=["TEST-PP"],
                    canonical_name="PP Test",
                    kb_id="kb-a",
                    version="v1",
                    status="enabled",
                )
            ],
        }
    )
    search = GoalKnowledgeSearchTool(
        KnowledgeSearchTool(retrieval, membership_verifier=_Membership(), clock=reader.clock),
        snapshots=plans._knowledge_snapshot_service,
        registry=_PinnedRegistry(planned.multi_goal_handoff.grant.source_binding_version),
        clock=reader.clock,
        result_binding_enabled=True,
        product_registry=products,
        product_dependency_reader=lambda: reader,
    )
    runtime = type(runtime)(
        PlanExecutor(
            (),
            goal_tools=(*runtime._executor.published_goal_tools, search),
            goal_execution_enabled=True,
            goal_result_binding_enabled=True,
            clock=reader.clock,
        ),
        clock=reader.clock,
        goal_resolver=GoalExecutionResolver(RoutePlanValidator(registry), clock=reader.clock),
        goal_validator=MultiGoalRoutePlanValidator(registry),
        knowledge_undated_content_v1=True,
    )
    runtime._business_date_reader = SimpleNamespace(active_date_for=lambda _: NOW.date())
    monkeypatch.setattr(
        _FixedRoutePlanService, "terminate_multi_goal_handoff", lambda *_: None, raising=False
    )
    settings = chat.get_settings()
    monkeypatch.setattr(
        chat,
        "get_settings",
        lambda: SimpleNamespace(
            flags=settings.flags.model_copy(
                update={"product_linkage_v1": True, "goal_result_binding_v1": True}
            )
        ),
    )
    events = _chat(
        planned.multi_goal_handoff, runtime, _Completion("unused"), lf_detail_execution=reader
    )
    route = next(event for event in events if isinstance(event, RouteEvent))
    answer = _answer_text(events).replace("\\-", "-")
    citations = next(event for event in events if isinstance(event, CitationsEvent))
    assert route.reason == "multi_goal_delivery_v1", (route.reason, answer)
    assert "RD0000000123" in answer and "TEST-PP" in answer, answer
    assert "暂无可交付的事实回答" in answer and "governed excerpt" not in answer, answer
    assert len(calls) == 1 and len(retrieval.calls) == 1
    assert len(citations.items) == 1 and citations.items[0].source_type == "db_row"
