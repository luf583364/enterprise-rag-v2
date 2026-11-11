"""Large attachment normalization must not multiply full-closure hashing or starve SSE."""

import asyncio
import threading
import time

import pytest

from app.application.execution.execution_progress import ObservedResult, stream_execution_progress
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.domain.agent_run.execution_result import ExecutionResultBatch, ToolResultEnvelope
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.ports import EvidenceProcessingResult
from app.domain.evidence.normalizers import default_normalizer_registry
from app.tests._evidence_ingress_fixtures import batch, ingress_context, NOW
from app.tests.test_attachment_execution_evidence_contract import _payload, _result
from app.tests.test_attachment_full_text_primary_runtime import (
    _envelope,
    _packet,
    _route_and_grant,
    _runtime,
    _store,
)


def test_attachment_normalization_hashes_each_closure_once_and_keeps_every_chunk(monkeypatch):
    payload = _payload()
    excerpts = tuple(
        payload.excerpts[0].model_copy(
            update={
                "chunk_id": f"chunk-{i}",
                "segment_id": f"segment-{i}",
            }
        )
        for i in range(32)
    )
    payload = type(payload).model_validate(
        payload.model_dump()
        | {
            "excerpts": excerpts,
            "total_chunks": len(excerpts),
            "processed_chunks": len(excerpts),
        }
    )
    envelope = _result(payload=payload)
    execution = batch(envelope)
    expected = (execution.batch_hash, envelope.envelope_hash)
    calls = dict(batch=0, envelope=0)
    for cls, field, name in (
        (ExecutionResultBatch, "batch_hash", "batch"),
        (ToolResultEnvelope, "envelope_hash", "envelope"),
    ):
        getter = getattr(cls, field).fget

        def counted(self, _getter=getter, _name=name):
            calls[_name] += 1
            return _getter(self)

        monkeypatch.setattr(cls, field, property(counted))
    candidates = default_normalizer_registry().normalize(envelope, execution)
    assert {item.content.chunk_id for item in candidates} == {item.chunk_id for item in excerpts}
    assert all((item.batch_hash, item.envelope_hash) == expected for item in candidates)
    assert calls == {"batch": 1, "envelope": 1}
    # Reusing a normalizer must not reuse a previous invocation's hashes.
    changed = execution.model_copy(update={"batch_id": "another-batch"})
    fresh = default_normalizer_registry().normalize(envelope, changed)
    assert all(item.batch_hash != expected[0] for item in fresh)


def test_admission_hashes_validated_processing_once_and_preserves_audit(monkeypatch):
    envelope = _result()
    execution = batch(envelope)
    processing = EvidenceAssembler(default_normalizer_registry()).ingest(
        execution, ingress_context(execution)
    )
    gate = EvidenceAdmissionGate(default_admission_policy(policy_snapshot_version="policy-v1"))
    expected = gate.admit(processing, assessed_at=NOW)
    getter = EvidenceProcessingResult.result_hash.fget
    calls = []

    def counted(self):
        calls.append(self)
        return getter(self)

    monkeypatch.setattr(EvidenceProcessingResult, "result_hash", property(counted))
    actual = gate.admit(processing, assessed_at=NOW)
    assert actual == expected
    assert len(calls) == 1


@pytest.mark.parametrize("stage", ["_process", "_judge_bundle"])
def test_attachment_evidence_wait_keeps_progress_alive(tmp_path, monkeypatch, stage):
    runtime = _runtime(_store(tmp_path))
    original = getattr(runtime._execution_evidence, stage)
    active, finished = threading.Event(), threading.Event()

    def slow(*args, **kwargs):
        active.set()
        try:
            time.sleep(0.08)
            return original(*args, **kwargs)
        finally:
            finished.set()

    monkeypatch.setattr(runtime._execution_evidence, stage, slow)
    route, grant = _route_and_grant()

    async def run():
        during = []
        result = None
        async for update in stream_execution_progress(
            lambda: runtime.run(
                query_envelope=_envelope(), context_packet=_packet(), route_plan=route, grant=grant
            ),
            request_id="req-attachment",
            heartbeat_seconds=0.01,
        ):
            if isinstance(update, ObservedResult):
                result = update
            elif active.is_set() and not finished.is_set():
                during.append(update)
        assert result is not None and result.error is None
        assert result.value.citations
        assert len(during) >= 2
        assert all(item.status == "running" for item in during)
        assert [item.sequence for item in during] == sorted({item.sequence for item in during})

    asyncio.run(run())


def test_cancel_during_evidence_does_not_start_analysis(tmp_path, monkeypatch):
    entered, release, completed = threading.Event(), threading.Event(), threading.Event()
    analysis_calls = []

    class Analysis:
        def analyze(self, *args, **kwargs):
            analysis_calls.append(args)
            raise AssertionError("cancelled request must not enter Analysis")

    runtime = _runtime(_store(tmp_path), analysis=Analysis())
    original = runtime._execution_evidence._process

    def waiting(*args, **kwargs):
        entered.set()
        try:
            assert release.wait(2)
            return original(*args, **kwargs)
        finally:
            completed.set()

    monkeypatch.setattr(runtime._execution_evidence, "_process", waiting)
    route, grant = _route_and_grant()

    async def run():
        events = stream_execution_progress(
            lambda: runtime.run(
                query_envelope=_envelope(), context_packet=_packet(), route_plan=route, grant=grant
            ),
            request_id="req-attachment",
            heartbeat_seconds=0.01,
        )
        try:
            async for update in events:
                if entered.is_set():
                    await events.aclose()
                    break
        finally:
            release.set()
        assert await asyncio.to_thread(completed.wait, 2)
        assert analysis_calls == []

    asyncio.run(run())
