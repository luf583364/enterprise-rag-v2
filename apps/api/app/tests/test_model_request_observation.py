import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
import json
from threading import Event
import time

import pytest
from fastapi.responses import StreamingResponse

from app.domain.observability.model_calls import (
    start_model_request_scope,
    end_model_request_scope,
    model_call_role,
)
from app.domain.agent_run.attachment_semantic_analysis_ports import (
    AttachmentSemanticCompletionRequest,
)
from app.infrastructure.llm.generator import LLMGenerationError
from app.tests.test_model_access_generator import adapter, FakeClient, full_reply, EVIDENCE
from app.tests.test_office_model_broker import model as tool_model, request as tool_request, reply
from app.tests.test_bounded_agent_online import (
    harness as harness,
    anyio_backend as anyio_backend,
    request,
    wire,
)


def scope(records, **kwargs):
    def retain(value):
        existing = next((item for item in records if item["call_id"] == value["call_id"]), None)
        if existing is None:
            records.append(dict(value))
        else:
            existing.update(value)

    return start_model_request_scope(
        record=retain, check_live=lambda: None, deadline=kwargs.get("deadline", time.time() + 30)
    )


@pytest.mark.parametrize("fails", [False, True])
def test_main_loop_measurement_distinguishes_transport_failure(fails):
    from langchain_core.messages import HumanMessage
    from app.infrastructure.llm.bounded_agent_model import BoundedAgentModel

    records = []
    failure = RuntimeError("provider unavailable")

    class Adapter:
        def office_binding_metadata(self):
            return {"model": "test", "max_output_tokens": 100}

        def complete_tool_turn(self, payload, *, timeout, usage_sink):
            usage_sink.update(prompt_tokens=7)
            if fails:
                raise failure
            return {"choices": [{"message": {"content": "unverified candidate"}}]}

    model = BoundedAgentModel(
        adapter_factory=Adapter, before_call=lambda: 10, record_call=records.append
    )
    if fails:
        with pytest.raises(RuntimeError) as caught:
            model._generate([HumanMessage(content="request")])
        assert caught.value is failure
    else:
        assert (
            model._generate([HumanMessage(content="request")]).generations[0].text
            == "unverified candidate"
        )
    assert len(records) == 1
    assert records[0]["status"] == ("failed" if fails else "completed")
    assert records[0]["usage"] == {"prompt_tokens": 7}
    assert records[0]["seconds"] >= 0


def test_all_published_entry_points_count_once_and_only_retain_safe_actual_usage():
    records = []
    token = scope(records)
    try:
        response = full_reply(text="PRIVATE_RESPONSE")
        response["usage"]["completion_tokens_details"] = {"reasoning_tokens": 4}
        response["choices"][0]["message"]["reasoning_content"] = "PRIVATE_REASONING"
        generator = adapter(client=FakeClient(response))
        generator.generate("PRIVATE_PROMPT", EVIDENCE)
        adapter(client=FakeClient(full_reply(text="{}")), purpose="attachment_analysis").complete(
            AttachmentSemanticCompletionRequest("verification_reduce", "PRIVATE_EVIDENCE", 64, 1000)
        )
        tool, _ = tool_model(response=reply())
        with model_call_role("main_loop"):
            tool.complete_tool_turn(tool_request(), timeout=1)
        stream = FakeClient(
            [
                {"choices": [{"delta": {"content": "A"}, "finish_reason": None}]},
                {"choices": [{"delta": {"content": "B"}, "finish_reason": "stop"}]},
                {"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 2}},
            ]
        )
        assert list(adapter(client=stream).stream_generate("PRIVATE_PROMPT", EVIDENCE)) == [
            "A",
            "B",
        ]
    finally:
        end_model_request_scope(token)
    assert [r["operation"] for r in records] == [
        "generate",
        "verification_reduce",
        "tool_turn",
        "stream_generate",
    ]
    assert [r["role"] for r in records] == ["downstream", "downstream", "main_loop", "downstream"]
    assert [r["total_tokens"] for r in records] == [30, 30, 80, 11]
    assert records[0]["reasoning_tokens"] == 4
    assert all(r["status"] == "completed" and r["usage_available"] for r in records)
    assert len({r["call_id"] for r in records}) == 4
    serialized = json.dumps(records)
    assert all(
        word not in serialized
        for word in ("PRIVATE_", "synthetic-secret", "headers", "messages", "content")
    )


def test_stream_fallback_counts_one_call_and_unknown_usage_is_not_zero_cost():
    records = []
    token = scope(records)
    try:
        response = full_reply()
        response.pop("usage")
        assert list(
            adapter(client=FakeClient(response), streaming=False).stream_generate("text", EVIDENCE)
        )
    finally:
        end_model_request_scope(token)
    assert len(records) == 1
    assert records[0]["usage_available"] is False
    assert "total_tokens" not in records[0]


def test_failure_retains_actual_usage_but_never_untrusted_error_payload():
    records = []
    response = full_reply(text="", reason="length")
    token = scope(records)
    try:
        with pytest.raises(LLMGenerationError):
            adapter(client=FakeClient(response), purpose="attachment_analysis").complete(
                AttachmentSemanticCompletionRequest("verification_reduce", "PRIVATE", 64, 1000)
            )
    finally:
        end_model_request_scope(token)
    assert records[0]["status"] == "failed"
    assert records[0]["finish_reason"] == "length"
    assert records[0]["total_tokens"] == 30
    assert "PRIVATE" not in json.dumps(records)


def test_request_deadline_caps_transport_and_rejects_late_response(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(time, "time", lambda: now[0])
    records = []

    class LateClient(FakeClient):
        def request_json(self, *args, **kwargs):
            value = super().request_json(*args, **kwargs)
            assert 0 < kwargs["timeout"] <= 2
            now[0] = 103.0
            return value

    token = scope(records, deadline=102.0)
    try:
        with pytest.raises(TimeoutError, match="DEADLINE"):
            adapter(client=LateClient(full_reply())).generate("text", EVIDENCE)
    finally:
        end_model_request_scope(token)
    assert len(records) == 1 and records[0]["status"] == "failed"
    assert records[0]["total_tokens"] == 30


def test_closed_request_rejects_late_worker_and_does_not_leak_to_next_request():
    entered, release = Event(), Event()
    records = []

    class BlockingClient(FakeClient):
        def request_json(self, *args, **kwargs):
            value = super().request_json(*args, **kwargs)
            entered.set()
            assert release.wait(2)
            return value

    token = scope(records)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(
            copy_context().run,
            adapter(client=BlockingClient(full_reply())).generate,
            "text",
            EVIDENCE,
        )
        assert entered.wait(2)
        assert len(records) == 1 and records[0]["status"] == "running"
        assert records[0]["usage_available"] is False and "total_tokens" not in records[0]
        end_model_request_scope(token)
        release.set()
        with pytest.raises(RuntimeError, match="SCOPE_CLOSED"):
            future.result(timeout=2)
    assert records[0]["status"] == "failed"
    next_records = []
    token = scope(next_records)
    try:
        adapter(client=FakeClient(full_reply())).generate("text", EVIDENCE)
    finally:
        end_model_request_scope(token)
    assert len(records) == len(next_records) == 1
    assert next_records[0]["status"] == "completed"


def test_late_accounting_update_never_changes_cancelled_run_status(harness):
    from app.application.orchestration import bounded_agent_online as online

    settings, principal, _ = harness
    store = online.store_for(settings)
    state, _ = store.bind(principal.user_id, request(), 300)
    run_id = state["run_id"]
    online.record_model_measurement(
        store, run_id, {"call_id": "one-call", "status": "running", "usage_available": False}
    )
    store.update(run_id, status="cancelled", error="agent_cancelled")
    online.record_model_measurement(
        store,
        run_id,
        {"call_id": "one-call", "status": "failed", "usage_available": True, "total_tokens": 5},
    )
    final = store.read(run_id)
    assert final["status"] == "cancelled" and final["error"] == "agent_cancelled"
    assert len(final["total_model_measurements"]) == 1
    assert final["total_model_measurements"][0]["total_tokens"] == 5
    assert final["files"] == [] and final["events"] == []


@pytest.mark.anyio
async def test_execute_scope_includes_preflight_and_verification_but_keeps_main_loop_counter(
    harness,
):
    from app.application.orchestration import bounded_agent_online as online

    settings, principal, _ = harness

    async def invoke():
        await asyncio.to_thread(
            adapter(
                client=FakeClient(full_reply(text="{}")), purpose="query_understanding"
            ).generate,
            "preflight",
            EVIDENCE,
        )

        async def events():
            yield wire({"type": "start", "request_id": "one"})
            await asyncio.to_thread(
                adapter(
                    client=FakeClient(full_reply(text="{}")), purpose="attachment_analysis"
                ).complete,
                AttachmentSemanticCompletionRequest(
                    "verification_reduce", "private evidence", 64, 1000
                ),
            )
            yield wire({"type": "done", "request_id": "one", "latency_ms": 1})

        return StreamingResponse(events())

    response = await online.submit(request(), principal, None, settings, None, invoke)
    run_id = response.headers["x-agent-run-id"]
    await online.JOBS[run_id]
    state = online.store_for(settings).read(run_id)
    assert state["status"] == "completed"
    assert state["model_calls"] == 0
    assert [r["purpose"] for r in state["total_model_measurements"]] == [
        "query_understanding",
        "attachment_analysis",
    ]
