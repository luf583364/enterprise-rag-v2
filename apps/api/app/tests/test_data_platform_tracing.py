"""Structured HTTP queries use the existing request-local observer and persisted reader."""

import asyncio
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace as NS

import anyio
import httpx
import pytest
from fastapi.testclient import TestClient

from app.api import data_platform, observability
from app.api.auth import get_identity_service, require_authenticated
from app.application.orchestration.artifact_resolver import RequestScopedArtifactResolver
from app.application.orchestration.current_five_layer_runtime import CurrentFiveLayerRuntime
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.access.effective_capability_service import EffectiveCapabilityService
from app.application.orchestration.governed_analytics_chat_primary import (
    GovernedAnalyticsChatPrimary,
    request_catalog_for_execution_input,
)
from app.application.orchestration.governed_analytics_five_layer_nodes_v4 import (
    GovernedAnalyticsAnalysisNodeV4,
    GovernedAnalyticsDeliveryNodeV4,
    GovernedAnalyticsEvidenceNodeV4,
    GovernedAnalyticsExecutionNodeV4,
)
from app.application.execution.governed_analytics_tool_v2 import GovernedAnalyticsToolV2
from app.application.orchestration.governed_sales_artifact_codecs import (
    governed_analytics_artifact_codecs,
)
from app.application.delivery.governed_sales_delivery import GovernedSalesDeliveryCoordinator
from app.application.execution.plan_executor import PlanExecutor
from app.core.flags import require_flag
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.delivery_v1 import DeliveryRequestV1
from app.domain.authorization.capabilities import AUDIT_READ_CAPABILITY
from app.domain.observability.sink import AuditPersistenceError, observation_scope, observe_stage
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.tests.test_controlled_data_query_service import NOW, _service
from app.tests.test_data_platform_api import client
from app.tests.test_governed_analytics_execution_v2 import _fixture
from app.tests.test_governed_sales_analysis import _coordinator
from app.tests.test_v2_lf_sales_projection import _envelope


def _traced_client(tmp_path, *, logistics=False):
    api, container, actor, calls = client(logistics=logistics)
    sink = JsonlSink(tmp_path)
    container.observability_sink = sink
    api.app.include_router(observability.router)
    api.app.dependency_overrides[require_flag("observability")] = lambda: None
    # Keep the real capability dependency; only its identity authority is synthetic.
    state = NS(
        actor=replace(actor, capability_keys=actor.capability_keys | {AUDIT_READ_CAPABILITY})
    )
    api.app.dependency_overrides[get_identity_service] = lambda: NS(
        authorization=NS(
            resolve=lambda _: state.actor, require=EffectiveCapabilityService(NS()).require
        ),
        authenticate=lambda _: None,
    )
    metric = "shipment_count" if logistics else "sales_amount_total"
    rule = container.data_query_rule_service.require_query(actor=actor, rule_id=metric)
    payload = dict(
        rule_id=metric,
        rule_version=rule.rule_version,
        definition_hash=rule.definition_hash,
        period_start="2025-01-01",
        period_end_exclusive="2025-02-01",
    )
    return NS(
        api=api,
        container=container,
        actor=actor,
        calls=calls,
        sink=sink,
        state=state,
        payload=payload,
        path=f"/api/data/{'logistics' if logistics else 'sales'}/query",
    )


def _real_service(h, monkeypatch):
    query_id = (
        "shipment_count_by_outbound_month"
        if "logistics" in h.path
        else "sales_amount_total_by_month"
    )
    _, closure, *_ = _fixture(monkeypatch, query_id)
    calls = []

    class SyntheticSql:
        def execute(self, query, *, cancellation_token=None):
            assert cancellation_token is not None
            calls.append(query)
            return [["2025-01", Decimal("17")]]

    provider = NS(resolve=lambda **_: closure)
    tool = GovernedAnalyticsToolV2(
        request_catalog_factory=request_catalog_for_execution_input,
        executor=SyntheticSql(),
        runtime_closure_provider=provider,
        clock=lambda: NOW,
    )
    artifacts = RequestScopedArtifactResolver(
        governed_analytics_artifact_codecs(), clock=lambda: NOW
    )
    coordinator, _ = _coordinator()
    runtime = CurrentFiveLayerRuntime(
        nodes=(),
        artifacts=artifacts,
        clock=lambda: NOW,
        nodes_v4=(
            GovernedAnalyticsExecutionNodeV4(
                runtime=CurrentOrchestrationRuntime(
                    PlanExecutor([], tools_v2=[tool], clock=lambda: NOW)
                )
            ),
            GovernedAnalyticsEvidenceNodeV4(
                analysis_budget=AnalysisBudget(
                    max_claims=24,
                    max_comparison_cells=128,
                    max_output_tokens=2048,
                    max_duration_ms=5000,
                )
            ),
            GovernedAnalyticsAnalysisNodeV4(coordinator=coordinator, monthly_summary_enabled=True),
            GovernedAnalyticsDeliveryNodeV4(
                coordinator=GovernedSalesDeliveryCoordinator(),
                delivery_request_factory=lambda state: DeliveryRequestV1(
                    delivery_request_id="synthetic-delivery",
                    request_ref=state.request_ref,
                    surface="chat",
                    format="view_model",
                    detail_level="standard",
                    locale="zh-CN",
                    timezone="Asia/Shanghai",
                    requested_at=state.updated_at,
                ),
            ),
        ),
        artifacts_v4=artifacts,
    )
    primary = GovernedAnalyticsChatPrimary(
        runtime=runtime, artifacts=artifacts, closure_provider=provider, clock=lambda: NOW
    )
    source = "logistics_lf_2024_2025" if "logistics" in h.path else "sales_lf_2024_2025"
    h.container.controlled_data_query_service = _service(
        primary,
        source_id=source,
        rule_access=lambda actor, rule_id: h.container.data_query_rule_service.require_query(
            actor=actor, rule_id=rule_id
        ),
    )
    snapshot = _envelope("synthetic").runtime_snapshot
    h.container.runtime_snapshot_provider = NS(freeze=lambda _: snapshot)
    return calls, snapshot


@pytest.mark.parametrize("logistics", [False, True])
def test_structured_trace_persists_real_service_work_and_reads_through_authorized_api(
    tmp_path, monkeypatch, logistics
):
    from app.main import create_app

    h = _traced_client(tmp_path, logistics=logistics)
    formal = create_app()
    formal.dependency_overrides.update(h.api.app.dependency_overrides)
    h.api.close()
    h.api = TestClient(formal)
    sql_calls, snapshot = _real_service(h, monkeypatch)
    response = h.api.post(h.path, json=h.payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(sql_calls) == 1
    assert body["request_id"] == body["trace_id"]
    view = body["answer_view"]
    assert view["status"] == "partial"
    assert "POLICY_FILTER_COUNTS_UNAVAILABLE" in str(view)
    metrics = next(b["items"] for b in view["blocks"] if b["kind"] == "metric_grid")
    assert Decimal(str(metrics[0]["value"])) == 17
    assert set(metrics[0]["evidence_ids"]) <= {c["evidence_id"] for c in view["citations"]}
    stored = h.api.get(f"/api/observability/spans/{body['request_id']}")
    assert stored.status_code == 200, stored.text
    (span,) = [s for s in stored.json() if s["name"] == "data.query"]
    assert span["trace_id"] == body["trace_id"]
    assert span["release_id"] == snapshot.release_id
    assert span["status"] == "ok" and span["duration_ms"] >= 0
    assert span["attributes"] == {}
    assert h.sink.read_spans("unrelated-id") == []
    assert "SELECT " not in stored.text and "definition_hash" not in stored.text


def test_interleaved_requests_keep_identity_task_and_worker_spans_separate(tmp_path):
    first, second = _traced_client(tmp_path), _traced_client(tmp_path, logistics=True)
    shared = JsonlSink(tmp_path / "shared")
    actors = []

    async def run():
        arrived, release = asyncio.Event(), asyncio.Event()
        count = 0
        for lane, h in enumerate((first, second)):
            h.container.observability_sink = shared
            original = h.container.controlled_data_query_service.query

            async def query(request, *, _lane=lane, _original=original, **kwargs):
                nonlocal count
                actors.append(
                    (_lane, kwargs["authorization_context"].actor_id, kwargs["request_id"])
                )
                count += 1
                if count == 2:
                    arrived.set()
                await release.wait()

                def worker():
                    with observe_stage("test.worker", lane=_lane):
                        pass

                async def child():
                    await anyio.to_thread.run_sync(worker)

                await asyncio.create_task(child())
                return await _original(request, **kwargs)

            h.container.controlled_data_query_service.query = query
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=first.api.app), base_url="http://test"
            ) as a,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=second.api.app), base_url="http://test"
            ) as b,
        ):
            tasks = [
                asyncio.create_task(a.post(first.path, json=first.payload)),
                asyncio.create_task(b.post(second.path, json=second.payload)),
            ]
            await asyncio.wait_for(arrived.wait(), 5)
            release.set()
            return await asyncio.gather(*tasks)

    responses = asyncio.run(run())
    ids = [r.json()["request_id"] for r in responses]
    assert len(set(ids)) == 2 and all(r.status_code == 200 for r in responses)
    for lane, h in enumerate((first, second)):
        assert (lane, h.actor.actor_id, ids[lane]) in actors
        spans = shared.read_spans(ids[lane])
        assert sorted(s.name for s in spans) == ["data.query", "test.worker"]
        assert next(s for s in spans if s.name == "test.worker").attributes == {"lane": lane}


@pytest.mark.parametrize("outcome", ["ok", "business_error", "timeout", "cancel"])
def test_structured_trace_restores_outer_scope_after_all_exit_paths(tmp_path, caplog, outcome):
    h = _traced_client(tmp_path / "inner")
    outer = JsonlSink(tmp_path / "outer")
    original = h.container.controlled_data_query_service.query
    audits = []
    h.container.data_query_audit = lambda **row: audits.append(row)

    async def run():
        entered = asyncio.Event()

        async def query(request, **kwargs):
            if outcome == "cancel":
                entered.set()
                await asyncio.Event().wait()
            if outcome == "business_error":
                raise RuntimeError("PRIVATE_ROW SELECT password FROM private_host")
            if outcome == "timeout":
                raise TimeoutError("PRIVATE_TIMEOUT")
            return await original(request, **kwargs)

        h.container.controlled_data_query_service.query = query

        async def request():
            with observation_scope(outer, "outer-request", "outer-release"):
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=h.api.app), base_url="http://test"
                ) as api:
                    try:
                        return await api.post(h.path, json=h.payload)
                    finally:
                        with observe_stage("test.after"):
                            pass

        task = asyncio.create_task(request())
        if outcome == "cancel":
            await asyncio.wait_for(entered.wait(), 5)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            response = await task
            assert response.status_code == (200 if outcome == "ok" else 503)
        with observe_stage("test.outside"):
            pass

    asyncio.run(run())
    assert [s.name for s in outer.read_spans()] == ["test.after"]
    assert outer.read_spans()[0].trace_id == "outer-request"
    (span,) = h.sink.read_spans()
    assert span.name == "data.query" and span.trace_id == audits[0]["request_id"]
    assert span.status == ("ok" if outcome == "ok" else "error")
    assert "PRIVATE_" not in caplog.text + span.model_dump_json()
    assert [a["outcome"] for a in audits] == [
        "started",
        "delivered" if outcome == "ok" else "failed",
    ]
    h.container.controlled_data_query_service.query = original
    next_response = h.api.post(h.path, json=h.payload)
    assert next_response.status_code == 200
    assert len(h.sink.read_spans(next_response.json()["request_id"])) == 1


@pytest.mark.parametrize("audit_failure", ["none", "entry", "exit"])
def test_observer_failure_never_masks_mandatory_audit_or_leaks_sensitive_values(
    tmp_path, monkeypatch, caplog, audit_failure
):
    h = _traced_client(tmp_path)
    writes = []

    def broken_span(_):
        writes.append(1)
        raise RuntimeError("PRIVATE_ROW PRIVATE_AMOUNT PRIVATE_SQL PRIVATE_CREDENTIAL PRIVATE_HOST")

    monkeypatch.setattr(h.sink, "record_span", broken_span)

    def audit(**row):
        if audit_failure == "entry" or (audit_failure == "exit" and row["outcome"] == "delivered"):
            raise AuditPersistenceError()

    h.container.data_query_audit = audit
    response = h.api.post(h.path, json=h.payload)
    assert response.status_code == (200 if audit_failure == "none" else 503)
    assert len(h.calls) == (0 if audit_failure == "entry" else 1)
    assert len(writes) == (0 if audit_failure == "entry" else 1)
    if audit_failure != "none":
        assert response.json() == {"detail": "data_query_audit_unavailable"}
    assert "PRIVATE_" not in caplog.text + response.text + str(h.sink.read_spans())


def test_trace_read_permission_and_query_ingress_identity_fields_remain_guarded(tmp_path):
    h = _traced_client(tmp_path)
    response = h.api.post(h.path, json=h.payload)
    trace = response.json()["request_id"]
    assert h.api.get(f"/api/observability/spans/{trace}").status_code == 200
    h.state.actor = replace(h.state.actor, capability_keys=frozenset())
    assert h.api.get(f"/api/observability/spans/{trace}").status_code == 403
    h.api.app.dependency_overrides.pop(data_platform.query_actor)
    before = len(h.calls)
    assert h.api.post(h.path, json=h.payload).status_code == 403
    assert len(h.calls) == before
    h.api.app.dependency_overrides.pop(require_authenticated)
    assert h.api.get(f"/api/observability/spans/{trace}").status_code == 401
    assert h.api.post(h.path, json=h.payload).status_code == 401
    other = _traced_client(tmp_path / "other")
    for field in ("trace_id", "request_id", "root_span_id", "actor_id"):
        assert other.api.post(other.path, json=other.payload | {field: "forged"}).status_code == 422
    assert other.calls == [] and other.sink.read_spans() == []


def test_failed_observer_preserves_original_query_failure(tmp_path, monkeypatch, caplog):
    h = _traced_client(tmp_path)

    async def query(*_, **__):
        raise TimeoutError("PRIVATE_QUERY")

    def write(_):
        raise RuntimeError("PRIVATE_OBSERVER")

    h.container.controlled_data_query_service.query = query
    monkeypatch.setattr(h.sink, "record_span", write)
    response = h.api.post(h.path, json=h.payload)
    assert response.status_code == 503
    assert "type=TimeoutError" in caplog.text and "type=RuntimeError" not in caplog.text
    assert "PRIVATE_" not in response.text + caplog.text
