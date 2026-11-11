"""Recoverable wire projections and state-based repeated-call controls."""

from copy import deepcopy
from datetime import date
import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.domain.agent_run.context_retention import (
    AgentContextLimit,
    TASK_STATE_MESSAGE_ID,
    execution_progress_fingerprint,
    invalid_tool_signature,
    project_tool_context,
    recover_tool_observation,
    tool_replay_decision,
    tool_signature,
)
from app.domain.model_access.tool_turn import ToolTurnRequestV1
from app.domain.tokens.estimator import estimate_messages_tokens
from app.infrastructure.llm.bounded_agent_model import BoundedAgentModel
from app.tests.test_bounded_chat_agent import (
    Adapter,
    request,
    run_agent,
    syntax_failure,
    table,
    until_stopped,
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


def history(count=150, chars=20):
    messages = [
        {"role": "system", "content": "Keep scope and every current user constraint."},
        {"role": "user", "content": "Read the authorized attachment; do not generate files."},
    ]
    for index in range(count):
        messages.extend(
            [
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": f"call-{index}",
                            "type": "function",
                            "function": {
                                "name": "read_attachment",
                                "arguments": json.dumps(
                                    {"attachment_ref": "owned", "chunk_ids": [f"chunk-{index}"]}
                                ),
                            },
                        }
                    ],
                },
                {
                    "role": "tool",
                    "tool_call_id": f"call-{index}",
                    "content": json.dumps(
                        {
                            "status": "completed",
                            "source_ref": "owned",
                            "source_version": "immutable-v1",
                            "read_chunks": [{"chunk_id": f"chunk-{index}", "text": "x" * chars}],
                            "no_new_content": False,
                        }
                    ),
                },
            ]
        )
    return {
        "model": "fake",
        "messages": messages,
        "max_tokens": 1000,
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "read_attachment",
                    "parameters": {"type": "object", "properties": {}},
                },
            }
        ],
    }


def test_revision_keeps_recent_read_and_can_recover_prior_source_text():
    payload = history(count=3, chars=1000)
    original = deepcopy(payload)
    projection = project_tool_context(payload, context_tokens=131072, compact_reads=True)
    assert projection.archived_call_ids == ("call-0", "call-1")
    assert payload == original and projection.payload["messages"][-1] == original["messages"][-1]
    assert (
        recover_tool_observation(original["messages"], "call-0")["observation"]["read_chunks"][0][
            "text"
        ]
        == "x" * 1000
    )
    ToolTurnRequestV1.model_validate(projection.payload)


def test_aged_review_preserves_revision_scope_and_unknown_without_certifying_it():
    payload = history(count=130)
    feedback = {
        "status": "revision_required",
        "rejected_documents": [{"candidate_index": 2, "reason": "unsupported scope"}],
        "missing_requirements": [{"requirement": "warranty", "status": "unknown"}],
        "allowed_source_refs": ["owned"],
        "coverage_document_indices": [2],
        "selected_source_locations": {"c1": {"source_version": "v1"}},
        "remaining_rows": [[3, 1]],
    }
    payload["messages"][3]["content"] = json.dumps(feedback)
    projected = project_tool_context(payload, context_tokens=None)
    archive = next(
        json.loads(m["content"])
        for m in projected.payload["messages"]
        if m.get("content", "").startswith('{"kind":"retained_tool_context"')
    )
    receipt = archive["observations"][0]
    for key, value in feedback.items():
        assert receipt[key] == value
    assert receipt["untrusted"] is True


@pytest.mark.anyio
async def test_step_links_graph_request_receipt_and_next_task_projection(tmp_path):
    from app.tests.test_bounded_chat_agent import monthly_query_result

    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            (
                "fixed_monthly_query",
                {
                    "rule_id": "sales_order_count",
                    "period_start": "2024-01-01",
                    "period_end_exclusive": "2024-02-01",
                },
            ),
            (None, {"content": "done"}),
        ],
        query=monthly_query_result,
    )
    assert not any(e.type == "error" for e in events)
    measurements = state["model_measurements"]
    assert len(measurements) == 2
    assert measurements[0]["step_id"] != measurements[1]["step_id"]
    receipt = next(m for m in state["transcript"] if m["type"] == "tool")
    assert (
        receipt["response_metadata"]["execution_receipt"]["step_id"] == measurements[0]["step_id"]
    )
    assert receipt["tool_call_id"] in measurements[1]["input_tool_call_ids"]
    projection = next(
        m for m in inputs[1]["messages"] if "current_task_state" in (m.get("content") or "")
    )
    value = json.loads(projection["content"].split("\n", 1)[1])
    assert value["original_request"] == state["payload"]["message"]
    assert value["completed_operation_refs"] == list(state["operations"])
    assert value["status"] != "completed"


def test_model_setup_failure_is_measured_and_does_not_become_completed():
    measurements = []

    def unavailable():
        raise RuntimeError("adapter unavailable")

    model = BoundedAgentModel(
        adapter_factory=unavailable, before_call=lambda: None, record_call=measurements.append
    )
    with pytest.raises(RuntimeError, match="adapter unavailable"):
        model.invoke("hello")
    assert len(measurements) == 1
    assert measurements[0]["status"] == "failed"
    assert measurements[0]["step_id"]


def test_provider_attempts_keep_step_identity_and_downstream_role_separate():
    from app.domain.observability.model_calls import (
        start_model_request_scope,
        end_model_request_scope,
        model_call_role,
        model_call_measurement,
    )

    measurements = []
    token = start_model_request_scope(
        record=measurements.append, check_live=lambda: None, deadline=None
    )
    try:
        with model_call_role("main_loop", step_id="main-step"):
            for _ in range(2):
                with model_call_measurement(
                    purpose="answer", operation="tool_turn", model="fake", streaming=False, usage={}
                ):
                    pass
        with model_call_role("downstream", step_id="main-step", stage_id="verify-operation"):
            with model_call_measurement(
                purpose="verify",
                operation="complete",
                model="fake",
                streaming=False,
                usage={"prompt_tokens": 10, "completion_tokens": 2},
            ):
                pass
    finally:
        end_model_request_scope(token)
    final = [m for m in measurements if m["status"] == "completed"]
    assert len({m["call_id"] for m in final}) == 3
    assert {m["step_id"] for m in final} == {"main-step"}
    assert [m["role"] for m in final] == ["main_loop", "main_loop", "downstream"]
    assert final[2]["business_stage_id"] == "verify-operation"
    assert not final[0]["usage_available"] and final[2]["total_tokens"] == 12


@pytest.mark.parametrize(
    "difference", [None, "source_ref", "source_version", "content_sha256", "text", "locator"]
)
def test_only_exact_same_version_read_overlap_is_projected_once(difference):
    payload = history(count=2)
    first = json.loads(payload["messages"][3]["content"])
    first.update(status="read", content_sha256="a" * 64, cumulative_read_scope="partial")
    first["read_chunks"] = [
        {"chunk_id": "c1", "text": "仅室内，18–25 ℃，不得用于运输。", "locator": {"page": 1}}
    ]
    second = deepcopy(first)
    if difference in {"text", "locator"}:
        second["read_chunks"][0][difference] = "仅室外" if difference == "text" else {"page": 2}
    elif difference:
        second[difference] = "different"
    second["read_chunks"].append({"chunk_id": "c2", "text": "未核实保修期限。"})
    payload["messages"][3]["content"] = json.dumps(first, ensure_ascii=False)
    payload["messages"][5]["content"] = json.dumps(second, ensure_ascii=False)
    original = deepcopy(payload)
    projection = project_tool_context(payload, context_tokens=131072)
    assert payload == original
    ToolTurnRequestV1.model_validate(projection.payload)
    results = [
        json.loads(m["content"]) for m in projection.payload["messages"] if m["role"] == "tool"
    ]
    assert results[-1] == second
    if difference is None:
        assert projection.archived_call_ids == ("call-0",)
        assert results[0]["read_chunks"][0]["text_from_tool_call_id"] == "call-1"
        assert "text" not in results[0]["read_chunks"][0]
        assert results[0]["cumulative_read_scope"] == "partial"
        assert recover_tool_observation(original["messages"], "call-0")["observation"] == first
    else:
        assert projection.archived_call_ids == () and results[0] == first


def test_over_256_messages_project_without_mutating_checkpoint_or_pairing():
    payload = history()
    original = deepcopy(payload)
    projection = project_tool_context(payload, context_tokens=262144)
    assert len(payload["messages"]) > 256 >= len(projection.payload["messages"])
    assert projection.archived_call_ids
    assert payload == original
    ToolTurnRequestV1.model_validate(projection.payload)
    for message in original["messages"][:2]:
        assert message in projection.payload["messages"]
    assert projection.payload["messages"][-2:] == original["messages"][-2:]
    call_id = projection.archived_call_ids[0]
    recovered = recover_tool_observation(original["messages"], call_id)
    assert recovered["status"] == "context_recovered"
    assert recovered["original_status"] == "completed"
    assert recovered["source_ref"] == "owned"
    assert recovered["observation"] == json.loads(
        next(
            item["content"] for item in original["messages"] if item.get("tool_call_id") == call_id
        )
    )


def test_model_window_pressure_is_measured_with_tools_and_output_reserve():
    payload = history(count=15, chars=5000)
    projection = project_tool_context(payload, context_tokens=10000)
    assert projection.archived_call_ids
    wire = json.dumps(projection.payload, ensure_ascii=False, separators=(",", ":"))
    assert estimate_messages_tokens([wire]) + 1000 + 2000 <= 10000
    ToolTurnRequestV1.model_validate(projection.payload)


def test_large_irreducible_latest_observation_stops_instead_of_truncating():
    payload = history(count=1, chars=40000)
    original = deepcopy(payload)
    with pytest.raises(AgentContextLimit) as exc:
        project_tool_context(payload, context_tokens=8192)
    assert exc.value.code == "AGENT_CONTEXT_LIMIT_REACHED"
    assert payload == original


@pytest.mark.parametrize("damage", ["undeclared", "orphan", "pending"])
def test_compaction_cannot_hide_invalid_or_pending_tool_history(damage):
    payload = history()
    if damage == "undeclared":
        payload["messages"][2]["tool_calls"][0]["function"]["name"] = "unapproved_sql"
    elif damage == "orphan":
        payload["messages"][3]["tool_call_id"] = "unknown-call"
    else:
        payload["messages"].pop()
    with pytest.raises(ValueError):
        project_tool_context(payload, context_tokens=262144)


def test_receipts_keep_failure_and_canonical_result_reference_without_rewriting_status():
    payload = history()
    payload["messages"][3]["content"] = json.dumps(
        {
            "status": "unavailable",
            "result_ref": {"artifact_id": "knowledge-result-1", "revision": 1},
            "reason_code": "EVIDENCE_INSUFFICIENT",
            "error": "No supported result in this scope",
            "coverage_reason_codes": ["REQUIREMENT_UNSUPPORTED"],
        }
    )
    projection = project_tool_context(payload, context_tokens=262144)
    archive = next(
        json.loads(item["content"])
        for item in projection.payload["messages"]
        if item.get("role") == "assistant"
        and isinstance(item.get("content"), str)
        and "retained_tool_context" in item["content"]
    )
    receipt = archive["observations"][0]
    assert receipt["status"] == "unavailable"
    assert receipt["result_ref"]["artifact_id"] == "knowledge-result-1"
    assert receipt["reason_code"] == "EVIDENCE_INSUFFICIENT"
    assert receipt["error"] == "No supported result in this scope"
    assert archive["not_new_evidence"] is True


def recorded(*, progress="p1", reused=False, status="completed", successful=True):
    return {
        "role": "tool",
        "content": json.dumps({"status": status, "source_ref": "owned"}),
        "execution_receipt": {
            "signature": tool_signature("read_attachment", {"attachment_ref": "owned"}),
            "progress_fingerprint": progress,
            "reused": reused,
            "executed_successfully": successful,
        },
    }


def test_no_progress_reuses_then_stops_by_unchanged_state_not_task_step_count():
    kwargs = {
        "tool_name": "read_attachment",
        "arguments": {"attachment_ref": "owned"},
        "progress_fingerprint": "p1",
    }
    assert tool_replay_decision([], **kwargs).action == "execute"
    decision = tool_replay_decision([recorded()], **kwargs)
    assert decision.action == "reuse" and decision.previous_content
    assert tool_replay_decision([recorded(), recorded(reused=True)], **kwargs).action == "stop"
    assert (
        tool_replay_decision(
            [recorded(reused=True)], **{**kwargs, "progress_fingerprint": "p2"}
        ).action
        == "execute"
    )
    assert (
        tool_replay_decision(
            [recorded(reused=True)], **{**kwargs, "arguments": {"attachment_ref": "other"}}
        ).action
        == "execute"
    )


def test_successful_side_effect_is_not_repeated_after_other_progress():
    decision = tool_replay_decision(
        [recorded()],
        tool_name="read_attachment",
        arguments={"attachment_ref": "owned"},
        progress_fingerprint="changed",
        side_effecting=True,
    )
    assert decision.action == "reuse"
    denied = tool_replay_decision(
        [recorded(status="denied", successful=False)],
        tool_name="read_attachment",
        arguments={"attachment_ref": "owned"},
        progress_fingerprint="changed",
    )
    assert denied.action == "stop" and denied.reason_code == "AGENT_AUTHORIZATION_DENIED"


def test_evidence_refusal_is_not_misreported_as_an_authorization_denial():
    receipt = recorded(status="refused", successful=False)
    receipt["content"] = json.dumps({"status": "refused", "reason_code": "EVIDENCE_INSUFFICIENT"})
    options = {
        "tool_name": "read_attachment",
        "arguments": {"attachment_ref": "owned"},
        "progress_fingerprint": "p1",
    }
    assert tool_replay_decision([receipt], **options).action == "reuse"
    receipt["execution_receipt"]["reused"] = True
    assert tool_replay_decision([receipt], **options).reason_code == "AGENT_NO_PROGRESS"
    receipt["content"] = json.dumps({"status": "refused", "authorization_outcome": "denied"})
    assert tool_replay_decision([receipt], **options).reason_code == "AGENT_AUTHORIZATION_DENIED"


def test_reused_native_error_keeps_its_tool_status():
    receipt = recorded(successful=False)
    receipt["content"] = "Native tool schema validation failed."
    receipt["execution_receipt"]["tool_status"] = "error"
    decision = tool_replay_decision(
        [receipt],
        tool_name="read_attachment",
        arguments={"attachment_ref": "owned"},
        progress_fingerprint="p1",
    )
    assert decision.action == "reuse" and decision.previous_status == "error"
    assert decision.previous_content == receipt["content"]


def test_malformed_call_identity_changes_do_not_disguise_identical_invalid_arguments():
    first = [
        {
            "name": "write_extracted_excel",
            "id": "attempt-1",
            "args": "{bad}",
            "error": "JSON invalid",
        }
    ]
    second = [{**first[0], "id": "attempt-2"}]
    assert invalid_tool_signature(first) == invalid_tool_signature(second)
    assert invalid_tool_signature(first) != invalid_tool_signature(
        [{**first[0], "args": "{other}"}]
    )


def test_progress_fingerprint_ignores_transport_ticks_but_tracks_new_verified_material():
    state = {
        "sources": {
            "owned": {
                "content_sha256": "a" * 64,
                "source_version": "v1",
                "read_chunks": {"c1": "read"},
            }
        },
        "operations": {},
        "files": [],
    }
    first = execution_progress_fingerprint(state)
    assert first == execution_progress_fingerprint({**state, "model_calls": 999, "updated_at": 99})
    state["sources"]["owned"]["read_chunks"]["c2"] = "new"
    assert first != execution_progress_fingerprint(state)
    assert first != execution_progress_fingerprint(state, evidence_refs=("new-evidence",))


def test_read_justification_and_chunk_order_cannot_disguise_the_same_execution():
    first = {"attachment_ref": "owned", "chunk_ids": ["c1", "c2"], "gap": {"missing": "old"}}
    second = {
        "attachment_ref": "owned",
        "chunk_ids": ["c2", "c1"],
        "gap": {"missing": "changed prose"},
    }
    assert tool_signature("read_attachment", first) == tool_signature("read_attachment", second)
    assert first["gap"]["missing"] == "old"
    assert tool_signature("read_attachment", first) != tool_signature(
        "read_attachment",
        {"attachment_ref": "owned", "chunk_ids": ["c3"]},
    )
    assert tool_signature("search_enterprise_knowledge", {"query": "original", "gap": "first"}) == (
        tool_signature("search_enterprise_knowledge", {"query": "original", "gap": "rephrased"})
    )
    assert tool_signature("search_enterprise_knowledge", {"query": "original"}) == (
        tool_signature("search_enterprise_knowledge", {"query": "different"})
    )
    assert tool_signature("search_enterprise_knowledge", {"goal_ids": ["goal:1"]}) != (
        tool_signature("search_enterprise_knowledge", {"goal_ids": ["goal:2"]})
    )
    assert tool_signature("search_enterprise_knowledge", {"goal_ids": ["goal:2", "goal:1"]}) == (
        tool_signature("search_enterprise_knowledge", {"goal_ids": ["goal:1", "goal:2"]})
    )
    for invalid in (None, ["goal:1", 2]):
        assert tool_signature("search_enterprise_knowledge", {"goal_ids": invalid}) != (
            tool_signature("search_enterprise_knowledge", {"goal_ids": ["goal:1"]})
        )  # Native schema feedback must remain reachable for invalid parameters.


def test_bridge_stops_oversized_current_requirements_before_provider_io():
    class SmallAdapter(Adapter):
        def office_binding_metadata(self):
            return {"model": "fake", "max_output_tokens": 1000, "context_tokens": 8192}

    adapter = SmallAdapter([(None, {"content": "must not be sent"})])
    measurements = []
    model = BoundedAgentModel(
        adapter_factory=lambda: adapter, before_call=lambda: None, record_call=measurements.append
    )
    with pytest.raises(AgentContextLimit):
        model.invoke("Current user request " + "x" * 50000)
    assert adapter.inputs == []
    assert measurements[-1]["status"] == "failed"


@pytest.mark.parametrize("tool_name", ["read_attachment", "fixed_monthly_query"])
def test_wire_keeps_completed_exchanges_before_mutable_step_context(tool_name):
    adapter = Adapter([(None, {"content": "done"})] * 2)
    seconds = iter((30, 20))
    needs_source_submission = tool_name == "read_attachment"
    model = BoundedAgentModel(
        adapter_factory=lambda: adapter,
        before_call=lambda: next(seconds),
        record_call=lambda _: None,
        require_source_submission=lambda: needs_source_submission,
    )
    tools = [
        {"type": "function", "function": {"name": tool_name, "parameters": {"type": "object"}}}
    ]

    def exchange(call_id):
        return [
            AIMessage(content="", tool_calls=[{"id": call_id, "name": tool_name, "args": {}}]),
            ToolMessage(content="Governed tool output " * 256, tool_call_id=call_id),
        ]

    original = [
        SystemMessage(content="Keep permission checks."),
        HumanMessage(content="Continue the task."),
        *exchange("call-1"),
    ]
    first_state = SystemMessage(id=TASK_STATE_MESSAGE_ID, content="State after the first tool")
    next_state = first_state.model_copy(update={"content": "State after the second tool"})
    model.invoke([*original, first_state], tools=tools)
    model.invoke([*original, next_state, *exchange("call-2")], tools=tools)

    first, second = (payload["messages"] for payload in adapter.inputs)
    stable_count = len(original) + (1 if needs_source_submission else 0)
    assert first[:stable_count] == second[:stable_count]
    assert [message["role"] for message in second[stable_count : stable_count + 2]] == [
        "assistant",
        "tool",
    ]
    assert first[stable_count]["content"] == first_state.content
    assert second[stable_count + 2]["content"] == next_state.content
    if needs_source_submission:
        assert "30.0 seconds" in first[-1]["content"] and "20.0 seconds" in second[-1]["content"]


@pytest.mark.anyio
async def test_productive_graph_crosses_256_messages_and_recovers_after_resume(
    tmp_path, monkeypatch
):
    class WindowAdapter(Adapter):
        def office_binding_metadata(self):
            return {"model": "fake", "max_output_tokens": 1000, "context_tokens": 262144}

    monkeypatch.setattr("app.tests.test_bounded_chat_agent.Adapter", WindowAdapter)
    calls = []

    async def query(rule, start, end):
        calls.append((rule, start, end))
        return {
            "columns": ["month", "count"],
            "rows": [[start[:7], 1]],
            "source_id": "synthetic_sales",
            "source_profile": "validation_snapshot",
            "period_start": start,
            "period_end_exclusive": end,
        }

    turns = []
    for index in range(132):
        start = date(2010 + index // 12, index % 12 + 1, 1)
        end = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
        turns.append(
            (
                "fixed_monthly_query",
                {
                    "rule_id": "sales_order_count",
                    "period_start": start.isoformat(),
                    "period_end_exclusive": end.isoformat(),
                },
            )
        )
    turns.append((None, RuntimeError("synthetic disconnect before final delivery")))
    req = request().model_copy(update={"message": "逐月查询获准订单数，不生成文件。"})
    state, inputs, events, agent = await run_agent(tmp_path, turns, query=query, chat_request=req)
    assert len(calls) == len(state["operations"]) == 132
    assert any(event.type == "error" for event in events)
    assert all(len(payload["messages"]) <= 256 for payload in inputs)
    assert any(
        "retained_tool_context" in item.get("content", "")
        for payload in inputs
        for item in payload["messages"]
        if item.get("content")
    )

    class ResumeAdapter(WindowAdapter):
        def complete_tool_turn(self, payload, **kwargs):
            result = super().complete_tool_turn(payload, **kwargs)
            for call in result["choices"][0]["message"].get("tool_calls", ()):
                call["id"] = "resume-" + call["id"]
            return result

    adapter = ResumeAdapter(
        [
            ("recover_tool_observation", {"call_id": "call-1"}),
            (None, {"content": "结束。"}),
        ]
    )
    agent.store.update(agent.run_id, resume=True, error=None)
    resumed = [
        event
        async for event in agent.stream(
            req,
            runtime=SimpleNamespace(resolve=lambda *args: adapter),
            sources=None,
            legacy=None,
            request_id_override="resumed",
        )
    ]
    assert len(calls) == 132
    recovered = [
        json.loads(item["content"])
        for item in adapter.inputs[-1]["messages"]
        if item.get("role") == "tool"
    ]
    assert any(
        item.get("status") == "context_recovered" and item.get("call_id") == "call-1"
        for item in recovered
    )
    assert not any(event.type == "error" for event in resumed)
    assert all(len(payload["messages"]) <= 256 for payload in adapter.inputs)


@pytest.mark.anyio
async def test_repeated_unavailable_call_stops_without_guessing_another_permission(tmp_path):
    calls = []

    async def forbidden_query(*args):
        calls.append(args)
        raise AssertionError("ungranted query must not execute")

    attempts = [
        (
            "fixed_monthly_query",
            {
                "rule_id": "ungranted",
                "period_start": "2025-01-01",
                "period_end_exclusive": "2025-02-01",
            },
        )
    ] * 4
    state, inputs, events, _ = await run_agent(
        tmp_path,
        attempts,
        query=forbidden_query,
        guard=lambda: [],
        chat_request=request().model_copy(update={"message": "查询获准订单数。"}),
    )
    assert calls == [] and len(inputs) == 3
    assert state["error"] == "AGENT_NO_PROGRESS"
    assert state["files"] == []
    assert any(event.type == "error" and event.code == "AGENT_NO_PROGRESS" for event in events)


@pytest.mark.anyio
async def test_successful_write_reuses_real_receipt_without_repeating_the_side_effect(
    tmp_path, monkeypatch
):
    import app.application.orchestration.bounded_chat_agent as module

    original = module.write_table_candidate
    writes = []

    def writer(*args, **kwargs):
        writes.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(module, "write_table_candidate", writer)
    state, _, events, _ = await run_agent(
        tmp_path,
        [
            ("write_extracted_excel", table()),
            ("write_extracted_excel", table()),
            (None, {"content": "完成。"}),
        ],
    )
    assert writes == [1] and len(state["files"]) == 1
    assert [item["outcome"] for item in state["tool_calls"]] == ["completed", "reused"]
    assert not any(event.type == "error" for event in events)


@pytest.mark.anyio
async def test_native_parameter_error_remains_correctable_in_the_same_graph(tmp_path):
    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            ("write_extracted_excel", table("x" * 32)),
            ("write_extracted_excel", table()),
            (None, {"content": "完成。"}),
        ],
    )
    assert len(inputs) == 3 and len(state["files"]) == 1
    assert not any(event.type == "error" for event in events)


@pytest.mark.anyio
async def test_replayed_native_error_is_not_relabelled_success_before_a_real_correction(tmp_path):
    state, _, events, _ = await run_agent(
        tmp_path,
        [
            ("write_extracted_excel", table("x" * 32)),
            ("write_extracted_excel", table("x" * 32)),
            ("write_extracted_excel", table()),
            (None, {"content": "完成。"}),
        ],
    )
    messages = [item for item in state["transcript"] if item["type"] == "tool"]
    assert messages[0]["status"] == messages[1]["status"] == "error"
    assert messages[0]["content"] == messages[1]["content"]
    assert messages[2]["status"] == "success"
    assert len(state["files"]) == 1 and not any(event.type == "error" for event in events)


@pytest.mark.anyio
async def test_identical_malformed_arguments_with_a_new_call_id_do_not_loop(tmp_path):
    from app.infrastructure.llm.model_access_generator import InvalidToolArgumentsError

    first = syntax_failure()
    second = InvalidToolArgumentsError(first.diagnostic.model_copy(update={"id": "new-attempt"}))
    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            ("write_extracted_excel", first),
            ("write_extracted_excel", second),
            ("write_extracted_excel", table()),
        ],
    )
    assert len(inputs) == 2 and state["files"] == []
    assert state["error"] == "AGENT_NO_PROGRESS"
    assert state["tool_calls"] == []
    assert any(event.type == "error" and event.code == "AGENT_NO_PROGRESS" for event in events)


@pytest.mark.anyio
async def test_corrected_malformed_arguments_are_allowed_and_cancellation_still_wins(tmp_path):
    state, _, events, _ = await run_agent(
        tmp_path / "corrected",
        [
            ("write_extracted_excel", syntax_failure()),
            ("write_extracted_excel", table()),
            (None, {}),
        ],
    )
    assert len(state["files"]) == 1 and not any(event.type == "error" for event in events)
    count = []

    async def query(rule, start, end):
        count.append(1)
        return {
            "columns": ["month", "count"],
            "rows": [["2025-01", 1]],
            "source_id": "synthetic_sales",
            "source_profile": "validation_snapshot",
            "period_start": start,
            "period_end_exclusive": end,
        }

    folder = tmp_path / "cancelled"
    state, inputs, events, _ = await run_agent(
        folder,
        until_stopped(
            folder,
            (
                "fixed_monthly_query",
                {
                    "rule_id": "sales_order_count",
                    "period_start": "2025-01-01",
                    "period_end_exclusive": "2025-02-01",
                },
            ),
            after=2,
            stop="cancelled",
        ),
        query=query,
    )
    assert len(inputs) == 2 and count == [1]
    assert state["status"] == "cancelled" and state["error"] == "AGENT_CANCELLED"
    assert any(event.type == "error" and event.code == "AGENT_CANCELLED" for event in events)
