import asyncio
import threading

import anyio
import pytest

from app.application.execution.execution_progress import (
    ExecutionProgress,
    ObservedResult,
    observe_phase,
    stream_execution_progress,
)
from app.infrastructure.orchestration.langgraph_five_layer_runtime import LangGraphFiveLayerRuntime
from app.tests.test_knowledge_skill_selected_scope import _Retrieval, _runtime, _selected_packet
from app.domain.agent_run.execution_result import ArtifactRef


def test_progress_continues_across_operations_and_wakes_for_real_thread_work():
    async def run():
        async def execute():
            observe_phase("continued", "execution")
            return "executed"

        first = [item async for item in stream_execution_progress(execute, request_id="continued")]
        progress = first[-1].progress
        release = threading.Event()

        def analyze():
            observe_phase("continued", "analysis")
            assert release.wait(3), "analysis progress must be visible before work finishes"
            observe_phase("continued", "delivery")
            return "verified"

        async def finish():
            return await anyio.to_thread.run_sync(analyze)

        stream = stream_execution_progress(finish, request_id="continued", progress=progress)
        snapshots = []
        try:
            while True:
                item = await asyncio.wait_for(anext(stream), timeout=2)
                snapshots.append(item)
                if item.phase == "analysis":
                    release.set()
                    break
            rest = [item async for item in stream]
            assert rest[-1].value == "verified"
            assert rest[-1].progress is progress
            sequences = [item.sequence for item in first[:-1] + snapshots + rest[:-1]]
            assert sequences == sorted(set(sequences))
        finally:
            release.set()
            await stream.aclose()

        with pytest.raises(ValueError, match="same running request"):
            await anext(stream_execution_progress(execute, request_id="foreign", progress=progress))

    asyncio.run(run())


def test_real_graph_executor_emits_safe_progress_and_preserves_citations():
    async def run():
        packet = _selected_packet(("kb-default", "kb-hr"))
        retrieval = _Retrieval()
        runtime, _ = _runtime(retrieval)
        runtime._macro_runtime_factory = LangGraphFiveLayerRuntime
        updates = []
        async for update in stream_execution_progress(
            lambda: runtime.run_to_delivery(
                packet=packet,
                query_envelope_ref=ArtifactRef(
                    artifact_id="query-1",
                    revision=1,
                    artifact_hash="a" * 64,
                ),
            ),
            request_id=packet.request_ref.request_id,
        ):
            updates.append(update)
        result = updates.pop()
        assert isinstance(result, ObservedResult)
        assert result.value.state.lifecycle == "delivery_ready"
        assert len(result.value.delivery_artifact.answer_view.citations) == 2
        assert len(retrieval.calls) == 2
        assert updates[0].phase == "planning"
        assert any(node.status == "completed" for p in updates for node in p.nodes)
        assert all(p.status == "running" for p in updates)
        final = result.progress.finish("completed")
        assert len(final.nodes) == 2
        assert all(node.status == "completed" for node in final.nodes)
        assert final.status == "completed"
        assert result.progress.finish("failed") == final
        assert "kb-default" not in final.model_dump_json()
        assert "query" not in final.model_dump()
        assert [p.sequence for p in updates] == sorted({p.sequence for p in updates})

    asyncio.run(run())


def test_observer_rejects_foreign_plan_and_ignores_terminal_node_rewrites():
    packet = _selected_packet(("kb-default",))
    recorder = ExecutionProgress(packet.request_ref.request_id, lambda: None)
    recorder.bind(packet.compilation.execution_plan, "other-request", "other-run")
    assert recorder.snapshot.nodes == ()
    recorder.bind(packet.compilation.execution_plan, packet.request_ref.request_id, "run-1")
    node = packet.compilation.execution_plan.nodes[0]
    recorder.node(node.node_id, "completed")
    recorder.node(node.node_id, "running")
    assert recorder.snapshot.nodes[0].status == "completed"


def test_stream_failure_preserves_terminal_snapshot_and_original_error():
    async def run():
        async def fail():
            raise ValueError("synthetic failure")

        updates = [item async for item in stream_execution_progress(fail, request_id="request-1")]
        assert updates[-2].status == "failed"
        outcome = updates[-1]
        assert outcome.value is None
        assert isinstance(outcome.error, ValueError)
        assert str(outcome.error) == "synthetic failure"

    asyncio.run(run())


def test_stream_permission_refusal_preserves_original_error_without_marking_internal_failure():
    async def run():
        async def denied():
            raise PermissionError("synthetic access revoked")

        updates = [item async for item in stream_execution_progress(denied, request_id="request-1")]
        assert updates[-2].status == "refused"
        assert isinstance(updates[-1].error, PermissionError)
        assert str(updates[-1].error) == "synthetic access revoked"

    asyncio.run(run())


def test_closing_stream_cancels_and_joins_its_worker():
    async def run():
        entered, exited = asyncio.Event(), asyncio.Event()

        async def slow():
            try:
                observe_phase("request-1", "analysis")
                entered.set()
                await asyncio.Event().wait()
            finally:
                exited.set()

        stream = stream_execution_progress(slow, request_id="request-1")
        assert (await anext(stream)).phase == "planning"
        assert (await anext(stream)).phase == "analysis"
        assert entered.is_set()
        await stream.aclose()
        assert exited.is_set()

    asyncio.run(run())


def test_report_stream_disconnect_keeps_worker_until_durable_work_completes():
    async def run():
        entered, release, completed = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def durable_report():
            entered.set()
            await release.wait()
            completed.set()

        stream = stream_execution_progress(
            durable_report,
            request_id="report-request-1",
            continue_on_disconnect=True,
        )
        assert (await anext(stream)).phase == "planning"
        pending = asyncio.create_task(anext(stream))
        await entered.wait()
        pending.cancel()
        try:
            await pending
        except asyncio.CancelledError:
            pass
        release.set()
        await asyncio.wait_for(completed.wait(), timeout=1)

    asyncio.run(run())


def test_requests_do_not_share_observers_and_intermediate_updates_are_bounded():
    async def run():
        async def request(request_id):
            async def work():
                for _ in range(1000):
                    observe_phase(request_id, "analysis")
                await asyncio.sleep(0)
                return request_id

            return [item async for item in stream_execution_progress(work, request_id=request_id)]

        first, second = await asyncio.gather(request("one"), request("two"))
        for expected, updates in [("one", first), ("two", second)]:
            assert len(updates) <= 4
            assert all(p.request_id == expected for p in updates[:-1])
            assert updates[-1].value == expected

    asyncio.run(run())


def test_long_model_wait_emits_payload_free_progress_heartbeats():
    async def run():
        async def slow():
            observe_phase("request-1", "analysis")
            await asyncio.sleep(0.035)
            return "done"

        updates = [
            item
            async for item in stream_execution_progress(
                slow,
                request_id="request-1",
                heartbeat_seconds=0.01,
            )
        ]
        progress = updates[:-1]
        assert updates[-1].value == "done"
        assert len(progress) >= 3
        assert all(item.phase in {"planning", "analysis"} for item in progress)
        assert [item.sequence for item in progress] == sorted({item.sequence for item in progress})

    asyncio.run(run())


def test_attachment_progress_uses_existing_full_text_executor_and_verified_delivery(tmp_path):
    from app.tests.test_attachment_full_text_primary_runtime import (
        _envelope,
        _packet,
        _route_and_grant,
        _runtime as attachment_runtime,
        _store,
    )

    async def run():
        route, grant = _route_and_grant()
        envelope = _envelope()
        runtime = attachment_runtime(_store(tmp_path))
        updates = [
            item
            async for item in stream_execution_progress(
                lambda: runtime.run(
                    query_envelope=envelope, context_packet=_packet(), route_plan=route, grant=grant
                ),
                request_id=envelope.request_context.request_id,
            )
        ]
        result = updates[-1]
        assert result.error is None
        assert result.value.citations
        assert result.progress.snapshot.phase == "delivery"
        assert len(result.progress.snapshot.nodes) == 1
        assert result.progress.snapshot.nodes[0].status == "completed"
        assert result.progress.snapshot.status == "running"

    asyncio.run(run())
