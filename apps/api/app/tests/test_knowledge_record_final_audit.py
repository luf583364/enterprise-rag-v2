"""Independent late-stage faults across both required tools and Analysis."""

import asyncio
from dataclasses import replace
from threading import Event
import time

import pytest

from app.application.access.database_query_access import DatabaseQueryAccessDenied
from app.application.orchestration.governed_record_lookup_primary import (
    GovernedRecordLookupPrimaryError,
)
from app.tests.test_governed_knowledge_record_composite_primary import _runtime
from app.tests.test_knowledge_record_node_authorization import composite_fixture


def test_composite_mandatory_sql_audit_failure_never_reaches_analysis(monkeypatch):
    runtime, request, executor, _, completion, sink, _ = _runtime()

    def fail(_record):
        raise OSError("audit persistence failed")

    monkeypatch.setattr(sink, "record_audit", fail)
    with pytest.raises(GovernedRecordLookupPrimaryError, match="AUDIT_PERSISTENCE_UNAVAILABLE"):
        asyncio.run(runtime.run(**request))
    assert len(executor.calls) == 1
    assert completion.requests == []


def test_late_knowledge_guard_result_cannot_outlive_execution_budget(monkeypatch):
    runtime, request, _, retrieval, completion, _, _ = _runtime()
    runtime._max_elapsed_ms = 100
    original = retrieval.revalidate_snapshot_access

    def slow(**kwargs):
        if kwargs["stage"] == "evidence_ingress":
            time.sleep(0.2)
        return original(**kwargs)

    monkeypatch.setattr(retrieval, "revalidate_snapshot_access", slow)
    with pytest.raises(GovernedRecordLookupPrimaryError):
        asyncio.run(runtime.run(**request))
    assert completion.requests == []


def test_cancelled_analysis_cannot_return_a_late_delivery(monkeypatch):
    runtime, request, _, _, completion, _, _ = _runtime()
    started, release, finished = Event(), Event(), Event()
    original = completion.complete

    def blocked(call):
        if call.operation == "knowledge_answer":
            started.set()
            assert release.wait(timeout=3)
        try:
            return original(call)
        finally:
            if call.operation == "knowledge_verify":
                finished.set()

    monkeypatch.setattr(completion, "complete", blocked)

    async def execute():
        task = asyncio.create_task(runtime.run(**request))
        started_wait = asyncio.create_task(asyncio.to_thread(started.wait, 3))
        try:
            await asyncio.wait({task, started_wait}, return_when=asyncio.FIRST_COMPLETED)
            if task.done():
                await task
                pytest.fail("runtime completed before the blocked analysis started")
            assert await started_wait, "analysis did not start within three seconds"
            task.cancel()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
            # The uncancellable worker may finish its bounded analysis, but its
            # result belongs only to the cancelled call's local, unreturned view.
            assert await asyncio.to_thread(finished.wait, 3)
            assert task.cancelled()
        finally:
            release.set()
            if not task.done():
                task.cancel()
            await asyncio.gather(task, started_wait, return_exceptions=True)

    asyncio.run(execute())


@pytest.mark.parametrize(
    "field,replacement",
    [
        ("release_id", "different-release"),
        ("runtime_data_profile_version", "different-profile"),
        ("source_binding_version", "different-source-version"),
        ("capability_registry_version", "different-capabilities"),
    ],
)
def test_database_cannot_reuse_access_after_runtime_binding_changes(field, replacement):
    factory, args, _, _ = composite_fixture()
    access = factory.bind(**args)
    plan = access.execution_plan
    changed = plan.model_copy(
        update={
            "scope_binding": plan.scope_binding.model_copy(
                update={
                    "runtime_ref": plan.scope_binding.runtime_ref.model_copy(
                        update={field: replacement}
                    ),
                }
            )
        }
    )
    with pytest.raises(DatabaseQueryAccessDenied):
        replace(access, execution_plan=changed).revalidate()
