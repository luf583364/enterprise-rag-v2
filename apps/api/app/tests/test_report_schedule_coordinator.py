from __future__ import annotations

from collections import deque
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace
from threading import Condition, Event, Thread
import time as wall_time

import pytest

from app.application.reporting.report_data_readiness import (
    ReportDataBindingV1,
    ReportDataReadinessDecisionV1,
)
from app.application.reporting.governed_standard_report_coordinator import (
    GovernedStandardReportRuntimeInput,
)
from app.application.reporting.report_schedule_coordinator import (
    DeterministicScheduledReportRoutingAdapter,
    ReportScheduleCoordinator,
    ScheduledReportAuthorizationDenied,
    ScheduledReportAuthorizationV1,
    ScheduledReportGenerationResultV1,
    ScheduledReportRoutingRejected,
    ScheduledReportRoutingResultV1,
    ScheduledReportRuntimeFailed,
    SharedGovernedReportRuntimeAdapter,
    scheduled_report_request_id,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.query_routing.query_envelope import QUERY_ENVELOPE_SCHEMA_VERSION
from app.domain.query_routing.route_plan import ROUTE_PLAN_SCHEMA_VERSION
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.reporting.definition_v1 import (
    REPORT_TEMPLATE_V1_SCHEMA_VERSION,
    StandardReportDefinitionV1,
)
from app.domain.reporting.request_plan_v1 import (
    REPORT_PROFILE_V1_SCHEMA_VERSION,
    ReportRequestPlanV1,
    ReportingPeriodRequestV1,
    StandardReportRequestV1,
)
from app.domain.reporting.schedule_v1 import (
    ReportRecipientRevisionV1,
    ReportRecurrenceV1,
    ReportRetryPolicyV1,
    ReportScheduleConfirmationV1,
    ReportScheduleV1,
)
from app.domain.reporting.snapshot_v4 import (
    REPORT_SNAPSHOT_V4_SCHEMA_VERSION,
    EffectiveReportSettingsV4,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_report_schedule_store import (
    SqliteReportScheduleStore,
)

NOW = datetime(2026, 9, 8, 2, 0, tzinfo=UTC)


def test_disabled_schedule_boundary_has_no_effect() -> None:
    fixture = _fixture(enabled=False)

    result = fixture.coordinator.advance(
        schedule_id="schedule-1",
        nominal_period=_period(date(2026, 9, 7)),
    )

    assert result.status == "flag_disabled"
    assert fixture.calls == []


def test_ready_run_passes_routing_then_existing_five_layer_runtime(tmp_path: Path) -> None:
    fixture = _fixture(tmp_path=tmp_path)
    fixture.readiness_statuses.append("ready")

    result = fixture.coordinator.advance(
        schedule_id="schedule-1",
        nominal_period=_period(date(2026, 9, 7)),
    )

    assert result.status == "generated"
    assert result.run is not None and result.run.status == "generated"
    assert fixture.calls == [
        "authorize",
        "readiness",
        "routing",
        "five_layer",
        "delivery",
    ]
    assert fixture.store.get_run(result.run.run_id) == result.run

    recovered = fixture.coordinator.advance(
        schedule_id="schedule-1",
        nominal_period=_period(date(2026, 9, 7)),
    )
    assert recovered.status == "generated"
    assert fixture.calls[-2:] == ["authorize", "delivery"]


def test_scheduled_runtime_adapter_calls_the_shared_report_coordinator() -> None:
    calls = []

    class _SharedCoordinator:
        async def generate(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(
                report_snapshot=SimpleNamespace(
                    report_family=routing.report_request_plan.request.report_family_id,
                    report_profile_ref=(routing.report_request_plan.request.report_profile_ref),
                    to_ref=lambda: _ref(
                        "report-v4-shared",
                        REPORT_SNAPSHOT_V4_SCHEMA_VERSION,
                    ),
                ),
                canonical_html_sha256="a" * 64,
            )

    fixture = _fixture(enabled=False)
    schedule = fixture.store.get_schedule("schedule-1")
    assert schedule is not None
    definition = fixture.store.get_definition(
        schedule.definition_ref.artifact_id,
        schedule.definition_ref.revision,
    )
    assert definition is not None
    period = _period(date(2026, 9, 7))
    authorization = fixture.resolve(schedule=schedule)
    routing = fixture.validate_and_bind(
        nominal_period=period,
        definition=definition,
    )
    result = SharedGovernedReportRuntimeAdapter(_SharedCoordinator()).generate_scheduled(
        routing=routing,
        authorization=authorization,
        data_as_of=NOW,
    )

    assert result.report_snapshot_ref.artifact_id == "report-v4-shared"
    assert result.canonical_html_sha256 == "a" * 64
    assert calls == [
        {
            "runtime_input": routing.runtime_input,
            "grant": authorization.scope_grant,
            "data_as_of": NOW,
            "report_request_plan": routing.report_request_plan,
        }
    ]


def test_scheduled_routing_requires_exact_server_owned_request_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _fixture(enabled=False)
    schedule = fixture.store.get_schedule("schedule-1")
    assert schedule is not None
    definition = fixture.store.get_definition(
        schedule.definition_ref.artifact_id,
        schedule.definition_ref.revision,
    )
    assert definition is not None
    nominal_period = _period(date(2026, 9, 7))
    request_id = scheduled_report_request_id(
        schedule=schedule,
        definition=definition,
        nominal_period=nominal_period,
    )
    assert request_id != scheduled_report_request_id(
        schedule=schedule.model_copy(update={"revision": 2}),
        definition=definition,
        nominal_period=nominal_period,
    )
    assert request_id != scheduled_report_request_id(
        schedule=schedule,
        definition=definition.model_copy(update={"revision": 2}),
        nominal_period=nominal_period,
    )
    assert request_id != scheduled_report_request_id(
        schedule=schedule,
        definition=definition,
        nominal_period=_period(date(2026, 9, 6)),
    )

    monkeypatch.setattr(
        "app.application.reporting.report_schedule_coordinator._query_envelope_ref",
        lambda _envelope: _ref(request_id, QUERY_ENVELOPE_SCHEMA_VERSION),
    )
    monkeypatch.setattr(
        "app.application.reporting.report_schedule_coordinator._route_plan_ref",
        lambda _route: _ref(f"route:{request_id}", ROUTE_PLAN_SCHEMA_VERSION),
    )

    def runtime_input(identity: str) -> GovernedStandardReportRuntimeInput:
        return GovernedStandardReportRuntimeInput(
            query_envelope=SimpleNamespace(
                request_context=SimpleNamespace(
                    request_id=identity,
                    trace_id=identity,
                ),
                actor_context=SimpleNamespace(
                    actor_id=schedule.owner_actor_id,
                    authorization_revision=7,
                ),
            ),
            context_packet=SimpleNamespace(
                envelope=SimpleNamespace(request_id=identity),
                selected_turns=(),
                recent_window=(),
                memory_summary="",
            ),
            route_plan=SimpleNamespace(
                request_ref=SimpleNamespace(request_id=identity, trace_id=identity),
                disposition="proceed",
                delivery_intent=SimpleNamespace(mode="report"),
                goals=(
                    SimpleNamespace(
                        goal_type="delivery.report_request",
                        goal_id="report-goal-1",
                    ),
                ),
            ),
        )

    authorization = fixture.resolve(schedule=schedule)
    accepted = DeterministicScheduledReportRoutingAdapter(
        lambda **_kwargs: runtime_input(request_id)
    ).validate_and_bind(
        schedule=schedule,
        definition=definition,
        nominal_period=nominal_period,
        authorization=authorization,
        now=NOW,
    )
    assert accepted.report_request_plan.request_id == request_id

    with pytest.raises(
        ScheduledReportRoutingRejected,
        match="SCHEDULED_QUERY_ROUTING_REJECTED",
    ):
        DeterministicScheduledReportRoutingAdapter(
            lambda **_kwargs: runtime_input("client-request-id")
        ).validate_and_bind(
            schedule=schedule,
            definition=definition,
            nominal_period=nominal_period,
            authorization=authorization,
            now=NOW,
        )


def test_scheduled_definition_and_shared_delivery_carry_logistics_family() -> None:
    calls = []

    class _SharedCoordinator:
        async def generate(self, **kwargs):
            calls.append(kwargs["report_request_plan"].request.report_family_id)
            request = kwargs["report_request_plan"].request
            return SimpleNamespace(
                report_snapshot=SimpleNamespace(
                    report_family=request.report_family_id,
                    report_profile_ref=request.report_profile_ref,
                    to_ref=lambda: _ref(
                        "report-v4-logistics",
                        REPORT_SNAPSHOT_V4_SCHEMA_VERSION,
                    ),
                ),
                canonical_html_sha256="f" * 64,
            )

    fixture = _fixture(enabled=False)
    definition = _definition().model_copy(
        update={
            "definition_id": "definition-logistics",
            "display_name": "物流日报",
            "report_family_id": "logistics_standard_v1",
            "report_profile_ref": _ref(
                "profile-logistics",
                REPORT_PROFILE_V1_SCHEMA_VERSION,
            ),
        }
    )
    period = _period(date(2026, 9, 7))
    routing = fixture.validate_and_bind(
        nominal_period=period,
        definition=definition,
    )
    schedule = _schedule(
        definition=definition,
        recipients=_recipients(),
        max_attempts=1,
    )
    result = SharedGovernedReportRuntimeAdapter(_SharedCoordinator()).generate_scheduled(
        routing=routing,
        authorization=fixture.resolve(schedule=schedule),
        data_as_of=NOW,
    )

    assert calls == ["logistics_standard_v1"]
    assert result.report_snapshot_ref.artifact_id == "report-v4-logistics"


@pytest.mark.parametrize(
    ("snapshot_family", "use_request_profile"),
    (
        ("sales_standard_v1", True),
        ("logistics_standard_v1", False),
    ),
)
def test_scheduled_runtime_rejects_cross_family_or_profile_snapshot(
    snapshot_family: str,
    use_request_profile: bool,
) -> None:
    fixture = _fixture(enabled=False)
    definition = _definition().model_copy(
        update={
            "definition_id": "definition-logistics",
            "report_family_id": "logistics_standard_v1",
            "report_profile_ref": _ref(
                "profile-logistics",
                REPORT_PROFILE_V1_SCHEMA_VERSION,
            ),
        }
    )
    routing = fixture.validate_and_bind(
        nominal_period=_period(date(2026, 9, 7)),
        definition=definition,
    )
    request = routing.report_request_plan.request

    class _SharedCoordinator:
        async def generate(self, **_kwargs):
            return SimpleNamespace(
                report_snapshot=SimpleNamespace(
                    report_family=snapshot_family,
                    report_profile_ref=(
                        request.report_profile_ref
                        if use_request_profile
                        else _ref(
                            "profile-other",
                            REPORT_PROFILE_V1_SCHEMA_VERSION,
                        )
                    ),
                    to_ref=lambda: _ref(
                        "report-v4-mismatched",
                        REPORT_SNAPSHOT_V4_SCHEMA_VERSION,
                    ),
                ),
                canonical_html_sha256="f" * 64,
            )

    with pytest.raises(
        ScheduledReportRuntimeFailed,
        match="SCHEDULED_REPORT_IDENTITY_MISMATCH",
    ):
        SharedGovernedReportRuntimeAdapter(_SharedCoordinator()).generate_scheduled(
            routing=routing,
            authorization=fixture.resolve(
                schedule=_schedule(
                    definition=definition,
                    recipients=_recipients(),
                    max_attempts=1,
                )
            ),
            data_as_of=NOW,
        )


def test_restart_recovers_waiting_run_and_duplicate_worker_observes_lease(
    tmp_path: Path,
) -> None:
    fixture = _fixture(tmp_path=tmp_path, max_attempts=3)
    fixture.readiness_statuses.extend(("not_ready", "ready"))
    first = fixture.coordinator.advance(
        schedule_id="schedule-1",
        nominal_period=_period(date(2026, 9, 7)),
    )
    assert first.status == "waiting_for_data"
    assert first.run is not None

    fixture.store.claim_run_lease(
        run_id=first.run.run_id,
        expected_row_version=first.run.revision,
        worker_id="other-worker",
        now=NOW + timedelta(minutes=1),
        lease_expires_at=NOW + timedelta(minutes=2),
    )
    fixture.clock.value = NOW + timedelta(minutes=1)
    busy = fixture.coordinator.advance(
        schedule_id="schedule-1",
        nominal_period=_period(date(2026, 9, 7)),
    )
    assert busy.status == "lease_busy"

    fixture.clock.value = NOW + timedelta(minutes=3)
    recovered = fixture.coordinator.advance(
        schedule_id="schedule-1",
        nominal_period=_period(date(2026, 9, 7)),
    )
    assert recovered.status == "generated"
    assert recovered.run is not None and recovered.run.attempt == 2


def test_running_run_keeps_lease_and_rejects_second_worker(tmp_path: Path) -> None:
    fixture = _fixture(tmp_path=tmp_path)
    competing = _Fixture(
        store=fixture.store,
        clock=fixture.clock,
        enabled=True,
        authorization_denial=None,
        runtime_failure=None,
        worker_id="worker-2",
    )
    observed: list[str] = []
    original_check = fixture.check

    def delayed_readiness(request):
        fixture.clock.value += timedelta(seconds=50)
        return original_check(request)

    def generate_while_competing(**_kwargs) -> ScheduledReportGenerationResultV1:
        fixture.clock.value += timedelta(seconds=20)
        duplicate = competing.coordinator.advance(
            schedule_id="schedule-1",
            nominal_period=_period(date(2026, 9, 7)),
        )
        observed.append(duplicate.status)
        return ScheduledReportGenerationResultV1(
            report_snapshot_ref=_ref("report-v4-1", REPORT_SNAPSHOT_V4_SCHEMA_VERSION),
            canonical_html_sha256="e" * 64,
        )

    fixture.check = delayed_readiness
    fixture.generate_scheduled = generate_while_competing
    fixture.readiness_statuses.append("ready")

    result = fixture.coordinator.advance(
        schedule_id="schedule-1",
        nominal_period=_period(date(2026, 9, 7)),
    )

    assert result.status == "generated"
    assert observed == ["lease_busy"]
    assert "readiness" not in competing.calls


def test_running_lease_heartbeat_blocks_second_worker_after_original_expiry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _fixture(tmp_path=tmp_path)
    fixture.coordinator = ReportScheduleCoordinator(
        enabled=True,
        store=fixture.store,
        authorization=fixture,
        routing=fixture,
        readiness=fixture,
        runtime=fixture,
        delivery=fixture,
        status_notices=fixture,
        worker_id="worker-1",
        clock=fixture.clock,
        lease_seconds=2,
        lease_heartbeat_seconds=0.01,
    )
    competing = _Fixture(
        store=fixture.store,
        clock=fixture.clock,
        enabled=True,
        authorization_denial=None,
        runtime_failure=None,
        worker_id="worker-2",
    )
    observed = []
    committed = Condition()
    last_committed_now = NOW
    renew_lease = fixture.store.renew_run_lease

    def observe_renewal(**kwargs):
        nonlocal last_committed_now
        renew_lease(**kwargs)
        with committed:
            last_committed_now = max(last_committed_now, kwargs["now"])
            committed.notify_all()

    monkeypatch.setattr(fixture.store, "renew_run_lease", observe_renewal)

    def blocked_runtime(**_kwargs):
        for _ in range(3):
            with committed:
                fixture.clock.value += timedelta(seconds=1.5)
                target_now = fixture.clock.value
                assert committed.wait_for(lambda: last_committed_now >= target_now, timeout=2)
            observed.append(
                competing.coordinator.advance(
                    schedule_id="schedule-1",
                    nominal_period=_period(date(2026, 9, 7)),
                ).status
            )
        return ScheduledReportGenerationResultV1(
            report_snapshot_ref=_ref("report-v4-1", REPORT_SNAPSHOT_V4_SCHEMA_VERSION),
            canonical_html_sha256="e" * 64,
        )

    fixture.generate_scheduled = blocked_runtime
    fixture.readiness_statuses.append("ready")
    result = fixture.coordinator.advance(
        schedule_id="schedule-1",
        nominal_period=_period(date(2026, 9, 7)),
    )
    assert result.status == "generated"
    assert observed == ["lease_busy", "lease_busy", "lease_busy"]


def test_running_cancel_signals_runtime_and_prevents_completion_or_delivery(
    tmp_path: Path,
) -> None:
    fixture = _fixture(tmp_path=tmp_path)
    fixture.coordinator = ReportScheduleCoordinator(
        enabled=True,
        store=fixture.store,
        authorization=fixture,
        routing=fixture,
        readiness=fixture,
        runtime=fixture,
        delivery=fixture,
        status_notices=fixture,
        worker_id="worker-1",
        clock=fixture.clock,
        lease_seconds=2,
        lease_heartbeat_seconds=0.01,
    )
    started = Event()
    result_holder = []

    def blocked_runtime(**kwargs):
        started.set()
        cancellation = kwargs["cancellation"]
        assert cancellation.register_cancel_callback(lambda: None)
        while not cancellation.is_cancelled:
            wall_time.sleep(0.005)
        return ScheduledReportGenerationResultV1(
            report_snapshot_ref=_ref("report-v4-cancelled", REPORT_SNAPSHOT_V4_SCHEMA_VERSION),
            canonical_html_sha256="e" * 64,
        )

    fixture.generate_scheduled = blocked_runtime
    fixture.readiness_statuses.append("ready")
    thread = Thread(
        target=lambda: result_holder.append(
            fixture.coordinator.advance(
                schedule_id="schedule-1",
                nominal_period=_period(date(2026, 9, 7)),
            )
        )
    )
    thread.start()
    assert started.wait(timeout=2)
    run = fixture.store.list_runs_for_schedule("schedule-1")[0]
    signalled = fixture.coordinator.cancel(run_id=run.run_id)
    assert signalled.status == "running"
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert result_holder[0].status == "cancelled"
    persisted = fixture.store.get_run(run.run_id)
    assert persisted is not None and persisted.status == "cancelled"
    assert "delivery" not in fixture.calls


def test_permission_loss_suspends_before_readiness_or_runtime(tmp_path: Path) -> None:
    fixture = _fixture(tmp_path=tmp_path, authorization_denial="OWNER_INACTIVE")

    result = fixture.coordinator.advance(
        schedule_id="schedule-1",
        nominal_period=_period(date(2026, 9, 7)),
    )

    assert result.status == "suspended"
    assert result.reason_code == "OWNER_INACTIVE"
    assert fixture.calls == ["authorize"]
    suspended = fixture.store.get_schedule("schedule-1")
    assert suspended is not None and suspended.status == "suspended"


def test_deadline_retry_runtime_failure_cancellation_and_latest_only(
    tmp_path: Path,
) -> None:
    retry_fixture = _fixture(tmp_path=tmp_path / "retry", max_attempts=1)
    retry_fixture.readiness_statuses.append("not_ready")
    delayed = retry_fixture.coordinator.advance(
        schedule_id="schedule-1",
        nominal_period=_period(date(2026, 9, 7)),
    )
    assert delayed.status == "delayed"
    assert delayed.reason_code == "DATA_READINESS_ATTEMPTS_EXHAUSTED"

    failure_fixture = _fixture(
        tmp_path=tmp_path / "failure",
        runtime_failure="CORE_EVIDENCE_MISSING",
    )
    failure_fixture.clock.value = NOW + timedelta(days=1)
    failure_fixture.readiness_statuses.append("ready")
    failed = failure_fixture.coordinator.advance_latest(schedule_id="schedule-1")
    assert failed.status == "failed"
    assert failed.reason_code == "CORE_EVIDENCE_MISSING"
    assert failure_fixture.routed_periods == [_period(date(2026, 9, 8))]

    waiting_fixture = _fixture(tmp_path=tmp_path / "cancel", max_attempts=2)
    waiting_fixture.readiness_statuses.append("not_ready")
    waiting = waiting_fixture.coordinator.advance(
        schedule_id="schedule-1",
        nominal_period=_period(date(2026, 9, 7)),
    )
    assert waiting.run is not None
    cancelled = waiting_fixture.coordinator.cancel(run_id=waiting.run.run_id)
    assert cancelled.status == "cancelled"


def test_readiness_provider_exception_is_persisted_and_bounded(tmp_path: Path) -> None:
    fixture = _fixture(tmp_path=tmp_path, max_attempts=2)
    fixture.readiness_statuses.extend(("error", "error"))

    waiting = fixture.coordinator.advance(
        schedule_id="schedule-1",
        nominal_period=_period(date(2026, 9, 7)),
    )
    assert waiting.status == "waiting_for_data"
    assert waiting.run is not None and waiting.run.attempt == 1
    assert fixture.store.get_run(waiting.run.run_id) == waiting.run

    fixture.clock.value += timedelta(seconds=60)
    failed = fixture.coordinator.advance(
        schedule_id="schedule-1",
        nominal_period=_period(date(2026, 9, 7)),
    )
    assert failed.status == "failed"
    assert failed.reason_code == "DATA_READINESS_PROVIDER_FAILED"
    assert failed.run is not None and failed.run.attempt == 2
    assert fixture.store.get_run(failed.run.run_id) == failed.run


def test_due_scan_waits_for_server_time_and_recovers_persisted_run(
    tmp_path: Path,
) -> None:
    fixture = _fixture(tmp_path=tmp_path, max_attempts=3)
    fixture.clock.value = NOW + timedelta(hours=21, minutes=59)

    before_due = fixture.coordinator.advance_due(organization_id="org-1")

    assert len(before_due) == 1
    assert before_due[0].reason_code == "NO_DUE_NOMINAL_PERIOD"
    assert fixture.store.list_runs_for_schedule("schedule-1") == ()

    fixture.clock.value = NOW + timedelta(hours=22)
    fixture.readiness_statuses.append("not_ready")
    waiting = fixture.coordinator.advance_due(organization_id="org-1")
    assert waiting[0].status == "waiting_for_data"
    assert waiting[0].run is not None
    assert waiting[0].run.nominal_period == _period(date(2026, 9, 8))

    restarted = _Fixture(
        store=fixture.store,
        clock=fixture.clock,
        enabled=True,
        authorization_denial=None,
        runtime_failure=None,
    )
    restarted.clock.value += timedelta(seconds=60)
    restarted.readiness_statuses.append("ready")

    recovered = restarted.coordinator.advance_due(organization_id="org-1")

    assert recovered[0].status == "generated"
    assert recovered[0].run is not None and recovered[0].run.attempt == 2
    assert restarted.routed_periods == [_period(date(2026, 9, 8))]


class _Clock:
    def __init__(self) -> None:
        self.value = NOW

    def __call__(self) -> datetime:
        return self.value


class _Fixture:
    def __init__(
        self,
        *,
        store: SqliteReportScheduleStore,
        clock: _Clock,
        enabled: bool,
        authorization_denial: str | None,
        runtime_failure: str | None,
        worker_id: str = "worker-1",
    ) -> None:
        self.store = store
        self.clock = clock
        self.calls: list[str] = []
        self.readiness_statuses: deque[str] = deque()
        self.routed_periods: list[ReportingPeriodRequestV1] = []
        self.status_notices: list[tuple[str, str]] = []
        self.authorization_denial = authorization_denial
        self.runtime_failure = runtime_failure
        self.coordinator = ReportScheduleCoordinator(
            enabled=enabled,
            store=store,
            authorization=self,
            routing=self,
            readiness=self,
            runtime=self,
            delivery=self,
            status_notices=self,
            worker_id=worker_id,
            clock=clock,
        )

    def resolve(self, **kwargs) -> ScheduledReportAuthorizationV1:
        self.calls.append("authorize")
        if self.authorization_denial:
            raise ScheduledReportAuthorizationDenied(self.authorization_denial)
        schedule = kwargs["schedule"]
        return ScheduledReportAuthorizationV1(
            capability_keys=frozenset({"report.generate"}),
            scope_grant=_grant(schedule.owner_actor_id, now=self.clock.value),
            data_binding=_binding(),
            effective_settings=EffectiveReportSettingsV4(
                locale="zh-CN", timezone="Asia/Shanghai", currency="CNY"
            ),
        )

    def check(self, request):
        self.calls.append("readiness")
        status = self.readiness_statuses.popleft()
        if status == "error":
            raise RuntimeError("readiness provider unavailable")
        if status == "ready":
            return ReportDataReadinessDecisionV1(
                status="ready",
                binding=request.binding,
                checked_at=self.clock.value,
                data_as_of=self.clock.value,
            )
        return ReportDataReadinessDecisionV1(
            status="not_ready",
            binding=request.binding,
            checked_at=self.clock.value,
            reason_code="SOURCE_NOT_READY",
        )

    def validate_and_bind(self, **kwargs) -> ScheduledReportRoutingResultV1:
        self.calls.append("routing")
        period = kwargs["nominal_period"]
        definition = kwargs["definition"]
        self.routed_periods.append(period)
        request_id = f"scheduled:{period.period_start.isoformat()}"
        request = StandardReportRequestV1(
            report_family_id=definition.report_family_id,
            main_period=period,
            period_mode="completed",
            timezone="Asia/Shanghai",
            locale="zh-CN",
            report_profile_ref=definition.report_profile_ref,
        )
        return ScheduledReportRoutingResultV1(
            report_request_plan=ReportRequestPlanV1(
                report_request_plan_id=f"report-plan:{period.period_start.isoformat()}",
                request_id=request_id,
                trace_id=request_id,
                query_envelope_ref=_ref(
                    request_id,
                    QUERY_ENVELOPE_SCHEMA_VERSION,
                ),
                route_plan_ref=_ref(
                    f"route:{period.period_start.isoformat()}",
                    ROUTE_PLAN_SCHEMA_VERSION,
                ),
                report_goal_id="report-goal-1",
                request=request,
            ),
            runtime_input={"existing_five_layer": True},
        )

    def generate_scheduled(self, **_kwargs) -> ScheduledReportGenerationResultV1:
        self.calls.append("five_layer")
        if self.runtime_failure:
            raise ScheduledReportRuntimeFailed(self.runtime_failure)
        return ScheduledReportGenerationResultV1(
            report_snapshot_ref=_ref("report-v4-1", REPORT_SNAPSHOT_V4_SCHEMA_VERSION),
            canonical_html_sha256="e" * 64,
        )

    def deliver_generated(self, **_kwargs) -> object:
        self.calls.append("delivery")
        return object()

    def notify_status(self, **kwargs) -> object:
        self.status_notices.append((kwargs["status"], kwargs["reason_code"]))
        return object()


def _fixture(
    *,
    tmp_path: Path | None = None,
    enabled: bool = True,
    max_attempts: int = 2,
    authorization_denial: str | None = None,
    runtime_failure: str | None = None,
) -> _Fixture:
    if tmp_path is None:
        engine = make_engine("sqlite:///:memory:")
    else:
        tmp_path.mkdir(parents=True, exist_ok=True)
        engine = make_engine(f"sqlite:///{tmp_path / 'schedule.db'}")
    init_db(engine)
    store = SqliteReportScheduleStore(make_session_factory(engine))
    definition = _definition()
    recipients = _recipients()
    schedule = _schedule(
        definition=definition,
        recipients=recipients,
        max_attempts=max_attempts,
    )
    store.save_definition(definition, expected_previous_revision=0)
    store.save_recipient_revision(recipients, expected_previous_revision=0)
    store.save_schedule(schedule, expected_previous_revision=0)
    return _Fixture(
        store=store,
        clock=_Clock(),
        enabled=enabled,
        authorization_denial=authorization_denial,
        runtime_failure=runtime_failure,
    )


def _ref(artifact_id: str, schema: str) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=schema,
        revision=1,
        artifact_hash="a" * 64,
    )


def _definition() -> StandardReportDefinitionV1:
    return StandardReportDefinitionV1(
        definition_id="definition-1",
        organization_id="org-1",
        display_name="销售日报",
        report_family_id="sales_standard_v1",
        report_profile_ref=_ref("profile-1", REPORT_PROFILE_V1_SCHEMA_VERSION),
        template_ref=_ref("template-1", REPORT_TEMPLATE_V1_SCHEMA_VERSION),
        status="published",
        locale="zh-CN",
        timezone="Asia/Shanghai",
        currency="CNY",
        created_by_actor_id="owner-1",
        created_at=NOW,
        published_at=NOW,
    )


def _recipients() -> ReportRecipientRevisionV1:
    return ReportRecipientRevisionV1(
        recipient_revision_id="recipients-1",
        organization_id="org-1",
        recipient_actor_ids=("recipient-1",),
        created_by_actor_id="owner-1",
        created_at=NOW,
    )


def _schedule(
    *,
    definition: StandardReportDefinitionV1,
    recipients: ReportRecipientRevisionV1,
    max_attempts: int,
) -> ReportScheduleV1:
    definition_ref = definition.to_ref()
    template_ref = definition.template_ref
    confirmation = ReportScheduleConfirmationV1(
        confirmation_id="confirmation-1",
        definition_ref=definition_ref,
        template_ref=template_ref,
        preview_report_snapshot_ref=_ref("preview-v4", REPORT_SNAPSHOT_V4_SCHEMA_VERSION),
        confirmed_by_actor_id="owner-1",
        confirmed_at=NOW,
    )
    return ReportScheduleV1(
        schedule_id="schedule-1",
        organization_id="org-1",
        owner_actor_id="owner-1",
        definition_ref=definition_ref,
        template_ref=template_ref,
        recipient_revision_ref=recipients.to_ref(),
        timezone="Asia/Shanghai",
        recurrence=ReportRecurrenceV1(frequency="daily", local_time=time(hour=8)),
        readiness_deadline_minutes=120,
        retry_policy=ReportRetryPolicyV1(
            max_attempts=max_attempts,
            retry_delay_seconds=60,
        ),
        status="active",
        activation_confirmation=confirmation,
        created_at=NOW,
    )


def _period(day: date) -> ReportingPeriodRequestV1:
    return ReportingPeriodRequestV1(
        period_type="day",
        period_start=day,
        period_end=day,
    )


def _binding() -> ReportDataBindingV1:
    profile_ref = _ref("profile-v1", "single-source-data-profile.v1")
    return ReportDataBindingV1(
        organization_id="org-1",
        department_ids=("department-1",),
        source_id="oracle-sales",
        source_binding_version="binding-v1",
        data_profile_version="profile-v1",
        release_id="release-v1",
        authorization_revision=7,
        data_profile_ref=profile_ref,
        source_binding_ref=_ref(
            "source-binding-v1",
            "sales-logistics-source-binding.v2",
        ),
        release_ref=RuntimeLineageRefV1.build(
            release_id="release-v1",
            runtime_data_profile_refs=(profile_ref,),
            capability_registry_version="capabilities-v1",
            source_binding_versions=("binding-v1",),
            policy_snapshot_version="policy-v1",
        ),
    )


def _grant(owner_actor_id: str, *, now: datetime = NOW) -> AuthorizedScopeGrant:
    return AuthorizedScopeGrant(
        grant_id="grant-1",
        request_id="scheduled-request-1",
        trace_id="scheduled-request-1",
        actor_id=owner_actor_id,
        role="analyst",
        authorization_mode="enforce",
        authorization_revision=7,
        workspace="business",
        capability_registry_version="capabilities-v1",
        data_profile_version="profile-v1",
        source_binding_version="binding-v1",
        requested_goal_types=("delivery.report_request",),
        authorized_goal_types=("delivery.report_request",),
        authorized_capability_ids=("sales_order_count",),
        authorized_source_ids=("oracle-sales",),
        authorized_entity_ids=("organization:org-1",),
        row_policy_refs=("row-policy-1",),
        field_policy_refs=("field-policy-1",),
        scope_outcome="full",
        issued_at=now,
        expires_at=now + timedelta(hours=1),
    )
