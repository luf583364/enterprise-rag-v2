from __future__ import annotations

from app.core.config import FeatureFlags

from app.tests.test_route_plan_cutover import (
    _FailingComparator,
    _FailingRoutePlanService,
    _answer_text,
    _collect,
    _enable_shared_context,
    _env,
    _route_label,
)
from app.schemas.chat import ChatRequest


def test_route_plan_flags_are_safe_by_default() -> None:
    flags = FeatureFlags(_env_file=None)

    assert flags.pending_route_state is False
    assert flags.route_plan_shadow is False
    assert flags.route_plan_v1 is False


def test_route_plan_main_switch_off_preserves_legacy_path(monkeypatch) -> None:
    _enable_shared_context(monkeypatch)
    request = ChatRequest(message="hello", kb_id="kb-1")

    baseline = _collect(request, query_envelope=_env("request-1"))
    shadow_only = _collect(
        request,
        query_envelope=_env("request-1"),
        route_plan_service=_FailingRoutePlanService(),
        route_plan_shadow_compare=_FailingComparator(),
        legacy_execution_intent_adapter=None,
    )

    assert _route_label(shadow_only) == _route_label(baseline)
    assert _answer_text(shadow_only) == _answer_text(baseline)
