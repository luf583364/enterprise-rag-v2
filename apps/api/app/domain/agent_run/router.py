"""Main hierarchical router over an approved AgentRun understanding."""

from __future__ import annotations

import hashlib
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.policy import UnderstandingPolicyDecision
from app.domain.agent_run.resolver import ResolvedUnderstanding
from app.domain.workspace.intent_router import WorkspaceIntentRouter


class RouterInputSnapshot(BaseModel):
    """Only the minimum, de-identified data needed by a route decision."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    context_packet_id: str
    effective_query: str
    task_type: str
    entity_refs: list[str]
    context_summary_hash: str
    release_id: str | None

    @classmethod
    def from_context(
        cls, *, packet: ContextPacket, resolved: ResolvedUnderstanding
    ) -> "RouterInputSnapshot":
        return cls(
            context_packet_id=packet.context_packet_id,
            effective_query=packet.effective_query,
            task_type=resolved.candidate.task_candidate,
            entity_refs=[_hash_entity(item.entity_id) for item in resolved.entity_refs],
            context_summary_hash=hashlib.sha256(packet.memory_summary.encode("utf-8")).hexdigest(),
            release_id=packet.envelope.release_id,
        )


class MainRouteDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    workspace: str
    task_type: str
    execution_policy: Literal[
        "single_or_composite_plan_required", "conversation_history", "clarification", "legacy_route"
    ]
    decision_source: Literal["hierarchical", "legacy_fallback"]
    reason_codes: list[str]


class MainHierarchicalRouter:
    """Use the old workspace router solely when semantic understanding is unavailable."""

    def __init__(self, legacy_router: WorkspaceIntentRouter) -> None:
        self._legacy_router = legacy_router

    def route(
        self, *, snapshot: RouterInputSnapshot, policy: UnderstandingPolicyDecision
    ) -> MainRouteDecision:
        if policy.action == "history_recall":
            return MainRouteDecision(
                workspace="knowledge",
                task_type="conversation_history",
                execution_policy="conversation_history",
                decision_source="hierarchical",
                reason_codes=policy.reason_codes,
            )
        if policy.action == "clarify":
            return MainRouteDecision(
                workspace="clarify",
                task_type="clarification",
                execution_policy="clarification",
                decision_source="hierarchical",
                reason_codes=policy.reason_codes,
            )
        if policy.action == "fallback":
            legacy = self._legacy_router.resolve(snapshot.effective_query)
            return MainRouteDecision(
                workspace=legacy.route,
                task_type="legacy_workspace_route",
                execution_policy="legacy_route",
                decision_source="legacy_fallback",
                reason_codes=legacy.reason_codes,
            )
        return MainRouteDecision(
            workspace=policy.workspace,
            task_type=snapshot.task_type,
            execution_policy="single_or_composite_plan_required",
            decision_source="hierarchical",
            reason_codes=policy.reason_codes,
        )


def _hash_entity(entity_id: str) -> str:
    return hashlib.sha256(entity_id.encode("utf-8")).hexdigest()[:16]
