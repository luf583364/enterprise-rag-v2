from __future__ import annotations

import pytest
from pydantic import ValidationError
from datetime import timedelta

from app.domain.agent_run.artifact_schema_versions import (
    GOVERNED_ANALYTICS_EXECUTION_INPUT_V2_SCHEMA_VERSION,
    GOVERNED_MONTHLY_SALES_EXECUTION_INPUT_V1_SCHEMA_VERSION,
)
from app.domain.agent_run.state_v4 import (
    AgentRunStatePatchV4,
    AgentRunStateV4,
    apply_state_patch_v4,
)
from app.tests.test_agent_run_state_v3 import NOW, _next, _ref, _state


def _v4(**updates: object) -> AgentRunStateV4:
    values = _state().model_dump()
    values.update({"schema_version": "agent-run-state.v4", **updates})
    return AgentRunStateV4.model_validate(values)


def test_v3_remains_v1_only_and_v4_is_v2_only() -> None:
    v2_ref = _ref(
        "generic-input",
        GOVERNED_ANALYTICS_EXECUTION_INPUT_V2_SCHEMA_VERSION,
        seed="b",
    )
    v1_ref = _ref(
        "sales-input",
        GOVERNED_MONTHLY_SALES_EXECUTION_INPUT_V1_SCHEMA_VERSION,
        seed="c",
    )
    with pytest.raises(ValidationError, match="monthly sales"):
        _state(execution_input_ref=v2_ref)
    with pytest.raises(ValidationError, match="analytics Execution input V2"):
        _v4(execution_input_ref=v1_ref)


def test_v4_uses_the_existing_reducer_and_preserves_model_type() -> None:
    state = _v4()
    patch = AgentRunStatePatchV4(
        agent_run_id=state.agent_run_id,
        expected_revision=1,
        source_node="query_routing",
        idempotency_key="v4-route",
        lifecycle="routing",
        next_action=_next("route_request", "ROUTING_STARTED"),
        append_reason_codes=("ROUTING_STARTED",),
        updated_at=NOW + timedelta(seconds=1),
    )

    updated = apply_state_patch_v4(state, patch)

    assert type(updated) is AgentRunStateV4
    assert updated.revision == 2
    assert updated.parent_revision_ref == state.to_ref()
    assert updated.control_state.applied_patch_refs[-1].patch_hash == patch.patch_hash
    assert apply_state_patch_v4(updated, patch) == updated
