from __future__ import annotations

import asyncio

import pytest

from app.application.orchestration.attachment_primary_dispatcher import (
    AttachmentPrimaryDispatcher,
    AttachmentPrimaryDispatcherError,
    AttachmentPrimaryResultV1,
)
from app.domain.context.temporary_attachment_scope import TEMPORARY_ATTACHMENT_TARGETED_GOAL


class _Profile:
    pass


def test_dispatcher_selects_one_registered_profile_by_validated_goal() -> None:
    profile = _Profile()
    dispatcher = AttachmentPrimaryDispatcher({TEMPORARY_ATTACHMENT_TARGETED_GOAL: profile})
    seen = []

    class _Goal:
        goal_type = TEMPORARY_ATTACHMENT_TARGETED_GOAL

    class _Plan:
        disposition = "proceed"
        goals = (_Goal(),)

    async def run(selected):
        seen.append(selected)
        return AttachmentPrimaryResultV1(
            outcome="refused",
            view_model=None,
            compatibility_text="",
            citations=(),
            lineage_refs=(),
            reason_codes=("ATTACHMENT_TARGETED_NO_HIT",),
        )

    result = asyncio.run(dispatcher.dispatch(route_plan=_Plan(), run_profile=run))

    assert result.outcome == "refused"
    assert seen == [profile]


def test_dispatcher_rejects_unregistered_or_non_proceed_plan() -> None:
    dispatcher = AttachmentPrimaryDispatcher({TEMPORARY_ATTACHMENT_TARGETED_GOAL: _Profile()})

    class _Goal:
        goal_type = "knowledge.question_answer"

    class _Plan:
        disposition = "proceed"
        goals = (_Goal(),)

    async def never(_):
        raise AssertionError("profile must not run")

    with pytest.raises(AttachmentPrimaryDispatcherError, match="PROFILE_NOT_AVAILABLE") as caught:
        asyncio.run(dispatcher.dispatch(route_plan=_Plan(), run_profile=never))

    assert caught.value.terminal_stage == "execution"
    assert caught.value.execution_invoked is False
    assert caught.value.retrieval_invoked is False
