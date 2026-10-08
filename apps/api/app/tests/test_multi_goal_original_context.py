"""Only approved routing facts may enter a document continuation snapshot."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.domain.query_routing.original_goal_context import OriginalGoalRoutingContextV1
from app.tests.test_multi_goal_document_authorization import _case
from app.tests.test_multi_goal_scope_issuance import _resolved


def _context() -> OriginalGoalRoutingContextV1:
    candidate, envelope, packet = _case()
    return OriginalGoalRoutingContextV1.capture(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None, None)),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        requirement_ids={"g1": "req:1", "g2": "req:2"},
    )


def test_original_context_projection_excludes_memory_and_retains_order() -> None:
    context = _context()
    payload = context.model_dump(mode="json")
    assert "selected_turns" not in payload["packet"]
    assert "recent_window" not in payload["packet"]
    assert "memory_summary" not in payload["packet"]
    assert context.goal_ids == {"g1": "goal:1", "g2": "goal:2"}
    assert context.requirement_ids == {"g1": "req:1", "g2": "req:2"}
    assert OriginalGoalRoutingContextV1.model_validate(payload) == context


def test_original_context_rejects_cross_goal_mapping_and_packet_identity() -> None:
    context = _context()
    payload = context.model_dump(mode="json")
    payload["identities"][0]["candidate_id"] = "g2"
    with pytest.raises(ValidationError, match="candidate order"):
        OriginalGoalRoutingContextV1.model_validate(payload)
    payload = context.model_dump(mode="json")
    payload["packet"]["envelope"]["raw_query"] = "other"
    with pytest.raises(ValidationError, match="does not match QueryEnvelope"):
        OriginalGoalRoutingContextV1.model_validate(payload)
