import json

import pytest
from pydantic import ValidationError

from app.schemas.events import RouteEvent, sse


TERMINAL_STAGES = (
    "routing",
    "authorization",
    "execution",
    "evidence",
    "analysis",
    "delivery",
)


@pytest.mark.parametrize("terminal_stage", TERMINAL_STAGES)
def test_route_event_serializes_valid_terminal_stage(terminal_stage: str) -> None:
    event = RouteEvent(
        route="doc",
        reason="TERMINAL_FAILURE",
        terminal_stage=terminal_stage,
    )

    payload = json.loads(sse(event).split("data: ", 1)[1])

    assert payload["terminal_stage"] == terminal_stage


@pytest.mark.parametrize(
    "payload",
    (
        {"type": "route", "route": "chat"},
        {"type": "route", "route": "chat", "terminal_stage": None},
    ),
)
def test_route_event_accepts_missing_or_null_terminal_stage(payload: dict[str, object]) -> None:
    event = RouteEvent.model_validate(payload)
    wire_payload = json.loads(sse(event).split("data: ", 1)[1])

    assert event.terminal_stage is None
    assert wire_payload["terminal_stage"] is None


def test_route_event_rejects_unknown_non_null_terminal_stage() -> None:
    with pytest.raises(ValidationError) as caught:
        RouteEvent.model_validate(
            {
                "type": "route",
                "route": "doc",
                "terminal_stage": "planning",
            }
        )

    assert "terminal_stage" in str(caught.value)
