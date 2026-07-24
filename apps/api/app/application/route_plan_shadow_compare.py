"""QR-10 safe comparison between legacy labels and semantic RoutePlans."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import datetime

from app.application.legacy_execution_intent_adapter import (
    LegacyExecutionIntentDenied,
    legacy_route_for_goal_types,
)
from app.domain.query_routing.comparison import (
    RouteComparisonStore,
    RoutePlanComparisonRecord,
)
from app.domain.query_routing.route_plan import RoutePlan


class RoutePlanShadowCompare:
    def __init__(
        self,
        store: RouteComparisonStore,
        *,
        clock: Callable[[], datetime],
    ) -> None:
        self._store = store
        self._clock = clock

    def compare(
        self,
        *,
        request_id: str,
        trace_id: str,
        release_id: str,
        legacy_route_label: str,
        plan: RoutePlan | None,
        legacy_latency_ms: int,
        new_latency_ms: int,
        failure_code: str | None = None,
    ) -> RoutePlanComparisonRecord:
        if plan is None:
            record = RoutePlanComparisonRecord(
                comparison_id=_comparison_id(request_id, "error"),
                request_id=request_id,
                trace_id=trace_id,
                release_id=release_id,
                legacy_route_label=legacy_route_label,
                new_disposition="error",
                goal_count=0,
                dependency_count=0,
                scope_outcome="unknown",
                model_source="unavailable",
                legacy_latency_ms=legacy_latency_ms,
                new_latency_ms=new_latency_ms,
                outcome="degraded",
                reason_codes=(failure_code or "ROUTE_PLAN_SHADOW_FAILED",),
                created_at=self._clock(),
            )
        else:
            fallback = (
                "DETERMINISTIC_GOAL_FALLBACK" in plan.policy_summary.authorization_reason_codes
            )
            comparison_failure = failure_code
            expected: str | None = None
            if comparison_failure is None:
                try:
                    expected = _evaluation_label(plan)
                except LegacyExecutionIntentDenied as exc:
                    comparison_failure = exc.code
            same = comparison_failure is None and expected == legacy_route_label
            record = RoutePlanComparisonRecord(
                comparison_id=_comparison_id(request_id, plan.route_plan_id),
                request_id=request_id,
                trace_id=trace_id,
                release_id=release_id,
                legacy_route_label=legacy_route_label,
                new_disposition=plan.disposition,
                goal_types=tuple(goal.goal_type for goal in plan.goals),
                goal_count=len(plan.goals),
                dependency_count=sum(len(goal.depends_on_goal_ids) for goal in plan.goals),
                missing_requirements=plan.policy_summary.missing_requirements,
                scope_outcome=plan.scope.scope_outcome,
                deterministic_conflict_codes=plan.policy_summary.candidate_conflicts,
                model_source="deterministic_fallback" if fallback else "model",
                legacy_latency_ms=legacy_latency_ms,
                new_latency_ms=new_latency_ms,
                outcome="match" if same else "mismatch",
                reason_codes=(
                    ("ROUTE_PLAN_MATCH",)
                    if same
                    else (comparison_failure or "ROUTE_PLAN_LEGACY_LABEL_DIFFERED",)
                ),
                created_at=self._clock(),
            )
        self._store.append(record)
        return record


def _evaluation_label(plan: RoutePlan) -> str:
    if plan.disposition != "proceed":
        return plan.disposition
    return legacy_route_for_goal_types({goal.goal_type for goal in plan.goals})


def _comparison_id(request_id: str, value: str) -> str:
    digest = hashlib.sha256(f"{request_id}\x1f{value}".encode()).hexdigest()[:24]
    return f"comparison:{digest}"
