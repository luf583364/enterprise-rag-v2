"""Blocked synthetic planner checks; no real model or business acceptance."""

import asyncio
from threading import Event

import pytest

from app.tests.test_dynamic_analysis_execution_loop import (
    ObservationDrivenPlannerStub,
    _loop,
    _proposal,
    _setup,
)


@pytest.mark.parametrize("stop", ["cancelled", "deadline"])
def test_blocked_planner_stops_before_return_and_late_proposal_cannot_dispatch(monkeypatch, stop):
    env = _setup(monkeypatch)
    if stop == "deadline":
        env.ticks[0] += 14960  # Only 40 ms remain in the original shared budget.
    started, release, returned = Event(), Event(), Event()

    def blocked(request, _cancellation):
        started.set()
        try:
            assert release.wait(3), "test must release its synthetic worker"
            return _proposal(env, request)
        finally:
            returned.set()

    loop, planner = _loop(env, planner=ObservationDrivenPlannerStub(env, blocked))

    async def run():
        task = asyncio.create_task(loop.run(cancellation=env.h.cancellation))
        try:
            assert await asyncio.to_thread(started.wait, 1)
            if stop == "cancelled":
                await asyncio.to_thread(env.h.cancellation.cancel, "USER_CANCELLED")
            done, _ = await asyncio.wait({task}, timeout=0.5)
            assert task in done, "loop must stop while the provider is still blocked"
            outcome = task.result()
            assert not returned.is_set()
            assert outcome.receipt.stop_reason == (
                "cancelled" if stop == "cancelled" else "budget_exhausted"
            )
            assert outcome.receipt.budget.model_steps_used == 1
            assert outcome.receipt.budget.execution.total_calls == 0
            assert outcome.receipt.budget.execution.state != "active"
        finally:
            release.set()
            await task
            assert await asyncio.to_thread(returned.wait, 1)
        await asyncio.sleep(0)
        assert env.compiled == env.tool.calls == env.observations == []
        assert len(planner.requests) == 1

    asyncio.run(run())
