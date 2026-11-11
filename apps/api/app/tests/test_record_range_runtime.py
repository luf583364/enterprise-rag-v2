"""Production record adapters and layer handoffs with fake adjacent data stores."""

from datetime import timedelta

import pytest

from app.application.execution.agent_tools import KnowledgeSearchTool
from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.execution.goal_knowledge_search_tool import GoalKnowledgeSearchTool
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.execution.plan_executor import PlanExecutor
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.retrieval.evidence import EvidencePack
from app.tests.test_authorized_knowledge_base_snapshot import FakeSnapshotSource, _record
from app.tests.test_fixed_e0_multi_kb_execution import _MultiRetrieval, _Membership
from app.tests.test_goal_routing_service import _registries
from app.tests.test_record_query_filters import _row
from app.tests.test_route_clarification_diagnostics import _runtime


def _record_runtime(
    *, date_header="订单日期", denied=False, query=None, rows=None, time_reply=None, tmp_path=None
):
    query = query or "查询2026年10月牌号 T03 的订单/销售记录，输出数量、销售单价。"
    routing, model, _, sessions, envelope, packet = _runtime(query)
    if tmp_path is not None:
        from app.infrastructure.persistence.db import make_engine, init_db, make_session_factory
        from app.infrastructure.persistence.sqlite_pending_route_store import (
            SqlitePendingRouteStore,
        )
        from app.application.query_routing.route_clarification_service import (
            RouteClarificationService,
        )
        from app.tests.test_multi_goal_original_context_store import _Secrets

        engine = make_engine(f"sqlite:///{(tmp_path / 'record-continuation.db').as_posix()}")
        init_db(engine)
        sessions = make_session_factory(engine)
        routing._clarification = RouteClarificationService(
            SqlitePendingRouteStore(sessions, original_context_secrets=_Secrets())
        )
    from app.infrastructure.persistence.sqlite_goal_continuation_store import (
        SqliteGoalContinuationStore,
    )
    from app.tests.test_multi_goal_original_context_store import _Secrets

    routing._goal_continuation_references = SqliteGoalContinuationStore(
        sessions, _Secrets(), enabled=True
    )
    routing._goal_routing._record_range_lookup_enabled = True
    routing._goal_routing._automatic_record_source_binding_enabled = True
    routing._multi_goal_execution_enabled = True
    planned = routing.plan(envelope=envelope, packet=packet)
    if time_reply:
        from app.tests.test_multi_goal_slot_continuation import _reply

        replies = (time_reply,) if isinstance(time_reply, str) else time_reply
        for index, reply in enumerate(replies):
            assert planned.status == "clarify"
            assert planned.clarification.missing_requirements == ("time_scope",)
            planned = _reply(
                routing, envelope, packet, planned, request_id=f"request:date:{index}", text=reply
            )
    assert planned.status == "planned", planned.reason_codes
    handoff = planned.multi_goal_handoff
    assert handoff is not None
    assert {r.evidence_kind for r in handoff.route.goals[0].evidence_requirements} == {
        "governed_document"
    }
    now = envelope.request_context.received_at + timedelta(seconds=1)
    snapshots = AuthorizedKnowledgeBaseSnapshotService(
        FakeSnapshotSource(tuple(_record(kb, 1) for kb in handoff.grant.knowledge_base_ids)),
        clock=lambda: now,
    )
    first_kb = handoff.grant.knowledge_base_ids[0]

    class Retrieval(_MultiRetrieval):
        def __init__(self):
            super().__init__(strategy="per_resource")

        def revalidate_snapshot_access(self, **kwargs):
            self.checks.append(kwargs)
            if denied:
                from app.application.execution.execution_control_context import (
                    ExecutionScopeViolation,
                )

                raise ExecutionScopeViolation("CURRENT_ACCESS_DENIED")

        def retrieve(self, query, kb, **kwargs):
            assert kwargs["period_start"] is None and kwargs["period_end"] is None
            self.calls.append((kb, kwargs))
            ref = kwargs["snapshot_ref"]
            lineage = KnowledgeBaseEvidenceLineageV1(
                source_kind="chunk",
                kb_id=kb,
                kb_release_id=ref.release_id,
                content_version_id=ref.content_version_id,
                document_index_version_id=ref.document_index_version_id,
                document_id="file",
                document_revision_id="revision-file",
                chunk_id="chunk",
                content_hash="a" * 64,
            )
            items = (
                (
                    rows
                    if rows is not None
                    else [
                        _row(date_header=date_header),
                        _row(when="2026-09-30", date_header=date_header, row_id="old"),
                        _row(grade="T030", date_header=date_header, row_id="other"),
                    ]
                )
                if kb == first_kb
                else []
            )
            return EvidencePack(
                query=query,
                index_version=ref.document_index_version_id,
                items=[
                    item.model_copy(
                        update={
                            "kb_id": kb,
                            "index_version": ref.document_index_version_id,
                            "knowledge_base_lineage": lineage.model_copy(
                                update={"chunk_id": f"chunk-{item.row_id}"}
                            ),
                        }
                    )
                    for item in items
                ],
            )

    retrieval = Retrieval()
    registry, scopes = _registries()

    class Registry:
        def snapshot(self, context=None):
            return scopes

        def snapshot_for_source_binding_version(self, version, context=None):
            assert version == handoff.grant.source_binding_version
            return scopes

        def source_binding_version(self, snapshot):
            return handoff.grant.source_binding_version

    tool = GoalKnowledgeSearchTool(
        KnowledgeSearchTool(retrieval, membership_verifier=_Membership(), clock=lambda: now),
        snapshots=snapshots,
        registry=Registry(),
        clock=lambda: now,
        record_range_lookup_enabled=True,
    )
    runtime = CurrentOrchestrationRuntime(
        PlanExecutor((), goal_tools=(tool,), goal_execution_enabled=True, clock=lambda: now),
        clock=lambda: now,
        goal_resolver=GoalExecutionResolver(
            RoutePlanValidator(registry), clock=lambda: now, record_range_lookup_enabled=True
        ),
        goal_validator=MultiGoalRoutePlanValidator(registry, record_range_lookup_enabled=True),
        record_range_lookup_v1=True,
        goal_continuations=routing._goal_continuation_references,
    )
    return handoff, runtime, retrieval, model, routing


@pytest.mark.anyio
async def test_file_range_uses_real_adapter_and_retains_only_matching_row():
    handoff, runtime, retrieval, model, _ = _record_runtime()
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    result = outcome.batch.results[0]
    assert result.status == "ok", result.error_code
    assert len(result.typed_payload.excerpts) == 1
    assert result.typed_payload.excerpts[0].row_id == "r1"
    assert outcome.admission_context is not None
    assert outcome.admission_context.items[0].freshness.status == "unknown"
    assert len(model.calls) == 1
    assert retrieval.calls


@pytest.mark.anyio
async def test_missing_order_date_reaches_safe_error_without_returning_rows():
    handoff, runtime, _, _, _ = _record_runtime(date_header="交期")
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    result = outcome.batch.results[0]
    assert result.status == "failed"
    assert result.error_code == "RECORD_ORDER_DATE_FIELD_MISSING"
    assert result.typed_payload is None


@pytest.mark.anyio
async def test_revoked_access_never_returns_record_payload():
    from app.application.execution.execution_control_context import ExecutionScopeViolation

    handoff, runtime, retrieval, _, _ = _record_runtime(denied=True)
    with pytest.raises(ExecutionScopeViolation):
        await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    assert retrieval.calls == []


@pytest.mark.anyio
async def test_admitted_record_cells_and_row_citations_survive_analysis_and_delivery():
    from app.application.analysis.goal_analysis_handoff import build_goal_analysis_request
    from app.application.analysis.goal_document_analysis import analyze_goal_documents
    from app.application.delivery.goal_delivery_projection import (
        build_goal_delivery_request,
        project_goal_delivery,
        render_goal_delivery_text,
    )
    from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
    from app.domain.agent_run.analysis import AnalysisBudget
    from app.domain.evidence.decisions import default_admission_policy
    from app.domain.evidence.ingestion import EvidenceAdmissionGate
    from app.domain.evidence.normalizers import default_normalizer_registry

    handoff, runtime, _, _, _ = _record_runtime()
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    now = handoff.envelope.request_context.received_at + timedelta(seconds=2)
    proof = outcome.admission_context
    assembler = EvidenceAssembler(default_normalizer_registry())
    processing = assembler.ingest_goal_documents(
        outcome.batch,
        admission_context=proof,
        compilation=outcome.compilation,
        grant=handoff.grant,
        scopes=outcome.knowledge_scopes,
        assessed_at=now,
        route=handoff.route,
    )
    admission = EvidenceAdmissionGate(
        default_admission_policy(policy_snapshot_version=proof.runtime_ref.policy_snapshot_version)
    ).admit_goal_documents(
        processing,
        admission_context=proof,
        batch=outcome.batch,
        grant=handoff.grant,
        route=handoff.route,
        scopes=outcome.knowledge_scopes,
        assessed_at=now,
    )
    from app.domain.evidence.goal_governance import govern_goal_documents

    governance = govern_goal_documents(processing, admission, proof, handoff.route)
    assert governance.sufficiency == "sufficient", admission.decisions
    view = assembler.build_goal_document_evidence_view(
        processing, admission, proof, handoff.route, governance, handoff.grant, built_at=now
    )
    status = build_goal_evidence_status_batch(
        handoff.route,
        outcome.compilation,
        outcome.batch,
        handoff.grant,
        assessed_at=now,
        processing=processing,
        admission=admission,
        admission_context=proof,
        governance=governance,
        view=view,
        scopes=outcome.knowledge_scopes,
    )
    budget = AnalysisBudget(
        max_claims=24, max_comparison_cells=256, max_output_tokens=8192, max_duration_ms=10000
    )
    request = build_goal_analysis_request(
        handoff.route,
        handoff.grant,
        status,
        view,
        budget,
        handoff_at=now,
        record_time_scopes={
            handoff.goal_ids[i.candidate_id]: i.time_scope
            for i in handoff.resolved.goal_resolutions
        },
    )

    class NoModel:
        def propose_goal(self, *args, **kwargs):
            raise AssertionError("exact record rows must not need a narrative model")

    analysis = analyze_goal_documents(request, NoModel(), NoModel(), record_range_lookup_v1=True)
    assert analysis.outcome == "verified", analysis.entries
    claim = analysis.entries[0].verified_claims[0]
    assert claim.text == "数量：56；销售单价 USD：1275"
    assert claim.scope.period_start.isoformat() == "2026-10-01"
    assert claim.evidence_refs[0].evidence_id == view.items[0].evidence_id
    delivery = project_goal_delivery(
        build_goal_delivery_request(request, analysis, handoff.grant, requested_at=now)
    )
    assert delivery.outcome == "ready"
    assert "数量：56；销售单价 USD：1275" in render_goal_delivery_text(delivery)
    assert delivery.citation_catalog[0].citation_id == view.items[0].citation.citation_id
    text = render_goal_delivery_text(delivery)
    assert "不代表该时间范围内的全部记录" in text
    assert "业务日期未审核" not in text
    disabled = analyze_goal_documents(request, NoModel(), NoModel())
    assert disabled.entries[0].reason_codes == ("RECORD_RANGE_LOOKUP_DISABLED",)


@pytest.mark.parametrize(
    "date_header,resume",
    [
        ("订单日期", False),
        ("订单日期", True),
        ("交期日期", True),
        ("订单日期", ("10月份", "2026年")),
        ("交期日期", ("10月份", "2026年")),
    ],
)
def test_chat_stream_preserves_seven_fields_and_clarification_context(
    monkeypatch, tmp_path, date_header, resume
):
    import app.application.conversation.chat_service as chat_service
    from app.application.query_routing.route_plan_service import RoutePlanningResult
    from app.domain.agent_run.analysis import AnalysisBudget
    from app.domain.evidence.normalizers import default_normalizer_registry
    from app.domain.retrieval.evidence import EvidenceItem
    from app.schemas.chat import ChatRequest
    from app.schemas.events import CitationsEvent, RouteEvent, DoneEvent
    from app.tests.test_record_range_lookup import FIELDS
    from app.tests.test_route_plan_cutover import (
        _collect,
        _enable_shared_context,
        _FixedRoutePlanService,
        _ForbiddenTool,
        _answer_text,
    )

    query = f"查询牌号 T03 的订单/销售记录，输出{FIELDS}。"
    headers = (
        "牌号",
        date_header,
        "成交方式",
        "数量",
        "销售单价 USD",
        "销售总额 USD",
        "采购单价 USD",
        "采购总额 USD",
        "交期",
    )
    values = ("T03", "2026-10-15", "FOB", "56", "1275", "71400", "1200", "67200", "2026-11-01")
    row = EvidenceItem(
        text="headers: "
        + " / ".join(headers)
        + "\nrow: "
        + "; ".join(f"{h}={v}" for h, v in zip(headers, values, strict=True)),
        source_type="chunk",
        kb_id="kb",
        file_id="file",
        file_name="records.xlsx",
        table_id="table:1",
        row_id="r1",
        score=0.9,
    )
    handoff, runtime, retrieval, model, routing = _record_runtime(
        query=query if resume else "2026年10月" + query,
        rows=[row],
        time_reply=resume if isinstance(resume, tuple) else "2026年10月" if resume else None,
        tmp_path=tmp_path,
    )
    _enable_shared_context(monkeypatch)

    class Clock(chat_service.datetime):
        @classmethod
        def now(cls, tz=None):
            return handoff.envelope.request_context.received_at + timedelta(seconds=4)

    class Routes(_FixedRoutePlanService):
        record_range_lookup_enabled = True

        def terminate_multi_goal_handoff(self, handoff):
            routing.terminate_multi_goal_handoff(handoff)

    monkeypatch.setattr(chat_service, "datetime", Clock)
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query, kb_id="kb"),
        query_envelope=handoff.envelope,
        route_plan_service=Routes(
            RoutePlanningResult(
                status="planned", authorization_outcome="full", multi_goal_handoff=handoff
            )
        ),
        goal_orchestration_runtime=runtime,
        goal_evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        goal_knowledge_strategy=_ForbiddenTool(),
        goal_knowledge_verifier=_ForbiddenTool(),
        goal_analysis_budget=AnalysisBudget(
            max_claims=24, max_comparison_cells=256, max_output_tokens=8192, max_duration_ms=10000
        ),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    text = _answer_text(events)
    route = next(e for e in events if isinstance(e, RouteEvent))
    assert len(model.calls) == 1
    assert retrieval.calls
    assert any(isinstance(e, DoneEvent) for e in events)
    if date_header == "订单日期":
        assert route.reason == "multi_goal_delivery_v1", text
        for header, value in zip(headers[2:], values[2:], strict=True):
            assert f"{header}：{value}" in text
        assert "不代表该时间范围内的全部记录" in text
        assert len(next(e for e in events if isinstance(e, CitationsEvent)).items) == 1
    else:
        assert "资料缺少订单/销售日期字段" in text
        assert "71400" not in text
        assert all(not e.items for e in events if isinstance(e, CitationsEvent))
