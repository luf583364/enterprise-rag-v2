"""Durable schedule trigger into the existing governed five-layer report runtime."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import asyncio
import re
from threading import Event, Lock, Thread
from typing import Callable, Literal, Protocol

from app.application.reporting.report_data_readiness import (
    ReportDataBindingV1,
    ReportDataReadinessPort,
    ReportDataReadinessRequestV1,
    validate_readiness_decision,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.reporting.definition_v1 import StandardReportDefinitionV1
from app.domain.reporting.schedule_v1 import (
    ReportRecipientRevisionV1,
    ReportRunV1,
    ReportScheduleV1,
    latest_due_completed_period,
)
from app.domain.reporting.request_plan_v1 import (
    ReportRequestPlanV1,
    ReportingPeriodRequestV1,
    StandardReportRequestV1,
)
from app.domain.reporting.snapshot_v4 import (
    REPORT_SNAPSHOT_V4_SCHEMA_VERSION,
    EffectiveReportSettingsV4,
)
from app.infrastructure.persistence.sqlite_report_schedule_store import (
    ConcurrentReportRevisionError,
    ReportRunLeaseUnavailable,
    SqliteReportScheduleStore,
)


class ScheduledReportAuthorizationDenied(RuntimeError):
    def __init__(self, reason_code: str) -> None:
        super().__init__(reason_code)
        self.reason_code = reason_code


class ScheduledReportRoutingRejected(RuntimeError):
    def __init__(self, reason_code: str) -> None:
        super().__init__(reason_code)
        self.reason_code = reason_code


class ScheduledReportRuntimeFailed(RuntimeError):
    def __init__(self, reason_code: str) -> None:
        super().__init__(reason_code)
        self.reason_code = reason_code


class ScheduledReportRuntimeCancelled(ScheduledReportRuntimeFailed):
    """The orchestrator-owned cancellation token stopped scheduled generation."""


@dataclass(frozen=True, slots=True)
class ScheduledReportAuthorizationV1:
    """Exact authorization result returned by the authorization boundary."""

    capability_keys: frozenset[str]
    scope_grant: AuthorizedScopeGrant
    data_binding: ReportDataBindingV1
    effective_settings: EffectiveReportSettingsV4


@dataclass(frozen=True, slots=True)
class ScheduledReportRoutingResultV1:
    """Query Routing-owned binding plus opaque input for the existing coordinator."""

    report_request_plan: ReportRequestPlanV1
    runtime_input: object


@dataclass(frozen=True, slots=True)
class ScheduledReportGenerationResultV1:
    report_snapshot_ref: VersionedArtifactRefV1
    canonical_html_sha256: str

    def __post_init__(self) -> None:
        if self.report_snapshot_ref.artifact_schema_version != REPORT_SNAPSHOT_V4_SCHEMA_VERSION:
            raise ValueError("scheduled generation must return a V4 snapshot")
        if re.fullmatch(r"[0-9a-f]{64}", self.canonical_html_sha256) is None:
            raise ValueError("scheduled generation requires durable canonical HTML")


class ScheduledReportAuthorizationPort(Protocol):
    def resolve(
        self,
        *,
        schedule: ReportScheduleV1,
        definition: StandardReportDefinitionV1,
        recipients: ReportRecipientRevisionV1,
        nominal_period: ReportingPeriodRequestV1,
        now: datetime,
    ) -> ScheduledReportAuthorizationV1: ...


class ScheduledReportRoutingPort(Protocol):
    def validate_and_bind(
        self,
        *,
        schedule: ReportScheduleV1,
        definition: StandardReportDefinitionV1,
        nominal_period: ReportingPeriodRequestV1,
        authorization: ScheduledReportAuthorizationV1,
        now: datetime,
    ) -> ScheduledReportRoutingResultV1: ...


class GovernedReportFiveLayerPort(Protocol):
    def generate_scheduled(
        self,
        *,
        routing: ScheduledReportRoutingResultV1,
        authorization: ScheduledReportAuthorizationV1,
        data_as_of: datetime,
        run_id: str,
        cancellation: ExecutionCancellation,
    ) -> ScheduledReportGenerationResultV1: ...


class ScheduledReportDeliveryPort(Protocol):
    """Project one durable generated run into idempotent recipient deliveries."""

    def deliver_generated(
        self,
        *,
        run_id: str,
        delivered_at: datetime,
    ) -> object: ...


class ScheduledReportStatusNoticePort(Protocol):
    """Emit one idempotent operational notice for a non-delivery outcome."""

    def notify_status(
        self,
        *,
        schedule: ReportScheduleV1,
        run: ReportRunV1 | None,
        status: Literal["delayed", "failed", "cancelled", "suspended"],
        reason_code: str,
        occurred_at: datetime,
    ) -> object: ...


class RevalidatedScheduledReportAuthorizationAdapter:
    """Concrete boundary that requires a current authorization re-resolution."""

    def __init__(
        self,
        resolver: Callable[..., ScheduledReportAuthorizationV1],
    ) -> None:
        self._resolver = resolver

    def resolve(self, **kwargs) -> ScheduledReportAuthorizationV1:
        value = self._resolver(**kwargs)
        if not isinstance(value, ScheduledReportAuthorizationV1):
            raise ScheduledReportAuthorizationDenied("SCHEDULE_AUTHORIZATION_UNAVAILABLE")
        return value


class DeterministicScheduledReportRoutingAdapter:
    """Bind a server-created, memory-free Query Routing input to one definition."""

    def __init__(self, runtime_input_factory: Callable[..., object]) -> None:
        self._runtime_input_factory = runtime_input_factory

    def validate_and_bind(
        self,
        *,
        schedule: ReportScheduleV1,
        definition: StandardReportDefinitionV1,
        nominal_period: ReportingPeriodRequestV1,
        authorization: ScheduledReportAuthorizationV1,
        now: datetime,
    ) -> ScheduledReportRoutingResultV1:
        runtime_input = self._runtime_input_factory(
            schedule=schedule,
            definition=definition,
            nominal_period=nominal_period,
            authorization=authorization,
            now=now,
        )
        from app.application.reporting.governed_standard_report_coordinator import (
            GovernedStandardReportRuntimeInput,
        )

        if not isinstance(runtime_input, GovernedStandardReportRuntimeInput):
            raise ScheduledReportRoutingRejected("SCHEDULED_QUERY_ROUTING_UNAVAILABLE")
        envelope = runtime_input.query_envelope
        route = runtime_input.route_plan
        expected_request_id = scheduled_report_request_id(
            schedule=schedule,
            definition=definition,
            nominal_period=nominal_period,
        )
        report_goals = tuple(
            goal for goal in route.goals if goal.goal_type == "delivery.report_request"
        )
        if (
            envelope.request_context.request_id != expected_request_id
            or envelope.request_context.trace_id != expected_request_id
            or route.request_ref.request_id != expected_request_id
            or route.request_ref.trace_id != expected_request_id
            or runtime_input.context_packet.envelope.request_id != expected_request_id
            or envelope.actor_context.actor_id != schedule.owner_actor_id
            or envelope.actor_context.authorization_revision
            != authorization.scope_grant.authorization_revision
            or route.disposition != "proceed"
            or route.delivery_intent.mode != "report"
            or len(report_goals) != 1
            or runtime_input.context_packet.selected_turns
            or runtime_input.context_packet.recent_window
            or runtime_input.context_packet.memory_summary
        ):
            raise ScheduledReportRoutingRejected("SCHEDULED_QUERY_ROUTING_REJECTED")
        request = StandardReportRequestV1(
            report_family_id=definition.report_family_id,
            main_period=nominal_period,
            period_mode="completed",
            timezone=authorization.effective_settings.timezone,
            locale=authorization.effective_settings.locale,
            report_profile_ref=definition.report_profile_ref,
        )
        payload = {
            "query_envelope_ref": _query_envelope_ref(envelope).model_dump(mode="json"),
            "route_plan_ref": _route_plan_ref(route).model_dump(mode="json"),
            "report_goal_id": report_goals[0].goal_id,
            "request": request.model_dump(mode="json"),
        }
        plan = ReportRequestPlanV1(
            report_request_plan_id=f"report-request-plan:{canonical_sha256(payload)[:32]}",
            request_id=envelope.request_context.request_id,
            trace_id=envelope.request_context.trace_id,
            query_envelope_ref=_query_envelope_ref(envelope),
            route_plan_ref=_route_plan_ref(route),
            report_goal_id=report_goals[0].goal_id,
            request=request,
        )
        return ScheduledReportRoutingResultV1(
            report_request_plan=plan,
            runtime_input=runtime_input,
        )


class SharedGovernedReportRuntimeAdapter:
    """Invoke the same asynchronous report-level coordinator from a sync worker."""

    def __init__(self, coordinator) -> None:
        self._coordinator = coordinator

    def generate_scheduled(
        self,
        *,
        routing: ScheduledReportRoutingResultV1,
        authorization: ScheduledReportAuthorizationV1,
        data_as_of: datetime,
        run_id: str | None = None,
        cancellation: ExecutionCancellation | None = None,
    ) -> ScheduledReportGenerationResultV1:
        del run_id
        cancellation_was_provided = cancellation is not None
        cancellation = cancellation or ExecutionCancellation()
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise ScheduledReportRuntimeFailed("SCHEDULE_WORKER_EVENT_LOOP_ACTIVE")
        try:
            kwargs = {
                "runtime_input": routing.runtime_input,
                "grant": authorization.scope_grant,
                "data_as_of": data_as_of,
                "report_request_plan": routing.report_request_plan,
            }
            if cancellation_was_provided:
                kwargs["cancellation"] = cancellation
            generated = asyncio.run(self._coordinator.generate(**kwargs))
        except ScheduledReportRuntimeFailed:
            raise
        except Exception as exc:
            if cancellation.is_cancelled:
                raise ScheduledReportRuntimeCancelled(
                    cancellation.reason_code or "RUN_CANCELLED"
                ) from exc
            raise ScheduledReportRuntimeFailed("SCHEDULED_REPORT_GENERATION_FAILED") from exc
        if cancellation.is_cancelled:
            raise ScheduledReportRuntimeCancelled(cancellation.reason_code or "RUN_CANCELLED")
        request = routing.report_request_plan.request
        snapshot = getattr(generated, "report_snapshot", None)
        if (
            not isinstance(request, StandardReportRequestV1)
            or snapshot is None
            or getattr(snapshot, "report_family", None) != request.report_family_id
            or getattr(snapshot, "report_profile_ref", None) != request.report_profile_ref
        ):
            raise ScheduledReportRuntimeFailed("SCHEDULED_REPORT_IDENTITY_MISMATCH")
        return ScheduledReportGenerationResultV1(
            report_snapshot_ref=snapshot.to_ref(),
            canonical_html_sha256=generated.canonical_html_sha256,
        )


def _query_envelope_ref(envelope) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=envelope.request_context.request_id,
        artifact_schema_version=envelope.schema_version,
        revision=1,
        artifact_hash=canonical_sha256(envelope),
    )


def _route_plan_ref(route) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=route.route_plan_id,
        artifact_schema_version=route.schema_version,
        revision=route.revision,
        artifact_hash=canonical_sha256(route),
    )


@dataclass(frozen=True, slots=True)
class ReportScheduleAdvanceResult:
    status: Literal[
        "flag_disabled",
        "inactive",
        "waiting_for_data",
        "generated",
        "delayed",
        "failed",
        "cancelled",
        "suspended",
        "lease_busy",
    ]
    reason_code: str
    run: ReportRunV1 | None = None


class ReportScheduleCoordinator:
    """Owns timing state only; all report work stays in the five-layer runtime."""

    def __init__(
        self,
        *,
        enabled: bool,
        store: SqliteReportScheduleStore,
        authorization: ScheduledReportAuthorizationPort,
        routing: ScheduledReportRoutingPort,
        readiness: ReportDataReadinessPort,
        runtime: GovernedReportFiveLayerPort,
        delivery: ScheduledReportDeliveryPort,
        status_notices: ScheduledReportStatusNoticePort,
        worker_id: str,
        clock: Callable[[], datetime] | None = None,
        lease_seconds: int = 60,
        lease_heartbeat_seconds: float | None = None,
    ) -> None:
        self._enabled = enabled
        self._store = store
        self._authorization = authorization
        self._routing = routing
        self._readiness = readiness
        self._runtime = runtime
        self._delivery = delivery
        self._status_notices = status_notices
        self._worker_id = worker_id
        self._clock = clock or (lambda: datetime.now(UTC))
        if lease_seconds <= 0:
            raise ValueError("report run lease duration must be positive")
        self._lease_seconds = lease_seconds
        heartbeat_seconds = (
            min(10.0, max(0.1, lease_seconds / 3))
            if lease_heartbeat_seconds is None
            else lease_heartbeat_seconds
        )
        if heartbeat_seconds <= 0 or heartbeat_seconds >= lease_seconds:
            raise ValueError("lease heartbeat must be positive and shorter than the lease")
        self._lease_heartbeat_seconds = heartbeat_seconds
        self._active_lock = Lock()
        self._active_cancellations: dict[str, ExecutionCancellation] = {}

    def advance_latest(
        self,
        *,
        schedule_id: str,
    ) -> ReportScheduleAdvanceResult:
        if not self._enabled:
            return ReportScheduleAdvanceResult(
                status="flag_disabled",
                reason_code="GOVERNED_REPORT_SCHEDULES_DISABLED",
            )
        now = _aware_now(self._clock())
        schedule = self._store.get_schedule(schedule_id)
        if schedule is None or schedule.status != "active":
            return ReportScheduleAdvanceResult(
                status="inactive",
                reason_code="REPORT_SCHEDULE_NOT_ACTIVE",
            )
        confirmation = schedule.activation_confirmation
        assert confirmation is not None
        nominal_period = latest_due_completed_period(
            recurrence=schedule.recurrence,
            timezone=schedule.timezone,
            now=now,
            effective_after=max(schedule.created_at, confirmation.confirmed_at),
        )
        if nominal_period is None:
            return ReportScheduleAdvanceResult(
                status="inactive",
                reason_code="NO_DUE_NOMINAL_PERIOD",
            )
        recoverable = tuple(
            run
            for run in self._store.list_runs_for_schedule(schedule.schedule_id)
            if run.schedule_ref == schedule.to_ref()
            and run.status in {"planned", "waiting_for_data", "running"}
            and run.nominal_period.period_type == nominal_period.period_type
            and run.nominal_period.period_end <= nominal_period.period_end
        )
        if recoverable:
            nominal_period = max(
                recoverable,
                key=lambda run: (
                    run.nominal_period.period_end,
                    run.nominal_period.period_start,
                ),
            ).nominal_period
        return self.advance(schedule_id=schedule_id, nominal_period=nominal_period)

    def advance_due(
        self,
        *,
        organization_id: str,
    ) -> tuple[ReportScheduleAdvanceResult, ...]:
        """Recover or create the latest due run for every active schedule."""

        if not self._enabled:
            return ()
        schedules = self._store.list_current_schedules(
            organization_id=organization_id,
            status="active",
        )
        return tuple(
            self.advance_latest(schedule_id=schedule.schedule_id) for schedule in schedules
        )

    def advance(
        self,
        *,
        schedule_id: str,
        nominal_period: ReportingPeriodRequestV1,
    ) -> ReportScheduleAdvanceResult:
        if not self._enabled:
            return ReportScheduleAdvanceResult(
                status="flag_disabled",
                reason_code="GOVERNED_REPORT_SCHEDULES_DISABLED",
            )
        now = _aware_now(self._clock())
        schedule = self._store.get_schedule(schedule_id)
        if schedule is None or schedule.status != "active":
            return ReportScheduleAdvanceResult(
                status="inactive",
                reason_code="REPORT_SCHEDULE_NOT_ACTIVE",
            )
        if nominal_period.period_end != nominal_period.natural_period_end:
            self._status_notices.notify_status(
                schedule=schedule,
                run=None,
                status="failed",
                reason_code="SCHEDULE_REQUIRES_COMPLETED_PERIOD",
                occurred_at=now,
            )
            return ReportScheduleAdvanceResult(
                status="failed",
                reason_code="SCHEDULE_REQUIRES_COMPLETED_PERIOD",
            )
        definition = self._store.get_definition(
            schedule.definition_ref.artifact_id,
            schedule.definition_ref.revision,
        )
        recipients = self._store.get_recipient_revision(
            schedule.recipient_revision_ref.artifact_id,
            schedule.recipient_revision_ref.revision,
        )
        latest_definition = self._store.get_latest_definition(schedule.definition_ref.artifact_id)
        if (
            definition is None
            or recipients is None
            or definition.to_ref() != schedule.definition_ref
            or recipients.to_ref() != schedule.recipient_revision_ref
            or not definition.is_schedulable
        ):
            return self._suspend(schedule, now, "SCHEDULE_GOVERNED_BINDING_INVALID")
        if latest_definition is not None and latest_definition.status == "retired":
            return self._suspend(schedule, now, "REPORT_DEFINITION_RETIRED")
        try:
            authorization = self._authorization.resolve(
                schedule=schedule,
                definition=definition,
                recipients=recipients,
                nominal_period=nominal_period,
                now=now,
            )
            _validate_authorization(schedule, authorization, now)
        except ScheduledReportAuthorizationDenied as exc:
            return self._suspend(schedule, now, exc.reason_code)
        except ValueError:
            return self._suspend(schedule, now, "SCHEDULE_AUTHORIZATION_INVALID")

        run_id = _run_id(schedule, nominal_period)
        run = self._store.get_run(run_id)
        if run is None:
            run = ReportRunV1(
                run_id=run_id,
                schedule_ref=schedule.to_ref(),
                definition_ref=schedule.definition_ref,
                recipient_revision_ref=schedule.recipient_revision_ref,
                organization_id=schedule.organization_id,
                owner_actor_id=schedule.owner_actor_id,
                nominal_period=nominal_period,
                effective_settings=authorization.effective_settings,
                readiness_deadline_at=now + timedelta(minutes=schedule.readiness_deadline_minutes),
                status="planned",
                planned_at=now,
            )
            try:
                self._store.create_run(run)
            except ConcurrentReportRevisionError:
                run = self._store.get_run(run_id)
                if run is None:  # pragma: no cover - defensive storage invariant
                    raise
        if run.status == "generated":
            self._delivery.deliver_generated(run_id=run.run_id, delivered_at=now)
            return ReportScheduleAdvanceResult(
                status="generated",
                reason_code=run.outcome_reason_code or "REPORT_ALREADY_GENERATED",
                run=run,
            )
        if run.status in {"delayed", "failed", "cancelled"}:
            self._status_notices.notify_status(
                schedule=schedule,
                run=run,
                status=run.status,
                reason_code=run.outcome_reason_code or "REPORT_RUN_TERMINAL",
                occurred_at=now,
            )
            return ReportScheduleAdvanceResult(
                status=run.status,
                reason_code=run.outcome_reason_code or "REPORT_RUN_TERMINAL",
                run=run,
            )
        next_check_at = run.planned_at + timedelta(
            seconds=run.attempt * schedule.retry_policy.retry_delay_seconds
        )
        if run.status == "waiting_for_data" and now < next_check_at:
            return ReportScheduleAdvanceResult(
                status="waiting_for_data",
                reason_code="DATA_READINESS_RETRY_NOT_DUE",
                run=run,
            )
        try:
            self._store.claim_run_lease(
                run_id=run.run_id,
                expected_row_version=run.revision,
                worker_id=self._worker_id,
                now=now,
                lease_expires_at=now + timedelta(seconds=self._lease_seconds),
            )
        except ReportRunLeaseUnavailable:
            return ReportScheduleAdvanceResult(
                status="lease_busy",
                reason_code="REPORT_RUN_LEASE_BUSY",
                run=run,
            )
        return self._advance_claimed(
            run=run,
            schedule=schedule,
            definition=definition,
            authorization=authorization,
            now=now,
        )

    def cancel(self, *, run_id: str, reason_code: str = "RUN_CANCELLED") -> ReportRunV1:
        now = _aware_now(self._clock())
        run = self._store.get_run(run_id)
        if run is None:
            raise KeyError(run_id)
        if run.status in {"generated", "delayed", "failed", "cancelled"}:
            return run
        with self._active_lock:
            active = self._active_cancellations.get(run_id)
        if run.status == "running" and active is not None:
            active.cancel(reason_code)
            return run
        self._store.claim_run_lease(
            run_id=run.run_id,
            expected_row_version=run.revision,
            worker_id=self._worker_id,
            now=now,
            lease_expires_at=now + timedelta(seconds=self._lease_seconds),
        )
        cancelled = _transition(
            run,
            status="cancelled",
            started_at=run.started_at or now,
            finished_at=now,
            outcome_reason_code=reason_code,
        )
        cancelled = self._store.replace_run(
            cancelled,
            expected_row_version=run.revision,
            worker_id=self._worker_id,
            updated_at=now,
        )
        schedule = self._store.get_schedule(
            run.schedule_ref.artifact_id,
            run.schedule_ref.revision,
        )
        if schedule is None:
            raise ValueError("cancelled report schedule revision is unavailable")
        self._status_notices.notify_status(
            schedule=schedule,
            run=cancelled,
            status="cancelled",
            reason_code=reason_code,
            occurred_at=now,
        )
        return cancelled

    def _advance_claimed(
        self,
        *,
        run: ReportRunV1,
        schedule: ReportScheduleV1,
        definition: StandardReportDefinitionV1,
        authorization: ScheduledReportAuthorizationV1,
        now: datetime,
    ) -> ReportScheduleAdvanceResult:
        if now >= run.readiness_deadline_at:
            return self._finish_unready(run, now, "DATA_READINESS_DEADLINE_EXCEEDED")
        attempt = run.attempt + 1
        request = ReportDataReadinessRequestV1(
            run_id=run.run_id,
            binding=authorization.data_binding,
            nominal_period=run.nominal_period,
            timezone=run.effective_settings.timezone,
            deadline_at=run.readiness_deadline_at,
            checked_at=now,
            attempt=attempt,
        )
        try:
            raw_decision = self._readiness.check(request)
        except Exception:
            return self._handle_readiness_provider_failure(
                run=run,
                schedule=schedule,
                now=now,
                attempt=attempt,
                reason_code="DATA_READINESS_PROVIDER_FAILED",
            )
        try:
            decision = validate_readiness_decision(request, raw_decision)
        except (TypeError, ValueError):
            return self._finish_failed_before_runtime(
                run,
                schedule,
                now,
                "DATA_READINESS_DECISION_INVALID",
                attempt=attempt,
            )
        if decision.status == "not_ready":
            if attempt >= schedule.retry_policy.max_attempts:
                return self._finish_unready(
                    run,
                    now,
                    "DATA_READINESS_ATTEMPTS_EXHAUSTED",
                    attempt=attempt,
                )
            waiting = _transition(run, status="waiting_for_data", attempt=attempt)
            waiting = self._store.replace_run(
                waiting,
                expected_row_version=run.revision,
                worker_id=self._worker_id,
                updated_at=now,
            )
            return ReportScheduleAdvanceResult(
                status="waiting_for_data",
                reason_code=decision.reason_code or "DATA_NOT_READY",
                run=waiting,
            )
        if decision.status == "failed":
            failed = _transition(
                run,
                status="failed",
                attempt=attempt,
                started_at=run.started_at or now,
                finished_at=now,
                outcome_reason_code=decision.reason_code or "DATA_READINESS_FAILED",
            )
            failed = self._store.replace_run(
                failed,
                expected_row_version=run.revision,
                worker_id=self._worker_id,
                updated_at=now,
            )
            self._status_notices.notify_status(
                schedule=schedule,
                run=failed,
                status="failed",
                reason_code=failed.outcome_reason_code or "DATA_READINESS_FAILED",
                occurred_at=now,
            )
            return ReportScheduleAdvanceResult(
                status="failed",
                reason_code=failed.outcome_reason_code or "DATA_READINESS_FAILED",
                run=failed,
            )

        running = _transition(
            run,
            status="running",
            attempt=attempt,
            started_at=run.started_at or now,
        )
        running = self._store.replace_run(
            running,
            expected_row_version=run.revision,
            worker_id=self._worker_id,
            updated_at=now,
        )
        runtime_started_at = _aware_now(self._clock())
        try:
            self._store.renew_run_lease(
                run_id=running.run_id,
                expected_row_version=running.revision,
                worker_id=self._worker_id,
                now=runtime_started_at,
                lease_expires_at=runtime_started_at + timedelta(seconds=self._lease_seconds),
            )
        except ReportRunLeaseUnavailable:
            return ReportScheduleAdvanceResult(
                status="lease_busy",
                reason_code="REPORT_RUN_LEASE_BUSY",
                run=running,
            )
        cancellation = ExecutionCancellation()
        with self._active_lock:
            if running.run_id in self._active_cancellations:
                return ReportScheduleAdvanceResult(
                    status="lease_busy",
                    reason_code="REPORT_RUN_LEASE_BUSY",
                    run=running,
                )
            self._active_cancellations[running.run_id] = cancellation
        heartbeat = _RunLeaseHeartbeat(
            store=self._store,
            run=running,
            worker_id=self._worker_id,
            clock=self._clock,
            lease_seconds=self._lease_seconds,
            interval_seconds=self._lease_heartbeat_seconds,
            cancellation=cancellation,
        )
        heartbeat.start()
        generated: ScheduledReportGenerationResultV1 | None = None
        failure_reason: str | None = None
        cancellation_reason: str | None = None
        try:
            routing = self._routing.validate_and_bind(
                schedule=schedule,
                definition=definition,
                nominal_period=run.nominal_period,
                authorization=authorization,
                now=now,
            )
            _validate_routing(run, definition, routing)
            generated = self._runtime.generate_scheduled(
                routing=routing,
                authorization=authorization,
                data_as_of=decision.data_as_of,
                run_id=running.run_id,
                cancellation=cancellation,
            )
            if cancellation.is_cancelled:
                cancellation_reason = cancellation.reason_code or "RUN_CANCELLED"
        except ScheduledReportRuntimeCancelled as exc:
            cancellation_reason = exc.reason_code
        except (ScheduledReportRoutingRejected, ScheduledReportRuntimeFailed) as exc:
            failure_reason = exc.reason_code
        except ValueError:
            failure_reason = "SCHEDULED_REPORT_CLOSURE_INVALID"
        finally:
            heartbeat.stop()
            with self._active_lock:
                self._active_cancellations.pop(running.run_id, None)
        if heartbeat.failure_reason is not None:
            failure_reason = heartbeat.failure_reason
        if cancellation.is_cancelled:
            cancellation_reason = cancellation.reason_code or cancellation_reason or "RUN_CANCELLED"
        if cancellation_reason is not None:
            return self._finish_cancelled_running(
                running,
                _aware_now(self._clock()),
                cancellation_reason,
            )
        if failure_reason is not None:
            return self._finish_failed_running(
                running,
                _aware_now(self._clock()),
                failure_reason,
            )
        if generated is None:  # pragma: no cover - defensive runtime invariant
            return self._finish_failed_running(
                running,
                _aware_now(self._clock()),
                "SCHEDULED_REPORT_GENERATION_MISSING",
            )
        finished_at = _aware_now(self._clock())
        complete = _transition(
            running,
            status="generated",
            finished_at=finished_at,
            report_snapshot_ref=generated.report_snapshot_ref,
        )
        complete = self._store.replace_run(
            complete,
            expected_row_version=running.revision,
            worker_id=self._worker_id,
            updated_at=finished_at,
        )
        self._delivery.deliver_generated(run_id=complete.run_id, delivered_at=finished_at)
        return ReportScheduleAdvanceResult(
            status="generated",
            reason_code="REPORT_GENERATED",
            run=complete,
        )

    def _finish_cancelled_running(
        self, run: ReportRunV1, now: datetime, reason_code: str
    ) -> ReportScheduleAdvanceResult:
        cancelled = _transition(
            run,
            status="cancelled",
            finished_at=now,
            outcome_reason_code=reason_code,
        )
        cancelled = self._store.replace_run(
            cancelled,
            expected_row_version=run.revision,
            worker_id=self._worker_id,
            updated_at=now,
        )
        schedule = self._store.get_schedule(
            run.schedule_ref.artifact_id,
            run.schedule_ref.revision,
        )
        if schedule is None:
            raise ValueError("cancelled report schedule revision is unavailable")
        self._status_notices.notify_status(
            schedule=schedule,
            run=cancelled,
            status="cancelled",
            reason_code=reason_code,
            occurred_at=now,
        )
        return ReportScheduleAdvanceResult(
            status="cancelled",
            reason_code=reason_code,
            run=cancelled,
        )

    def _finish_unready(
        self,
        run: ReportRunV1,
        now: datetime,
        reason_code: str,
        *,
        attempt: int | None = None,
    ) -> ReportScheduleAdvanceResult:
        delayed = _transition(
            run,
            status="delayed",
            attempt=run.attempt if attempt is None else attempt,
            finished_at=now,
            outcome_reason_code=reason_code,
        )
        delayed = self._store.replace_run(
            delayed,
            expected_row_version=run.revision,
            worker_id=self._worker_id,
            updated_at=now,
        )
        schedule = self._store.get_schedule(run.schedule_ref.artifact_id, run.schedule_ref.revision)
        if schedule is None:
            raise ValueError("delayed report schedule revision is unavailable")
        self._status_notices.notify_status(
            schedule=schedule,
            run=delayed,
            status="delayed",
            reason_code=reason_code,
            occurred_at=now,
        )
        return ReportScheduleAdvanceResult(
            status="delayed",
            reason_code=reason_code,
            run=delayed,
        )

    def _finish_failed_running(
        self, run: ReportRunV1, now: datetime, reason_code: str
    ) -> ReportScheduleAdvanceResult:
        failed = _transition(
            run,
            status="failed",
            finished_at=now,
            outcome_reason_code=reason_code,
        )
        failed = self._store.replace_run(
            failed,
            expected_row_version=run.revision,
            worker_id=self._worker_id,
            updated_at=now,
        )
        schedule = self._store.get_schedule(run.schedule_ref.artifact_id, run.schedule_ref.revision)
        if schedule is None:
            raise ValueError("failed report schedule revision is unavailable")
        self._status_notices.notify_status(
            schedule=schedule,
            run=failed,
            status="failed",
            reason_code=reason_code,
            occurred_at=now,
        )
        return ReportScheduleAdvanceResult(
            status="failed",
            reason_code=reason_code,
            run=failed,
        )

    def _handle_readiness_provider_failure(
        self,
        *,
        run: ReportRunV1,
        schedule: ReportScheduleV1,
        now: datetime,
        attempt: int,
        reason_code: str,
    ) -> ReportScheduleAdvanceResult:
        if attempt >= schedule.retry_policy.max_attempts:
            return self._finish_failed_before_runtime(
                run,
                schedule,
                now,
                reason_code,
                attempt=attempt,
            )
        waiting = _transition(run, status="waiting_for_data", attempt=attempt)
        waiting = self._store.replace_run(
            waiting,
            expected_row_version=run.revision,
            worker_id=self._worker_id,
            updated_at=now,
        )
        return ReportScheduleAdvanceResult(
            status="waiting_for_data",
            reason_code=reason_code,
            run=waiting,
        )

    def _finish_failed_before_runtime(
        self,
        run: ReportRunV1,
        schedule: ReportScheduleV1,
        now: datetime,
        reason_code: str,
        *,
        attempt: int,
    ) -> ReportScheduleAdvanceResult:
        failed = _transition(
            run,
            status="failed",
            attempt=attempt,
            started_at=run.started_at or now,
            finished_at=now,
            outcome_reason_code=reason_code,
        )
        failed = self._store.replace_run(
            failed,
            expected_row_version=run.revision,
            worker_id=self._worker_id,
            updated_at=now,
        )
        self._status_notices.notify_status(
            schedule=schedule,
            run=failed,
            status="failed",
            reason_code=reason_code,
            occurred_at=now,
        )
        return ReportScheduleAdvanceResult(
            status="failed",
            reason_code=reason_code,
            run=failed,
        )

    def _suspend(
        self, schedule: ReportScheduleV1, now: datetime, reason_code: str
    ) -> ReportScheduleAdvanceResult:
        payload = schedule.model_dump(mode="json")
        payload.update(
            revision=schedule.revision + 1,
            status="suspended",
            suspension_reason_code=reason_code,
            supersedes=schedule.to_ref().model_dump(mode="json"),
            created_at=now.isoformat(),
        )
        suspended = ReportScheduleV1.model_validate(payload)
        try:
            self._store.save_schedule_with_audit(
                suspended,
                expected_previous_revision=schedule.revision,
                actor_id=schedule.owner_actor_id,
                audit_events=(("permission_loss_suspend", reason_code),),
                occurred_at=now,
            )
        except ConcurrentReportRevisionError:
            current = self._store.get_schedule(schedule.schedule_id)
            if current is None or current.status != "suspended":
                raise
            suspended = current
        self._status_notices.notify_status(
            schedule=suspended,
            run=None,
            status="suspended",
            reason_code=reason_code,
            occurred_at=now,
        )
        return ReportScheduleAdvanceResult(
            status="suspended",
            reason_code=reason_code,
        )


class _RunLeaseHeartbeat:
    """Renew one finite lease while the synchronous runtime call is active."""

    def __init__(
        self,
        *,
        store: SqliteReportScheduleStore,
        run: ReportRunV1,
        worker_id: str,
        clock: Callable[[], datetime],
        lease_seconds: int,
        interval_seconds: float,
        cancellation: ExecutionCancellation,
    ) -> None:
        self._store = store
        self._run = run
        self._worker_id = worker_id
        self._clock = clock
        self._lease_seconds = lease_seconds
        self._interval_seconds = interval_seconds
        self._cancellation = cancellation
        self._stop = Event()
        self._thread = Thread(
            target=self._run_loop,
            name=f"report-lease:{run.run_id[-24:]}",
            daemon=True,
        )
        self.failure_reason: str | None = None

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=max(1.0, self._interval_seconds * 2))
        if self._thread.is_alive():
            self.failure_reason = "REPORT_RUN_LEASE_HEARTBEAT_STOP_FAILED"

    def _run_loop(self) -> None:
        while not self._stop.wait(self._interval_seconds):
            now = _aware_now(self._clock())
            try:
                self._store.renew_run_lease(
                    run_id=self._run.run_id,
                    expected_row_version=self._run.revision,
                    worker_id=self._worker_id,
                    now=now,
                    lease_expires_at=now + timedelta(seconds=self._lease_seconds),
                )
            except Exception:
                self.failure_reason = "REPORT_RUN_LEASE_RENEWAL_FAILED"
                self._cancellation.cancel(self.failure_reason)
                return


def _validate_authorization(
    schedule: ReportScheduleV1,
    authorization: ScheduledReportAuthorizationV1,
    now: datetime,
) -> None:
    grant = authorization.scope_grant
    binding = authorization.data_binding
    if "report.generate" not in authorization.capability_keys:
        raise ScheduledReportAuthorizationDenied("REPORT_GENERATE_CAPABILITY_DENIED")
    if grant.scope_outcome not in {"full", "partial"}:
        raise ScheduledReportAuthorizationDenied("REPORT_SCOPE_DENIED")
    if not grant.issued_at <= now < grant.expires_at:
        raise ScheduledReportAuthorizationDenied("REPORT_SCOPE_EXPIRED")
    if grant.actor_id != schedule.owner_actor_id:
        raise ValueError("authorization actor differs from schedule owner")
    if binding.organization_id != schedule.organization_id:
        raise ValueError("authorization organization differs from schedule")
    if binding.authorization_revision != grant.authorization_revision:
        raise ValueError("data binding authorization revision differs from grant")
    if binding.source_id not in grant.authorized_source_ids:
        raise ScheduledReportAuthorizationDenied("REPORT_SOURCE_NOT_AUTHORIZED")
    if (
        binding.source_binding_version != grant.source_binding_version
        or binding.data_profile_version != grant.data_profile_version
    ):
        raise ValueError("data binding version differs from scope grant")


def _validate_routing(
    run: ReportRunV1,
    definition: StandardReportDefinitionV1,
    routing: ScheduledReportRoutingResultV1,
) -> None:
    request = routing.report_request_plan.request
    if not isinstance(request, StandardReportRequestV1):
        raise ValueError("scheduled reports require a standard request")
    if (
        request.period_mode != "completed"
        or request.main_period != run.nominal_period
        or request.report_family_id != definition.report_family_id
        or request.report_profile_ref != definition.report_profile_ref
        or request.timezone != run.effective_settings.timezone
        or request.locale != run.effective_settings.locale
    ):
        raise ValueError("scheduled Query Routing changed the frozen request")


def _run_id(
    schedule: ReportScheduleV1,
    nominal_period: ReportingPeriodRequestV1,
) -> str:
    digest = canonical_sha256(
        {
            "schedule_ref": schedule.to_ref().model_dump(mode="json"),
            "nominal_period": nominal_period.model_dump(mode="json"),
        }
    )
    return f"scheduled-run:{digest[:40]}"


def scheduled_report_request_id(
    *,
    schedule: ReportScheduleV1,
    definition: StandardReportDefinitionV1,
    nominal_period: ReportingPeriodRequestV1,
) -> str:
    digest = canonical_sha256(
        {
            "schedule_ref": schedule.to_ref().model_dump(mode="json"),
            "definition_ref": definition.to_ref().model_dump(mode="json"),
            "nominal_period": nominal_period.model_dump(mode="json"),
        }
    )
    return f"scheduled-report:{digest[:40]}"


def _transition(run: ReportRunV1, **updates: object) -> ReportRunV1:
    payload = run.model_dump(mode="json")
    payload.update(revision=run.revision + 1, **updates)
    return ReportRunV1.model_validate(payload)


def _aware_now(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("schedule coordinator clock must be timezone-aware")
    return value


__all__ = [
    "DeterministicScheduledReportRoutingAdapter",
    "GovernedReportFiveLayerPort",
    "RevalidatedScheduledReportAuthorizationAdapter",
    "ReportScheduleAdvanceResult",
    "ReportScheduleCoordinator",
    "ScheduledReportAuthorizationDenied",
    "ScheduledReportAuthorizationPort",
    "ScheduledReportAuthorizationV1",
    "ScheduledReportDeliveryPort",
    "ScheduledReportGenerationResultV1",
    "ScheduledReportRoutingPort",
    "ScheduledReportRoutingRejected",
    "ScheduledReportRoutingResultV1",
    "ScheduledReportRuntimeFailed",
    "ScheduledReportStatusNoticePort",
    "SharedGovernedReportRuntimeAdapter",
    "scheduled_report_request_id",
]
