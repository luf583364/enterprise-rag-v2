"""Delivery persistence helper; it never calls a source tool or Analysis."""

import hashlib
from dataclasses import dataclass
from time import monotonic
from typing import Callable, Protocol

from app.application.access.effective_capability_service import AuthorizationContext
from app.application.delivery.goal_report_html import render_goal_report_html
from app.domain.identity.models import UserStatus
from app.domain.reporting.goal_report_artifact import (
    GOAL_REPORT_MAX_BYTES,
    GoalReportArtifactRequestV1,
    GoalReportArtifactResultV1,
    GoalReportDependencyBlocked,
    GoalReportEvidenceRefused,
    GoalReportHtmlArtifactRefV1,
    GoalReportSnapshotV1,
)


class GoalReportArtifactDenied(PermissionError):
    pass


class GoalReportArtifactUnavailable(ValueError):
    pass


class GoalReportArtifactScopeCheckerV1(Protocol):
    def require_current_scope(
        self, *, actor: AuthorizationContext, snapshot: GoalReportSnapshotV1, action: str
    ) -> None: ...


@dataclass(frozen=True)
class GoalReportHtmlReadV1:
    snapshot: GoalReportSnapshotV1
    artifact: GoalReportHtmlArtifactRefV1
    canonical_html: bytes

    def __post_init__(self):
        if (
            self.artifact.report_snapshot_id != self.snapshot.report_snapshot_id
            or self.artifact.snapshot_content_hash != self.snapshot.content_hash
            or self.artifact.byte_size != len(self.canonical_html)
            or self.artifact.html_sha256 != hashlib.sha256(self.canonical_html).hexdigest()
        ):
            raise ValueError("GOAL_REPORT_ARTIFACT_INTEGRITY_FAILED")


class GoalReportArtifactServiceV1:
    def __init__(
        self,
        store,
        *,
        enabled: bool,
        scope_checker: GoalReportArtifactScopeCheckerV1 | None,
        clock,
        renderer=render_goal_report_html,
        max_duration_seconds: float = 10,
        audit_sink: Callable[
            [GoalReportArtifactRequestV1, GoalReportArtifactResultV1, AuthorizationContext], None
        ]
        | None = None,
    ):
        self._store, self._enabled, self._checker = store, enabled, scope_checker
        self._clock, self._renderer, self._duration = clock, renderer, max_duration_seconds
        self._audit_sink = audit_sink

    def _require(self, actor, snapshot, action):
        capability = (
            "report.generate"
            if action == "report.generate"
            else ("report.export" if action == "report.export" else "report.read")
        )
        if not self._enabled or self._checker is None or self._audit_sink is None:
            raise GoalReportArtifactUnavailable("GOAL_REPORT_ARTIFACT_UNAVAILABLE")
        if (
            actor.user_status is not UserStatus.ACTIVE
            or not actor.has_capability(capability)
            or actor.actor_id != snapshot.input.composite.grant.actor_id
        ):
            raise GoalReportArtifactDenied("GOAL_REPORT_CURRENT_SCOPE_DENIED")
        try:
            self._checker.require_current_scope(actor=actor, snapshot=snapshot, action=action)
        except Exception as exc:
            raise GoalReportArtifactDenied("GOAL_REPORT_CURRENT_SCOPE_DENIED") from exc

    def create(
        self,
        request: GoalReportArtifactRequestV1,
        actor: AuthorizationContext,
        *,
        remaining_duration_seconds: float = 10,
    ):
        if self._audit_sink is None:
            grant = request.composite.grant
            return GoalReportArtifactResultV1(
                request_id=grant.request_id,
                trace_id=grant.trace_id,
                report_goal_id=request.report_goal_id,
                outcome="unavailable",
                reason_code="GOAL_REPORT_AUDIT_UNAVAILABLE",
            )
        result = self._create(request, actor, remaining_duration_seconds=remaining_duration_seconds)
        try:
            self._audit_sink(request, result, actor)
        except Exception:
            return GoalReportArtifactResultV1(
                request_id=result.request_id,
                trace_id=result.trace_id,
                report_goal_id=result.report_goal_id,
                outcome="failed",
                reason_code="GOAL_REPORT_AUDIT_PERSISTENCE_UNAVAILABLE",
            )
        return result

    def _create(
        self,
        request: GoalReportArtifactRequestV1,
        actor: AuthorizationContext,
        *,
        remaining_duration_seconds: float,
    ):
        grant = request.composite.grant
        identity = dict(
            request_id=grant.request_id,
            trace_id=grant.trace_id,
            report_goal_id=request.report_goal_id,
        )

        def result(outcome, reason_code, artifact=None):
            return GoalReportArtifactResultV1(
                **identity, outcome=outcome, reason_code=reason_code, artifact=artifact
            )

        if not self._enabled or self._checker is None or self._audit_sink is None:
            return result("unavailable", "GOAL_REPORT_ARTIFACT_UNAVAILABLE")
        budget = min(self._duration, remaining_duration_seconds)
        if budget <= 0:
            return result("failed", "GOAL_REPORT_TIMEOUT")
        started = monotonic()
        try:
            snapshot = GoalReportSnapshotV1.freeze(request, frozen_at=self._clock())
            self._require(actor, snapshot, "report.generate")

            def before_commit():
                if monotonic() - started >= budget:
                    raise TimeoutError("GOAL_REPORT_TIMEOUT")
                deadline = min(filter(None, (grant.expires_at, grant.authorization_revalidate_at)))
                if not request.requested_at <= self._clock() < deadline:
                    raise GoalReportArtifactDenied("GOAL_REPORT_CURRENT_SCOPE_DENIED")
                self._require(actor, snapshot, "report.generate")

            existing = self._store.read_goal_report_html(
                snapshot.report_snapshot_id, actor_id=actor.actor_id
            )
            if existing is not None:
                if existing.snapshot.input != snapshot.input:
                    raise ValueError("GOAL_REPORT_IDENTITY_CONFLICT")
                before_commit()
                return result("ready", "GOAL_REPORT_HTML_READY", existing.artifact)
            html = self._renderer(snapshot)
            if not html or len(html) > GOAL_REPORT_MAX_BYTES:
                raise ValueError("GOAL_REPORT_HTML_SIZE_LIMIT")
            before_commit()
            stored = self._store.save_goal_report_html(snapshot, html, before_commit=before_commit)
            return result("ready", "GOAL_REPORT_HTML_READY", stored.artifact)
        except GoalReportDependencyBlocked:
            return result("blocked", "GOAL_REPORT_DEPENDENCIES_NOT_READY")
        except (GoalReportEvidenceRefused, GoalReportArtifactDenied):
            return result("refused", "GOAL_REPORT_CURRENT_SCOPE_OR_EVIDENCE_REFUSED")
        except TimeoutError:
            return result("failed", "GOAL_REPORT_TIMEOUT")
        except Exception:
            return result("failed", "GOAL_REPORT_ARTIFACT_FAILED")

    def read(
        self,
        report_snapshot_id: str,
        actor: AuthorizationContext,
        *,
        action="report.preview",
        format="html",
    ):
        if not self._enabled or self._checker is None or self._audit_sink is None:
            raise GoalReportArtifactUnavailable("GOAL_REPORT_ARTIFACT_UNAVAILABLE")
        if format != "html":
            raise GoalReportArtifactUnavailable("GOAL_REPORT_FORMAT_UNAVAILABLE")
        if action not in {"report.preview", "report.export", "report.read"}:
            raise GoalReportArtifactDenied("GOAL_REPORT_ACTION_UNSUPPORTED")
        stored = self._store.read_goal_report_html(report_snapshot_id, actor_id=actor.actor_id)
        if stored is None:
            raise KeyError(report_snapshot_id)
        self._require(actor, stored.snapshot, action)
        return stored
