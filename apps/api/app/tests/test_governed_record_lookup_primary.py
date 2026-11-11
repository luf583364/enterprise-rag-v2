"""Real SQL adapter-to-Delivery chain with synthetic rows and explicit access fakes."""

import asyncio
from dataclasses import dataclass
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.application.query_routing.analysis_directive_service import AnalysisDirectiveService
from app.application.access.database_query_access import DatabaseQueryAccessDenied
from app.application.data_services.db_service import DbService
from app.application.orchestration.governed_record_lookup_primary import (
    GovernedRecordLookupPrimary,
    GovernedRecordLookupPrimaryError,
    _record_admission_policy,
)
from app.core.app_config import QueryCatalogItemConfig
from app.domain.db.catalog import build_query_catalog
from app.domain.evidence.decisions import default_admission_policy
from app.domain.db.result_status import DB_RECORD_SOURCE_TIMESTAMP_UNKNOWN
from app.domain.query_routing.hashing import canonical_sha256
from app.tests.audit_fakes import RecordingAuditSink
from app.tests.test_db_catalog_policy import _config_with_catalog
from app.tests.test_route_plan_cutover import _planned_proceed
from app.tests.test_route_plan_fixtures import NOW, _env, _packet

ORDER = "RD0792504250068"
QUERY = f"查询订单 {ORDER} 的数量和状态，输出表格。"


def _request():
    planned = _planned_proceed()
    envelope = _env("request-1")
    envelope = envelope.model_copy(
        update={
            "query_input": envelope.query_input.model_copy(update={"raw_query": QUERY}),
        }
    )
    packet = _packet(QUERY, "request-1")
    grant = planned.grant.model_copy(
        update={
            "workspace": "business",
            "authorized_goal_types": ("business.order.lookup",),
            "requested_goal_types": ("business.order.lookup",),
            "authorized_capability_ids": ("business_lookup",),
            "authorized_source_ids": ("sales_db",),
        }
    )
    base = planned.plan
    goal = base.goals[0].model_copy(
        update={
            "domain": "business",
            "goal_type": "business.order.lookup",
            "standalone_query": QUERY,
            "evidence_requirements": tuple(
                requirement.model_copy(update={"evidence_kind": "business_record"})
                for requirement in base.goals[0].evidence_requirements
            ),
        }
    )
    route = base.model_copy(
        update={
            "goals": (goal,),
            "query_resolution": base.query_resolution.model_copy(update={"effective_query": QUERY}),
            "scope": base.scope.model_copy(update={"authorized_scope_grant_ref": grant.to_ref()}),
            "request_ref": base.request_ref.model_copy(
                update={
                    "context_packet_id": packet.context_packet_id,
                    "query_envelope_hash": canonical_sha256(envelope),
                }
            ),
        }
    )
    sidecar = AnalysisDirectiveService().build(route)
    return dict(
        envelope=envelope,
        route_plan=route,
        grant=grant,
        context_packet=packet,
        analysis_directive=sidecar.directive,
        analysis_directive_decision=sidecar.decision,
    )


@dataclass
class _Access:
    query: str
    checks: int = 0
    revoke_at: int | None = None

    def require_current(self, *, query_id, db_slot, role, request_id, catalog_fingerprint):
        assert (query_id, db_slot, role, request_id) == (
            "order_detail",
            "sales_db",
            "analyst",
            "request-1",
        )
        assert len(catalog_fingerprint) == 64
        self.revalidate()

    def revalidate(self):
        self.checks += 1
        if self.revoke_at is not None and self.checks >= self.revoke_at:
            raise DatabaseQueryAccessDenied()


class _AccessFactory:
    def __init__(self, *, revoke_at=None):
        self.access = _Access(QUERY, revoke_at=revoke_at)
        self.binds = 0

    def bind(self, *, grant, envelope, route_plan, query):
        self.binds += 1
        assert grant.authorized_source_ids == ("sales_db",)
        assert grant.request_id == envelope.request_context.request_id
        assert route_plan.scope.authorized_scope_grant_ref == grant.to_ref()
        assert query == self.access.query
        self.access.revalidate()
        return self.access


class _Executor:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def execute(self, query):
        self.calls.append(query)
        return self.rows


class _AuditAndSpanSink(RecordingAuditSink):
    def __init__(self):
        super().__init__()
        self.spans = []

    def record_span(self, record):
        self.spans.append(record)


def _runtime(rows, *, sink=None, access_factory=None, analysis_runner=None, max_rows=10):
    executor = _Executor(rows)
    sink = sink or RecordingAuditSink()
    access_factory = access_factory or _AccessFactory()
    catalog = build_query_catalog(
        _config_with_catalog(
            QueryCatalogItemConfig(
                id="order_detail",
                query_type="sales_order",
                db_slot="sales_db",
                required_slots=["order_no"],
                roles=["system"],
                max_rows=max_rows,
                sql="SELECT ORDERNUM, QUANTITY, STATUS FROM ORDERS WHERE ORDERNUM = :order_no",
                result_fields=["ORDERNUM", "QUANTITY", "STATUS"],
            )
        )
    )
    service = DbService(executor, catalog=catalog, observability_sink=sink, release_id="release-1")
    runtime = GovernedRecordLookupPrimary(
        db_service=service,
        access_factory=access_factory,
        analysis_runner=analysis_runner,
        observability_sink=sink,
        clock=lambda: NOW,
    )
    return runtime, executor, sink, access_factory


def test_db_runs_once_then_real_evidence_analysis_and_typed_table_delivery():
    runtime, executor, sink, factory = _runtime([[ORDER, 12, "已完成"], [ORDER, 3, "待发货"]])
    result = asyncio.run(runtime.run(**_request()))
    assert len(executor.calls) == 1
    assert len(sink.records) == 1
    assert sink.records[0].request_id == "request-1"
    assert factory.binds == 1 and factory.access.checks == 4
    assert result.view_model.status in {"ready", "partial"}
    assert result.citations
    assert result.citations == result.view_model.citations
    assert ORDER in result.compatibility_text
    assert "已完成" in result.compatibility_text
    assert "待发货" in result.compatibility_text
    assert "data_table" in {block.kind for block in result.view_model.blocks}


@pytest.mark.parametrize("change", ["grant", "context", "kind", "directive"])
def test_unbound_contracts_fail_before_sql_and_before_access_binding(change):
    request = _request()
    if change == "grant":
        request["grant"] = request["grant"].model_copy(update={"grant_id": "other"})
    elif change == "context":
        request["context_packet"] = request["context_packet"].model_copy(
            update={"context_packet_id": "other"}
        )
    elif change == "kind":
        route = request["route_plan"]
        goal = route.goals[0]
        request["route_plan"] = route.model_copy(
            update={
                "goals": (
                    goal.model_copy(
                        update={
                            "evidence_requirements": (
                                goal.evidence_requirements[0].model_copy(
                                    update={"evidence_kind": "governed_document"}
                                ),
                            ),
                        }
                    ),
                )
            }
        )
    else:
        request["analysis_directive"] = None
    runtime, executor, _, factory = _runtime([[ORDER, 1, "已完成"]])
    with pytest.raises(GovernedRecordLookupPrimaryError):
        asyncio.run(runtime.run(**request))
    assert executor.calls == []
    assert factory.binds == 0


def test_empty_sql_result_is_distinct_from_backend_failure_without_second_execution():
    runtime, executor, sink, _ = _runtime([])
    with pytest.raises(GovernedRecordLookupPrimaryError, match="GOVERNED_RECORD_LOOKUP_EMPTY"):
        asyncio.run(runtime.run(**_request()))
    assert len(executor.calls) == 1 and sink.records[0].row_count == 0


def test_audit_failure_stops_chain_without_deliverable_or_second_source():
    class BrokenAudit(RecordingAuditSink):
        def record_audit(self, record):
            raise OSError("private error")

    runtime, executor, _, _ = _runtime([[ORDER, 1, "已完成"]], sink=BrokenAudit())
    with pytest.raises(GovernedRecordLookupPrimaryError, match="AUDIT_PERSISTENCE_UNAVAILABLE"):
        asyncio.run(runtime.run(**_request()))
    assert len(executor.calls) == 1


def test_revocation_at_delivery_prevents_previously_verified_values_from_being_returned():
    runtime, executor, sink, factory = _runtime(
        [[ORDER, 1, "已完成"]], access_factory=_AccessFactory(revoke_at=4), sink=_AuditAndSpanSink()
    )
    with pytest.raises(GovernedRecordLookupPrimaryError, match="governed_database_access_denied"):
        asyncio.run(runtime.run(**_request()))
    assert len(executor.calls) == 1 and len(sink.records) == 1
    assert factory.access.checks == 4
    stop = sink.spans[-1]
    assert stop.status == "denied" and stop.trace_id == "request-1"
    assert stop.attributes == {
        "reason_code": "governed_database_access_denied",
        "terminal_stage": "delivery",
        "execution_invoked": True,
    }
    assert ORDER not in stop.model_dump_json()


def test_bind_denial_preserves_typed_reason_and_trace_without_sql_audit():
    runtime, executor, sink, _ = _runtime(
        [[ORDER, 1, "已完成"]], access_factory=_AccessFactory(revoke_at=1), sink=_AuditAndSpanSink()
    )
    with pytest.raises(GovernedRecordLookupPrimaryError) as error:
        asyncio.run(runtime.run(**_request()))
    assert error.value.reason_codes == ("governed_database_access_denied",)
    assert not executor.calls and not sink.records
    assert sink.spans[-1].attributes == {
        "reason_code": "governed_database_access_denied",
        "terminal_stage": "authorization",
        "execution_invoked": False,
    }


def test_optional_span_failure_does_not_replace_authorization_denial():
    class BrokenSpan(_AuditAndSpanSink):
        def record_span(self, record):
            raise OSError("private telemetry error")

    runtime, executor, sink, _ = _runtime(
        [[ORDER, 1, "已完成"]], access_factory=_AccessFactory(revoke_at=1), sink=BrokenSpan()
    )
    with pytest.raises(GovernedRecordLookupPrimaryError) as error:
        asyncio.run(runtime.run(**_request()))
    assert error.value.reason_codes == ("governed_database_access_denied",)
    assert "private" not in str(error.value)
    assert not executor.calls and not sink.records


def test_sql_time_revocation_preserves_code_and_denied_read_audit_without_delivery():
    runtime, executor, sink, factory = _runtime(
        [[ORDER, 1, "已完成"]], access_factory=_AccessFactory(revoke_at=3)
    )
    with pytest.raises(GovernedRecordLookupPrimaryError) as error:
        asyncio.run(runtime.run(**_request()))
    assert error.value.reason_codes == ("GOVERNED_DATABASE_ACCESS_DENIED",)
    assert len(executor.calls) == 1 and len(sink.records) == 1
    assert sink.records[0].outcome == "denied" and sink.records[0].row_count == 1
    assert factory.access.checks == 3


def test_failed_analysis_cannot_fall_back_to_raw_sql_rows():
    class NoDelivery:
        def run(self, **kwargs):
            return SimpleNamespace(shadow=SimpleNamespace(reason_codes=("TEST_NO_DELIVERY",)))

    runtime, executor, _, _ = _runtime([[ORDER, 1, "已完成"]], analysis_runner=NoDelivery())
    with pytest.raises(GovernedRecordLookupPrimaryError, match="ANALYSIS_NOT_DELIVERABLE"):
        asyncio.run(runtime.run(**_request()))
    assert len(executor.calls) == 1


def test_policy_truncation_delivers_only_governed_rows_and_explicit_limitations():
    runtime, executor, _, _ = _runtime([[ORDER, 1, "已完成"], [ORDER, 2, "未交付"]], max_rows=1)
    result = asyncio.run(runtime.run(**_request()))
    assert "已完成" in result.compatibility_text
    assert "未交付" not in result.compatibility_text
    assert "RESULT_TRUNCATED" in result.view_model.model_dump_json()
    assert len(executor.calls) == 1


def test_missing_update_time_is_never_fabricated_and_is_explicit_in_delivery():
    runtime, _, _, _ = _runtime([[ORDER, 0, "已完成"]])
    original = runtime._analysis.run
    observed = []

    def capture(**kwargs):
        observed.extend(item.candidate.freshness for item in kwargs["evidence"].items)
        return original(**kwargs)

    runtime._analysis.run = capture
    result = asyncio.run(runtime.run(**_request()))
    assert observed and all(
        item.status == "unknown" and item.data_as_of is None for item in observed
    )
    assert "来源未提供数据更新时间；以下为本次查询返回的记录。" in result.compatibility_text
    assert any(
        item.code == DB_RECORD_SOURCE_TIMESTAMP_UNKNOWN
        for block in result.view_model.blocks
        if block.kind == "limitations"
        for item in block.items
    )


def test_unknown_freshness_exception_does_not_change_global_or_analytics_policy():
    default = default_admission_policy(policy_snapshot_version="policy-v1")
    specific = _record_admission_policy("policy-v1")
    before = {rule.candidate_kind: rule for rule in default.freshness_policy.rules}
    after = {rule.candidate_kind: rule for rule in specific.freshness_policy.rules}
    assert before["business_record"].unknown_effect == "reject"
    assert after["business_record"].unknown_effect == "accept_with_limitation"
    assert before["metric_observation"].unknown_effect == "reject"
    assert all(before[key] == after[key] for key in before if key != "business_record")
    assert default.provenance_policy == specific.provenance_policy
    assert default.maximum_data_classification == specific.maximum_data_classification
    assert default.required_policy_snapshot_version == specific.required_policy_snapshot_version


def test_missing_mandatory_freshness_notice_refuses_even_an_otherwise_valid_table():
    runtime, executor, _, _ = _runtime([[ORDER, 1, "已完成"]])
    original = runtime._analysis.run

    def broken_delivery(**kwargs):
        consumer = kwargs["delivery_view_consumer"]

        def strip_notice(view):
            consumer(
                view.model_copy(
                    update={
                        "blocks": tuple(
                            block for block in view.blocks if block.kind != "limitations"
                        )
                    }
                )
            )

        return original(**{**kwargs, "delivery_view_consumer": strip_notice})

    runtime._analysis.run = broken_delivery
    with pytest.raises(GovernedRecordLookupPrimaryError, match="FRESHNESS_LIMITATION_MISSING"):
        asyncio.run(runtime.run(**_request()))
    assert len(executor.calls) == 1


def test_expired_grant_refuses_before_database_access():
    request = _request()
    request["grant"] = request["grant"].model_copy(
        update={"expires_at": NOW - timedelta(seconds=1)}
    )
    runtime, executor, _, factory = _runtime([[ORDER, 1, "已完成"]])
    with pytest.raises(GovernedRecordLookupPrimaryError, match="GOVERNED_RECORD_SCOPE_INVALID"):
        asyncio.run(runtime.run(**request))
    assert not executor.calls and factory.binds == 0


def test_raw_extra_columns_never_reach_verified_table_or_citations():
    runtime, executor, _, _ = _runtime([[ORDER, 1, "已完成", "PRIVATE_UNDECLARED_COLUMN"]])
    result = asyncio.run(runtime.run(**_request()))
    assert "PRIVATE_UNDECLARED_COLUMN" not in result.view_model.model_dump_json()
    assert "PRIVATE_UNDECLARED_COLUMN" not in result.compatibility_text
    assert len(executor.calls) == 1
