from __future__ import annotations

from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, CitationsEvent, DoneEvent
from app.tests.test_route_plan_cutover import (
    _AnswerService,
    _FixedRoutePlanService,
    _collect,
    _enable_shared_context,
    _planned_proceed,
)
from app.tests.test_route_plan_shadow import NOW, _env, _validator
from app.application.legacy_execution_intent_adapter import LegacyExecutionIntentAdapter


class _ExplodingShadow:
    calls = 0

    def observe_best_effort(self, *_args, **_kwargs):
        self.calls += 1
        raise RuntimeError("comparison unavailable")


def test_shadow_failure_preserves_legacy_answer_citation_sse_and_call_count(
    monkeypatch,
) -> None:
    _enable_shared_context(monkeypatch)
    answers = _AnswerService()
    shadow = _ExplodingShadow()

    events = _collect(
        ChatRequest(message="ordinary wording", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(_planned_proceed()),
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            _validator(), clock=lambda: NOW
        ),
        answer_service=answers,
        execution_evidence_shadow=shadow,
    )

    assert answers.queries == ["ordinary wording"]
    assert shadow.calls == 1
    assert isinstance(events[-1], DoneEvent)
    assert "".join(
        event.content for event in events if isinstance(event, AnswerDeltaEvent)
    ).endswith("governed answer")
    citations = next(event for event in events if isinstance(event, CitationsEvent))
    assert len(citations.items) == 1
    assert citations.items[0].file_id == "file-1"
