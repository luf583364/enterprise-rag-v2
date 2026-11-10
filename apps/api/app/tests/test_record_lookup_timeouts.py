import asyncio
import time
from threading import BoundedSemaphore, Event
from types import SimpleNamespace
from unittest.mock import Mock

import anyio
import pytest

from app.application.execution.agent_tools import BusinessLookupTool
from app.application.orchestration.governed_record_lookup_primary import (
    GovernedRecordLookupPrimaryError,
)
from app.domain.agent_run.execution_plan import ExecutionNode
from app.tests.test_agent_tools import _context
from app.tests.test_governed_record_lookup_primary import _request, _runtime, ORDER


def test_timeout_drops_late_result_but_keeps_capacity_until_final_read_audit():
    runtime, executor, sink, _ = _runtime([[ORDER, 1, "complete"]])
    runtime._max_elapsed_ms = 100
    runtime._query_slots = BoundedSemaphore(1)
    release = Event()
    entered = Event()
    calls = []
    original = executor.execute

    def blocked(query):
        calls.append(query)
        entered.set()
        assert release.wait(timeout=3), "test must release its synthetic driver"
        return original(query)

    executor.execute = blocked

    async def run():
        started = time.monotonic()
        try:
            with pytest.raises(GovernedRecordLookupPrimaryError, match="TOOL_TIMEOUT"):
                await runtime.run(**_request())
            assert time.monotonic() - started < 0.8
            assert entered.is_set() and not sink.records
            # Repeated callers cannot create additional abandoned SQL workers.
            for _ in range(5):
                with pytest.raises(
                    GovernedRecordLookupPrimaryError, match="DATABASE_CONCURRENCY_LIMIT"
                ):
                    await runtime.run(**_request())
            assert len(calls) == 1
        finally:
            release.set()
        with anyio.fail_after(2):
            while not sink.records:
                await anyio.sleep(0.01)
        assert len(sink.records) == 1 and sink.records[0].outcome == "ok"
        assert sink.records[0].request_id == "request-1"
        # The worker's finalization returns its capacity for later requests.
        await anyio.sleep(0.01)
        result = await runtime.run(**_request())
        assert result.citations and len(calls) == 2

    asyncio.run(run())


def test_cancellation_before_worker_start_does_not_leak_query_capacity():
    slots = BoundedSemaphore(1)
    query = Mock(side_effect=AssertionError("a queued cancelled call must never execute"))
    tool = BusinessLookupTool(SimpleNamespace(query=query), query_slots=slots)
    node = ExecutionNode(node_id="lookup", tool_name="business_lookup", requirement_ids=["data"])

    async def run():
        limiter = anyio.to_thread.current_default_thread_limiter()
        previous = limiter.total_tokens
        limiter.total_tokens = 1
        borrower = object()
        await limiter.acquire_on_behalf_of(borrower)
        try:
            with pytest.raises(TimeoutError), anyio.fail_after(0.05):
                await tool.execute(node, _context())
            assert slots.acquire(blocking=False)
            slots.release()
        finally:
            limiter.release_on_behalf_of(borrower)
            limiter.total_tokens = previous
        query.assert_not_called()

    asyncio.run(run())


def test_single_and_composite_entries_share_one_database_capacity_limit():
    from app.application.orchestration.governed_record_lookup_primary import (
        GovernedRecordLookupPrimary,
    )
    from app.application.orchestration.governed_knowledge_record_composite_primary import (
        GovernedKnowledgeRecordCompositePrimary,
    )
    from app.tests.test_governed_knowledge_record_composite_primary import (
        _runtime as composite_runtime,
    )

    slots = BoundedSemaphore(1)
    base, executor, sink, _ = _runtime([[ORDER, 1, "complete"]])
    composite, request, composite_executor, _, _, _, state = composite_runtime()
    single = GovernedRecordLookupPrimary(
        db_service=base._db_service,
        access_factory=base._access_factory,
        observability_sink=sink,
        query_slots=slots,
        clock=base._clock,
    )
    mixed = GovernedKnowledgeRecordCompositePrimary(
        db_service=composite._db_service,
        access_factory=composite._access_factory,
        retrieval_service=composite._retrieval,
        membership_verifier=composite._membership,
        analysis_runner=composite._analysis,
        observability_sink=composite._sink,
        query_slots=slots,
        clock=lambda: state.now,
    )

    async def run():
        assert slots.acquire(blocking=False)
        try:
            for runtime, args in ((single, _request()), (mixed, request)):
                with pytest.raises(
                    GovernedRecordLookupPrimaryError, match="DATABASE_CONCURRENCY_LIMIT"
                ):
                    await runtime.run(**args)
            assert not executor.calls and not composite_executor.calls
        finally:
            slots.release()
        assert (await single.run(**_request())).citations
        assert (await mixed.run(**request)).citations
        assert len(executor.calls) == len(composite_executor.calls) == 1

    asyncio.run(run())
