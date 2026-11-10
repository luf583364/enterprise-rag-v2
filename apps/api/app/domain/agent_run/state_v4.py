"""Thin V4 contract over the existing V3 AgentRun lifecycle/reducer kernel."""

from __future__ import annotations

from typing import Literal, cast

from pydantic import model_serializer

from app.domain.agent_run.state_v3 import (
    AgentRunStatePatchV3,
    AgentRunStateV3,
    apply_state_patch_v3,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1

AGENT_RUN_STATE_V4_SCHEMA_VERSION = "agent-run-state.v4"
AGENT_RUN_STATE_PATCH_V4_SCHEMA_VERSION = "agent-run-state-patch.v4"


class AgentRunStateV4(AgentRunStateV3):
    """V3 lifecycle with V2 Execution and an optional closed loop handoff."""

    schema_version: Literal[AGENT_RUN_STATE_V4_SCHEMA_VERSION] = AGENT_RUN_STATE_V4_SCHEMA_VERSION
    execution_loop_evidence_input_ref: VersionedArtifactRefV1 | None = None

    @model_serializer(mode="wrap")
    def _legacy_hash_shape(self, handler):
        payload = handler(self)
        if self.execution_loop_evidence_input_ref is None:
            payload.pop("execution_loop_evidence_input_ref", None)
        return payload


class AgentRunStatePatchV4(AgentRunStatePatchV3):
    schema_version: Literal[AGENT_RUN_STATE_PATCH_V4_SCHEMA_VERSION] = (
        AGENT_RUN_STATE_PATCH_V4_SCHEMA_VERSION
    )
    execution_loop_evidence_input_ref: VersionedArtifactRefV1 | None = None

    @model_serializer(mode="wrap")
    def _legacy_hash_shape(self, handler):
        payload = handler(self)
        if self.execution_loop_evidence_input_ref is None:
            payload.pop("execution_loop_evidence_input_ref", None)
        return payload


def apply_state_patch_v4(
    state: AgentRunStateV4,
    patch: AgentRunStatePatchV4,
) -> AgentRunStateV4:
    """Apply the exact V3 reducer semantics while preserving the V4 model type."""

    return cast(AgentRunStateV4, apply_state_patch_v3(state, patch))


__all__ = [
    "AGENT_RUN_STATE_PATCH_V4_SCHEMA_VERSION",
    "AGENT_RUN_STATE_V4_SCHEMA_VERSION",
    "AgentRunStatePatchV4",
    "AgentRunStateV4",
    "apply_state_patch_v4",
]
