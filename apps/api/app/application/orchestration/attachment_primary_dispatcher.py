"""Goal-selected attachment primary dispatcher with no data-plane responsibilities."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from app.domain.agent_run.answer_view_model import AnswerViewModelV1, CitationItemV2
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.context.temporary_attachment_scope import (
    TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
    TEMPORARY_ATTACHMENT_TARGETED_GOAL,
)
from app.domain.query_routing.route_plan import RoutePlan


AttachmentPrimaryOutcome = Literal[
    "delivered",
    "delivered_with_limitations",
    "not_ready",
    "refused",
]


@dataclass(frozen=True)
class AttachmentPrimaryResultV1:
    """The only attachment-primary shape visible to Chat transport."""

    outcome: AttachmentPrimaryOutcome
    view_model: AnswerViewModelV1 | None
    compatibility_text: str
    citations: tuple[CitationItemV2, ...]
    lineage_refs: tuple[ArtifactRef, ...]
    reason_codes: tuple[str, ...]


class AttachmentPrimaryProfile(Protocol):
    async def run(self, **kwargs: object) -> AttachmentPrimaryResultV1: ...


@dataclass(frozen=True)
class AttachmentFullTextPrimaryProfile:
    """Adapt the frozen full-text facade to the neutral Chat boundary.

    The full-text runtime deliberately keeps its own public result contract.
    This adapter is a one-way transport projection only: it neither inspects
    evidence nor changes the runtime's Execution/Evidence/Analysis/Delivery
    behavior.
    """

    runtime: Any

    async def run(self, **kwargs: object) -> AttachmentPrimaryResultV1:
        result = await self.runtime.run(**kwargs)
        return AttachmentPrimaryResultV1(
            outcome=result.outcome,
            view_model=result.view_model,
            compatibility_text=result.compatibility_text,
            citations=tuple(result.citations),
            lineage_refs=(
                result.execution_plan_ref,
                result.evidence_bundle_ref,
                result.analysis_artifact_ref,
                result.delivery_plan_ref,
            ),
            reason_codes=tuple(result.reason_codes),
        )


class AttachmentPrimaryDispatcherError(RuntimeError):
    def __init__(
        self,
        code: str,
        *,
        terminal_stage: Literal[
            "routing", "authorization", "execution", "evidence", "analysis", "delivery"
        ] = "execution",
        execution_invoked: bool = False,
        retrieval_invoked: bool = False,
    ) -> None:
        self.code = code
        self.terminal_stage = terminal_stage
        self.execution_invoked = execution_invoked
        self.retrieval_invoked = retrieval_invoked
        super().__init__(code)


class AttachmentPrimaryDispatcher:
    """Delegate once by an already validated semantic Goal; never reclassify."""

    _ALLOWED_GOALS = frozenset(
        {TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL, TEMPORARY_ATTACHMENT_TARGETED_GOAL}
    )

    def __init__(self, profiles: Mapping[str, AttachmentPrimaryProfile]) -> None:
        if set(profiles) - self._ALLOWED_GOALS:
            raise ValueError("attachment dispatcher profile goal is unsupported")
        if not profiles:
            raise ValueError("attachment dispatcher requires a profile")
        self._profiles = dict(profiles)

    async def dispatch(
        self,
        *,
        route_plan: RoutePlan,
        run_profile: Callable[[AttachmentPrimaryProfile], Awaitable[AttachmentPrimaryResultV1]],
    ) -> AttachmentPrimaryResultV1:
        if route_plan.disposition != "proceed" or len(route_plan.goals) != 1:
            raise AttachmentPrimaryDispatcherError(
                "ATTACHMENT_PRIMARY_ROUTE_NOT_EXECUTABLE",
                terminal_stage="routing",
            )
        goal_type = route_plan.goals[0].goal_type
        profile = self._profiles.get(goal_type)
        if profile is None:
            raise AttachmentPrimaryDispatcherError("ATTACHMENT_PRIMARY_PROFILE_NOT_AVAILABLE")
        result = await run_profile(profile)
        if not isinstance(result, AttachmentPrimaryResultV1):
            raise AttachmentPrimaryDispatcherError(
                "ATTACHMENT_PRIMARY_PROFILE_RESULT_INVALID",
                terminal_stage="delivery",
                execution_invoked=True,
                retrieval_invoked=True,
            )
        return result


__all__ = [
    "AttachmentPrimaryDispatcher",
    "AttachmentPrimaryDispatcherError",
    "AttachmentFullTextPrimaryProfile",
    "AttachmentPrimaryOutcome",
    "AttachmentPrimaryProfile",
    "AttachmentPrimaryResultV1",
]
