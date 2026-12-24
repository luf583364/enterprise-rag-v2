"""Historical-report reads retain rule restrictions without interpreting new text."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.application.reporting.governed_ad_hoc_report_coordinator import (
    GovernedAdHocReportCoordinator,
)
from app.application.orchestration.governed_analytics_chat_primary import (
    GovernedAnalyticsChatPrimary,
)
from app.application.access.current_historical_analysis_scope import historical_sales_query_rule_ids
from app.domain.agent_run.governed_analytics_query_spec import GovernedAnalyticsQuerySpecV2
from app.domain.db.catalog import LF_SALES_SOURCE_ID


def artifact(*, source_id=LF_SALES_SOURCE_ID, metric_ids=("sales_amount_total",), specs=True):
    query_specs = (
        (GovernedAnalyticsQuerySpecV2.model_construct(source_id=source_id, metric_ids=metric_ids),)
        if specs
        else ()
    )
    return SimpleNamespace(
        frozen_scope=SimpleNamespace(source_ids=(source_id,)),
        analysis_output=SimpleNamespace(
            verified_snapshot=SimpleNamespace(
                analysis_input=SimpleNamespace(evidence=SimpleNamespace(query_specs=query_specs))
            )
        ),
    )


def test_historical_sales_rule_comes_from_typed_evidence_not_followup_text():
    assert historical_sales_query_rule_ids(
        artifact(metric_ids=("sales_amount_total", "sales_order_count"))
    ) == ("sales_amount_total", "sales_order_count")
    assert historical_sales_query_rule_ids(artifact(source_id="another_source")) == ()
    with pytest.raises(ValueError, match="HISTORICAL_SALES_RULE_SCOPE_UNAVAILABLE"):
        historical_sales_query_rule_ids(artifact(specs=False))
    with pytest.raises(ValueError, match="HISTORICAL_SALES_RULE_SCOPE_UNAVAILABLE"):
        historical_sales_query_rule_ids(artifact(metric_ids=("unknown_metric",)))


def test_logistics_history_requires_typed_logistics_rules_and_current_permission():
    from app.application.data_services.data_platform_runtime import CurrentDataQueryRuleAccess
    from app.domain.db.catalog import LF_LOGISTICS_SOURCE_ID

    historical = artifact(source_id=LF_LOGISTICS_SOURCE_ID, metric_ids=("shipment_count",))
    assert historical_sales_query_rule_ids(historical, include_logistics=True) == (
        "shipment_count",
    )
    assert historical_sales_query_rule_ids(historical) == ()
    with pytest.raises(ValueError):
        historical_sales_query_rule_ids(
            artifact(source_id=LF_LOGISTICS_SOURCE_ID, metric_ids=("sales_amount_total",)),
            include_logistics=True,
        )
    actor = SimpleNamespace(actor_id="reader", authorization_revision=1)

    def denied(**_):
        raise PermissionError("revoked logistics rule")

    guard = CurrentDataQueryRuleAccess(
        identities=object(),
        capabilities=SimpleNamespace(resolve_actor=lambda _: actor),
        rules=SimpleNamespace(require_query=denied),
        logistics_managed=True,
    )
    with pytest.raises(PermissionError, match="revoked logistics rule"):
        guard.require_historical_artifact(actor, historical, "report.read")


def test_revoked_sales_rule_blocks_historical_report_before_render_or_save():
    now = datetime.now(UTC)
    calls = []

    def denied(envelope, rule_ids):
        calls.append(rule_ids)
        raise PermissionError("data_query_rule_forbidden")

    coordinator = GovernedAdHocReportCoordinator(
        organization_id="org-1",
        historical_store=SimpleNamespace(get_exact=lambda **_: artifact()),
        report_service=SimpleNamespace(
            save_snapshot_v4=lambda *a, **k: pytest.fail(
                "denied historical data must not be persisted"
            )
        ),
        clock=lambda: now,
        query_access_guard=denied,
    )
    envelope = SimpleNamespace(
        actor_context=SimpleNamespace(actor_id="actor-1"), requested_analysis_output_ref=object()
    )
    grant = SimpleNamespace(
        issued_at=now - timedelta(minutes=1), expires_at=now + timedelta(minutes=1)
    )
    with pytest.raises(PermissionError, match="data_query_rule_forbidden"):
        coordinator.generate(
            query_envelope=envelope, context_packet=object(), route_plan=object(), grant=grant
        )
    assert calls == [("sales_amount_total",)]


@pytest.mark.parametrize("order", ["guard_first", "coordinator_first", "constructor"])
def test_primary_propagates_guard_for_all_coordinator_attachment_orders(order):
    observed = []
    coordinator = SimpleNamespace(attach_query_access_guard=observed.append)

    def guard(*_):
        return None

    primary = GovernedAnalyticsChatPrimary(
        runtime=object(),
        artifacts=object(),
        closure_provider=object(),
        ad_hoc_report_coordinator=coordinator if order == "constructor" else None,
        query_access_guard=guard if order == "constructor" else None,
    )
    if order == "guard_first":
        primary.attach_query_access_guard(guard)
        primary.attach_ad_hoc_report_coordinator(coordinator)
    elif order == "coordinator_first":
        primary.attach_ad_hoc_report_coordinator(coordinator)
        primary.attach_query_access_guard(guard)
    assert observed == [guard]


@pytest.mark.parametrize("denied_check,expected_saves", [(2, 0), (3, 1)])
@pytest.mark.parametrize("chat_composition", [None, False, True])
def test_historical_rule_is_rechecked_before_save_and_before_delivery(
    tmp_path, monkeypatch, denied_check, expected_saves, chat_composition
):
    from app.application.reporting.report_service import ReportService
    from app.tests.test_historical_analysis_artifacts import _artifact, _generate_ad_hoc_report

    original_init = GovernedAdHocReportCoordinator.__init__
    original_save = ReportService.save_snapshot_v4
    checks = []
    saves = []

    def guard(envelope, rule_ids):
        checks.append(rule_ids)
        if len(checks) == denied_check:
            raise PermissionError("data_query_rule_forbidden")

    def guarded_init(self, **kwargs):
        original_init(self, **kwargs, query_access_guard=guard)

    def save(self, *args, **kwargs):
        saves.append(True)
        return original_save(self, *args, **kwargs)

    # The extraction test covers LF provenance; reuse the full hash-closed historical fixture for lifecycle checks.
    monkeypatch.setattr(
        "app.application.reporting.governed_ad_hoc_report_coordinator.historical_sales_query_rule_ids",
        lambda _, **kwargs: ("sales_amount_total",),
    )
    monkeypatch.setattr(GovernedAdHocReportCoordinator, "__init__", guarded_init)
    monkeypatch.setattr(ReportService, "save_snapshot_v4", save)
    with pytest.raises(PermissionError, match="data_query_rule_forbidden"):
        _generate_ad_hoc_report(_artifact(chat_composition=chat_composition), tmp_path)
    assert len(checks) == denied_check
    assert len(saves) == expected_saves


@pytest.mark.parametrize("action", ["report.list", "report.preview", "report.export"])
def test_historical_reads_recheck_current_rule_and_hide_revoked_artifacts(tmp_path, action):
    from app.application.access.historical_analysis_access import (
        HistoricalAnalysisAccessService,
        HistoricalAnalysisAccessDenied,
    )
    from app.tests.test_historical_analysis_artifacts import _artifact, _store, _revalidator

    saved = _artifact()
    store, _ = _store(tmp_path)
    store.put(saved)
    revalidator, _, capabilities = _revalidator(saved)
    current = capabilities.current
    calls = []

    def denied(actor, artifact, requested_action):
        calls.append((actor, artifact, requested_action))
        raise PermissionError("revoked query rule")

    revalidator.attach_query_access_guard(denied)
    access = HistoricalAnalysisAccessService(
        organization_id="org-1", store=store, revalidator=revalidator
    )
    with pytest.raises(HistoricalAnalysisAccessDenied):
        access.require_exact(
            actor=current, analysis_output_ref=saved.analysis_output.to_ref(), action=action
        )
    assert calls == [(current, saved, action)]
    assert access.list_authorized(actor=current) == ()


def test_historical_route_rechecks_rules_without_another_query_or_text_parser():
    from app.tests.test_historical_analysis_artifacts import _artifact, _revalidator

    saved = _artifact()
    revalidator, _, capabilities = _revalidator(saved)
    current = capabilities.current
    envelope = SimpleNamespace(
        actor_context=SimpleNamespace(
            actor_id=current.actor_id,
            authorization_revision=current.authorization_revision,
            auth_session_id="session-1",
            identity_version="identity.v1",
        )
    )
    grant = SimpleNamespace(
        actor_id=current.actor_id,
        authorization_revision=current.authorization_revision,
        scope_outcome="full",
        authorized_goal_types=("delivery.report_request",),
    )
    calls = []

    def denied(actor, artifact, action):
        calls.append((actor, artifact, action))
        raise PermissionError("revoked query rule")

    revalidator.attach_query_access_guard(denied)
    with pytest.raises(PermissionError):
        revalidator.is_currently_authorized_for_route(
            envelope=envelope, base_grant=grant, artifact=saved
        )
    assert calls == [(current, saved, "report.create")]
