from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.domain.observability.replay import (
    ReplayCaptureInput,
    ReplayProjectionPolicy,
    ReplayProjector,
    ReplayTurn,
)


def test_projection_removes_query_and_history_before_encryption_when_not_authorized() -> None:
    source = _capture()

    projected = ReplayProjector.project(
        source,
        policy=ReplayProjectionPolicy(visible_fields=set()),
    )

    assert projected.effective_query is None
    assert projected.selected_history == []
    assert projected.route_ref == "knowledge"
    assert projected.context_packet_ref == "packet-1"


def test_projection_includes_only_individually_authorized_fields_and_bounded_history() -> None:
    source = _capture()

    query_only = ReplayProjector.project(
        source,
        policy=ReplayProjectionPolicy(visible_fields={"query"}),
    )
    history_only = ReplayProjector.project(
        source,
        policy=ReplayProjectionPolicy(
            visible_fields={"history"},
            max_history_turns=1,
        ),
    )

    assert query_only.effective_query == "介绍产品"
    assert query_only.selected_history == []
    assert history_only.effective_query is None
    assert [turn.content for turn in history_only.selected_history] == ["第二轮"]


def test_replay_v1_contract_has_no_customer_row_or_arbitrary_metadata_field() -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ReplayCaptureInput.model_validate(
            {
                **_capture().model_dump(),
                "customer_rows": [["customer-a", "secret-margin"]],
            }
        )
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ReplayCaptureInput.model_validate(
            {
                **_capture().model_dump(),
                "metadata": {"sql": "SELECT * FROM customer_orders"},
            }
        )


def _capture() -> ReplayCaptureInput:
    return ReplayCaptureInput(
        effective_query="介绍产品",
        selected_history=[
            ReplayTurn(role="user", content="第一轮"),
            ReplayTurn(role="assistant", content="第二轮"),
        ],
        route_ref="knowledge",
        context_packet_ref="packet-1",
        release_id="release-1",
    )
