from __future__ import annotations

from app.core.config import FeatureFlags
from app.domain.query_routing.pending_state import PendingRouteResume
from app.schemas.chat import ChatRequest

from app.tests.test_route_plan_cutover import (
    _FailingRoutePlanService,
    _answer_text,
    _collect,
    _enable_shared_context,
    _route_label,
)
from app.tests.test_route_plan_fixtures import _env


def test_route_plan_flags_are_safe_by_default() -> None:
    flags = FeatureFlags(_env_file=None)

    assert flags.pending_route_state is False
    assert flags.route_plan_v1 is False


def test_route_plan_main_switch_off_preserves_legacy_path(monkeypatch) -> None:
    _enable_shared_context(monkeypatch)
    request = ChatRequest(message="hello", kb_id="kb-1")

    baseline = _collect(request, query_envelope=_env("request-1"))
    disabled = _collect(
        request,
        query_envelope=_env("request-1"),
        route_plan_service=_FailingRoutePlanService(),
        legacy_execution_intent_adapter=None,
    )

    assert _route_label(disabled) == _route_label(baseline)
    assert _answer_text(disabled) == _answer_text(baseline)


def test_pending_switch_off_ignores_continuation_and_preserves_legacy_path(monkeypatch) -> None:
    _enable_shared_context(monkeypatch)
    baseline_request = ChatRequest(message="2026年", kb_id="kb-1")
    compatibility_request = baseline_request.model_copy(
        update={
            "clarification_resume": PendingRouteResume(
                pending_route_state_id="pending-legacy",
                resume_token="a" * 32,
            )
        }
    )

    baseline = _collect(baseline_request, query_envelope=_env("request-1"))
    disabled = _collect(compatibility_request, query_envelope=_env("request-1"))

    assert _route_label(disabled) == _route_label(baseline)
    assert _answer_text(disabled) == _answer_text(baseline)
