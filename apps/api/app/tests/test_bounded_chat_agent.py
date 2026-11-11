import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
import time

import pytest

from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
from app.infrastructure.storage.bounded_agent_runs import AgentRunStore
from app.schemas.chat import ChatRequest
from app.tests._configuration_surface_fixtures import configuration_surface_path
from app.tests._retained_artifacts import retained_artifact


@pytest.fixture
def anyio_backend():
    return "asyncio"


def request(**values):
    return ChatRequest(
        message="整理清单，负责人待定。请生成Excel。",
        session_id="owned-session",
        client_correlation_id="original-request",
        expected_session_revision=0,
        **values,
    )


def setup(tmp_path, chat_request=None):
    store = AgentRunStore(tmp_path / "runs")
    state, _ = store.bind("owner", chat_request or request(), 300)
    return store, state["run_id"]


def test_same_request_replays_but_changed_input_conflicts(tmp_path):
    store, run = setup(tmp_path)
    assert store.bind("owner", request(), 300)[1] is False
    with pytest.raises(ValueError, match="input_conflict"):
        store.bind("owner", request().model_copy(update={"message": "different"}), 300)
    with pytest.raises(ValueError, match="session_run_in_progress"):
        store.bind("owner", request().model_copy(update={"client_correlation_id": "another"}), 300)
    assert AgentRunStore(store.root).read(run)["model_calls"] == 0


def test_new_transport_negotiation_does_not_rebind_old_task(tmp_path):
    store, run = setup(tmp_path)
    store.change(run, lambda s: s["payload"].pop("verified_section_stream_version", None))
    changed = request().model_copy(
        update={"verified_section_stream_version": "verified-section-stream.v1"}
    )
    assert store.bind("owner", changed, 300)[1] is False


def test_model_accounting_deadline_and_cancel_survive_restart(tmp_path):
    store, run = setup(tmp_path)
    deadline = store.read(run)["deadline"]
    assert deadline is None
    assert store.reserve_model(run) is None
    for _ in range(11):
        store.reserve_model(run)
    restarted = AgentRunStore(store.root)
    assert restarted.read(run)["model_calls"] == 12
    restarted.reserve_model(run)
    assert restarted.read(run)["model_calls"] == 13 and restarted.read(run)["deadline"] == deadline
    store.update(run, status="cancelled")
    with pytest.raises(RuntimeError, match="CANCELLED"):
        store.reserve_model(run)
    store.update(run, status="failed", deadline=time.time() - 1)
    with pytest.raises(TimeoutError):
        store.reserve_model(run)


def test_model_without_execution_deadline_keeps_published_output_budget():
    from app.infrastructure.llm.bounded_agent_model import BoundedAgentModel

    class CapturingAdapter(Adapter):
        def office_binding_metadata(self):
            return {"model": "deepseek-v4-pro", "max_output_tokens": 32768}

        def complete_tool_turn(self, payload, **kwargs):
            self.options = kwargs
            return super().complete_tool_turn(payload, **kwargs)

    adapter = CapturingAdapter([(None, {"content": "done"})])
    model = BoundedAgentModel(
        adapter_factory=lambda: adapter,
        before_call=lambda: None,
        record_call=lambda _: None,
        require_source_submission=lambda: True,
    )
    model.invoke(
        "Read the source",
        tools=[
            {
                "type": "function",
                "function": {
                    "name": "read_attachment",
                    "description": "Read authorized source",
                    "parameters": {"type": "object", "properties": {}},
                },
            }
        ],
    )
    assert adapter.options["timeout"] is None
    assert adapter.inputs[0]["max_tokens"] == 32768
    assert not any(
        "Execution time remaining" in message.get("content", "")
        for message in adapter.inputs[0]["messages"]
    )


class Adapter:
    def __init__(self, turns):
        self.turns = iter(turns)
        self.inputs = []

    def office_binding_metadata(self):
        return {"model": "fake", "max_output_tokens": 1000}

    def complete_tool_turn(self, payload, **kwargs):
        from app.domain.model_access.tool_turn import ToolTurnRequestV1

        ToolTurnRequestV1.model_validate(payload)
        self.inputs.append(payload)
        name, args = next(self.turns)
        if isinstance(args, Exception):
            raise args
        message = (
            {"role": "assistant", "content": args.get("content", "完成")}
            if name is None
            else {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": f"call-{len(self.inputs)}",
                        "type": "function",
                        "function": {
                            "name": name,
                            "arguments": json.dumps(args, ensure_ascii=False),
                        },
                    }
                ],
            }
        )
        return {"choices": [{"message": message}]}


def until_stopped(tmp_path, turn, *, after, stop):
    """Script fresh turns when needed, changing only the journal's real stop condition."""
    count = 0
    while True:
        count += 1
        if count == after:
            store = AgentRunStore(tmp_path / "runs")
            run = store.list("owner", "owned-session")[0]["run_id"]
            if stop == "cancelled":
                store.update(run, status="cancelled")
            else:
                store.update(run, deadline=time.time() - 1)
        yield turn(count) if callable(turn) else turn


def monthly_query_turn(ordinal):
    """Each turn requests another granted month, rather than repeating a failed action."""
    start = date(2024 + (ordinal - 1) // 12, (ordinal - 1) % 12 + 1, 1)
    end = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
    return (
        "fixed_monthly_query",
        {
            "rule_id": "sales_order_count",
            "period_start": start.isoformat(),
            "period_end_exclusive": end.isoformat(),
        },
    )


async def monthly_query_result(rule, start, end):
    return {
        "columns": ["month", "count"],
        "rows": [[start[:7], 1]],
        "source_id": "synthetic_sales",
        "source_profile": "validation_snapshot",
        "period_start": start,
        "period_end_exclusive": end,
    }


def table(sheet="事项", source="user-input"):
    return {
        "table": {
            "sheet_name": sheet,
            "columns": ["事项", "负责人"],
            "rows": [
                {
                    "source_ref": source,
                    "quote": "整理清单，负责人待定。",
                    "values": ["整理清单", None],
                }
            ],
        }
    }


async def run_agent(
    tmp_path,
    turns,
    *,
    read=None,
    query=None,
    delegate=None,
    read_manifest=None,
    read_generated_tables=lambda ref: (),
    chat_request=None,
    guard=None,
    request_id_override="test-request",
    knowledge_selection_enabled=False,
):
    chat_request = chat_request or request()
    store, run = setup(tmp_path, chat_request)
    adapter = Adapter(turns)
    bindings = []
    agent = BoundedChatAgent(
        store=store,
        run_id=run,
        guard=guard
        or (lambda: [{"rule_id": "sales_order_count", "display_name": "订单数"}] if query else []),
        query=query,
        read_sources=read or (lambda: ()),
        read_manifest=read_manifest,
        read_generated_tables=read_generated_tables,
        bind_sources=bindings.append,
        knowledge_selection_enabled=knowledge_selection_enabled,
    )

    async def legacy(*args, **kwargs):
        raise AssertionError("unexpected legacy invocation")
        yield

    events = [
        e
        async for e in agent.stream(
            chat_request,
            runtime=SimpleNamespace(resolve=lambda *a: adapter),
            sources=None,
            legacy=delegate or legacy,
            request_id_override=request_id_override,
        )
    ]
    return store.read(run), adapter.inputs, events, agent


@pytest.mark.anyio
@pytest.mark.parametrize(
    "query,expected_context",
    [
        ("把上面的行动建议整理为表格。", True),
        (
            "回到上面对《视频总结.docx》的完整分析，把其中的可执行原文方法和补充建议一并整理成 Excel 行动清单。",
            True,
        ),
        ("根据文档上面对项目的完整分析计算成本。", False),
    ],
)
async def test_prior_output_reference_designates_existing_history_without_copying_its_content(
    tmp_path, query, expected_context
):
    old = "原文观点与明确补充建议均需保留。"
    original = request().model_dump()
    original.update(
        message=query,
        history=[{"role": "user", "content": "分析材料。"}, {"role": "assistant", "content": old}],
    )
    state, inputs, events, _ = await run_agent(
        tmp_path,
        [(None, {"content": "格式说明"})],
        chat_request=ChatRequest.model_validate(original),
    )
    messages = inputs[0]["messages"]
    previous = next(i for i, m in enumerate(messages) if m["role"] == "assistant")
    assert (messages[previous + 1]["role"] == "system") is expected_context
    assert (
        any("input being transformed" in m.get("content", "") for m in messages) is expected_context
    )
    assert sum(old in (m.get("content") or "") for m in messages) == 1
    assert state["model_calls"] == 1 and state["tool_calls"] == []


@pytest.mark.anyio
async def test_real_graph_passes_read_result_into_write_and_generates_exact_file(tmp_path):
    source = SimpleNamespace(
        source_id="attachment",
        text="整理清单，负责人待定。",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "attachment"}),
            ("write_extracted_excel", table(source="attachment")),
            (None, {}),
        ],
        read=lambda: [source],
        chat_request=request(attachment_refs=["attachment"]),
    )
    assert state["model_calls"] == 3 and len(state["files"]) == 1
    assert any(m["role"] == "tool" and "整理清单" in m["content"] for m in inputs[1]["messages"])
    assert state["files"][0]["rows"] == [["整理清单", "待确认"]]
    assert state["execution_progress"]["status"] == "completed"
    assert not any(e.type == "error" for e in events)


@pytest.mark.anyio
@pytest.mark.parametrize("model_id", ["deepseek-flash", "deepseek-v4-pro", "legacy-model"])
async def test_source_submission_choice_preserves_model_tool_selection_and_final_answer(
    tmp_path, monkeypatch, model_id
):
    monkeypatch.setattr(
        Adapter,
        "office_binding_metadata",
        lambda self: {"model": model_id, "max_output_tokens": 1000},
    )
    source = SimpleNamespace(
        source_id="attachment",
        text="整理清单，负责人待定。",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "attachment"}),
            ("write_extracted_excel", table(source="attachment")),
            (None, {}),
        ],
        read=lambda: [source],
    )
    assert "tool_choice" not in inputs[0]
    assert inputs[1].get("tool_choice") == (
        "required" if model_id.startswith("deepseek-") else None
    )
    assert not any("main model calls remain" in m.get("content", "") for m in inputs[1]["messages"])
    assert "tool_choice" not in inputs[2]
    assert state["model_calls"] == 3 and len(state["files"]) == 1
    assert not any(event.type == "error" for event in events)


@pytest.mark.anyio
async def test_invalid_parameters_reach_next_turn_without_side_effects(tmp_path):
    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            ("write_extracted_excel", table("bad/name")),
            ("write_extracted_excel", table()),
            (None, {}),
        ],
    )
    errors = [m for m in inputs[1]["messages"] if m["role"] == "tool"]
    assert json.loads(errors[0]["content"])["side_effects"] is False
    assert len(state["files"]) == 1 and state["model_calls"] == 3
    assert [t["outcome"] for t in state["tool_calls"]][-1] == "completed"


def syntax_failure(name="write_extracted_excel"):
    from app.domain.model_access.tool_turn import ToolArgumentSyntaxDiagnosticV1
    from app.infrastructure.llm.model_access_generator import InvalidToolArgumentsError

    return InvalidToolArgumentsError(
        ToolArgumentSyntaxDiagnosticV1(
            name=name,
            id="malformed-call",
            arguments='{"table":}}',
            error="Expecting value; line 1, column 10, position 9",
        )
    )


@pytest.mark.anyio
async def test_malformed_arguments_return_to_same_graph_without_execution(tmp_path):
    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            ("write_extracted_excel", syntax_failure()),
            ("write_extracted_excel", table()),
            (None, {}),
        ],
    )
    assert state["model_calls"] == 3 and len(state["files"]) == 1
    assert len(state["tool_calls"]) == 1
    feedback = inputs[1]["messages"]
    assert feedback[-1]["role"] == "user" and "not executed" in feedback[-1]["content"]
    assert any("malformed-call" in message.get("content", "") for message in feedback)
    assert not any(message.get("tool_calls") for message in feedback)
    assert not any("bounded_tool_arguments_invalid" in message for message in feedback)
    assert state["model_measurements"][0]["invalid_tool_arguments"] is True
    assert not any(event.type == "error" for event in events)


@pytest.mark.anyio
async def test_productive_queries_continue_until_real_deadline(tmp_path):
    state, inputs, events, _ = await run_agent(
        tmp_path,
        until_stopped(tmp_path, monthly_query_turn, after=7, stop="deadline"),
        query=monthly_query_result,
        chat_request=request().model_copy(update={"message": "逐月查询2024年订单数，不生成文件。"}),
    )
    assert state["model_calls"] == len(inputs) == 7
    assert state["files"] == [] and len(state["tool_calls"]) == len(state["operations"]) == 6
    assert [item["rows"] for item in state["operations"].values()] == [
        [[f"2024-{month:02d}", 1]] for month in range(1, 7)
    ]
    assert all(item["outcome"] == "completed" for item in state["tool_calls"])
    assert state["error"] == "AGENT_DEADLINE_EXCEEDED"
    assert any(event.type == "error" for event in events)


@pytest.mark.anyio
@pytest.mark.parametrize("stop", ["cancelled", "deadline"])
async def test_malformed_response_cannot_retry_after_cancel_or_deadline(tmp_path, stop):
    store, run = setup(tmp_path)

    class StoppedAdapter(Adapter):
        def complete_tool_turn(self, payload, **kwargs):
            self.inputs.append(payload)
            if stop == "cancelled":
                store.update(run, status="cancelled")
            else:
                store.update(run, deadline=time.time() - 1)
            raise syntax_failure()

    adapter = StoppedAdapter([])
    agent = BoundedChatAgent(
        store=store,
        run_id=run,
        guard=lambda: [],
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda ref: None,
    )

    async def legacy(*args, **kwargs):
        raise AssertionError("unexpected delegated call")
        yield

    events = [
        event
        async for event in agent.stream(
            request(),
            runtime=SimpleNamespace(resolve=lambda *a: adapter),
            sources=None,
            legacy=legacy,
            request_id_override="test-request",
        )
    ]
    state = store.read(run)
    assert len(adapter.inputs) == state["model_calls"] == 1
    assert state["files"] == [] and state["tool_calls"] == []
    assert any(event.type == "error" for event in events)


@pytest.mark.anyio
async def test_export_reuses_verified_file_and_refuses_changed_values(tmp_path):
    state, _, _, agent = await run_agent(tmp_path, [("write_extracted_excel", table()), (None, {})])
    path = agent.store.path(agent.run_id) / "extracted.xlsx"
    before = path.stat().st_mtime_ns
    agent.export(
        "extracted",
        "事项",
        ["事项", "负责人"],
        [["整理清单", "待确认"]],
        [("user-input", "原文摘录", 1)],
    )
    assert path.stat().st_mtime_ns == before
    with pytest.raises(ValueError, match="CONTENT_CONFLICT"):
        agent.export("extracted", "事项", ["事项", "负责人"], [["另一个事项", "待确认"]])


@pytest.mark.anyio
async def test_disjoint_periods_preserve_all_rows_in_one_table_and_download(tmp_path):
    calls = []

    async def query(rule, start, end):
        calls.append((rule, start, end))
        return {
            "columns": ["month", "count"],
            "rows": [[start[:7], 10]],
            "source_id": "sales",
            "source_profile": "validation_snapshot",
            "period_start": start,
            "period_end_exclusive": end,
        }

    periods = [
        {"period_start": "2025-01-01", "period_end_exclusive": "2025-04-01"},
        {"period_start": "2025-07-01", "period_end_exclusive": "2025-10-01"},
    ]
    state, _, events, _ = await run_agent(
        tmp_path,
        [
            (
                "fixed_monthly_query",
                {"rule_id": "sales_order_count", "periods": periods, "excel": True},
            ),
            (None, {}),
        ],
        query=query,
        chat_request=request().model_copy(
            update={"message": "查询两个季度的月度订单数，用表格展示并导出Excel。"}
        ),
    )
    assert len(calls) == 2 and state["model_calls"] == 2
    text = "".join(e.content for e in events if e.type == "answer_delta")
    assert text.count("| month | count |") == 1
    assert "| 2025-01 | 10 |" in text and "| 2025-07 | 10 |" in text
    assert len(state["files"]) == 1 and state["files"][0]["rows"] == [
        ["2025-01", 10],
        ["2025-07", 10],
    ]


@pytest.mark.anyio
@pytest.mark.parametrize("read_order", ["before_query", "after_query", "unread"])
async def test_verified_metric_does_not_complete_a_pending_attachment(tmp_path, read_order):
    source = SimpleNamespace(
        source_id="attachment",
        text="到货后五天内验收。",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    chat = request(attachment_refs=["attachment"]).model_copy(
        update={
            "message": "查一月份订单数，并分析附件里的验收要求。",
            "execution_progress_version": "execution-task-progress.v2",
        }
    )
    read = ("read_attachment", {"attachment_ref": "attachment"})
    turns = [monthly_query_turn(1)]
    if read_order != "unread":
        turns.insert(0 if read_order == "before_query" else 1, read)
    turns.append((None, {"content": "未经核验的验收期限"}))
    state, _, events, _ = await run_agent(
        tmp_path, turns, chat_request=chat, read=lambda: [source], query=monthly_query_result
    )

    answer = "".join(event.content for event in events if event.type == "answer_delta")
    assert "2024-01" in answer and "所选附件尚未全部完成核验交付" in answer
    assert "未经核验的验收期限" not in answer
    assert state["execution_progress"]["status"] == "limited"
    assert any(
        event.type == "warning" and event.code == "AGENT_ATTACHMENT_DELIVERY_PENDING"
        for event in events
    )
    assert not any(event.type == "error" for event in events)


@pytest.mark.anyio
async def test_read_without_write_uses_grounded_attachment_delivery(tmp_path):
    from app.schemas.events import AnswerDeltaEvent, DoneEvent

    source = SimpleNamespace(
        source_id="attachment",
        text="original cells",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    calls = []

    async def delegate(request, **kwargs):
        calls.append(kwargs["attachment_capability"])
        yield AnswerDeltaEvent(content="verified original cells")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    state, _, events, _ = await run_agent(
        tmp_path,
        [("read_attachment", {"attachment_ref": "attachment"}), (None, {})],
        read=lambda: [source],
        delegate=delegate,
    )
    assert calls == [True] and state["delegation"] == "attachment"
    assert [e.content for e in events if e.type == "answer_delta"] == ["verified original cells"]


@pytest.mark.anyio
@pytest.mark.parametrize("owned", [True, False])
async def test_submission_before_read_recovers_only_for_authorized_source(tmp_path, owned):
    from app.schemas.events import AnswerDeltaEvent, DoneEvent

    source = SimpleNamespace(
        source_id="attachment",
        text="材料原文。",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    proposal = {
        "claims": [
            {
                "source_refs": ["attachment"],
                "document": {"slot": "conclusion", "body": "材料原文。"},
            }
        ]
    }
    received = []

    async def delegate(request, **kwargs):
        received.append(kwargs["attachment_analysis_draft"])
        yield AnswerDeltaEvent(content="核验后的答案")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            ("submit_attachment_analysis", {"draft": proposal}),
            ("read_attachment", {"attachment_ref": "attachment"}),
            ("submit_attachment_analysis", {"draft": proposal}),
        ],
        read=lambda: [source] if owned else [],
        delegate=delegate,
    )
    if owned:
        assert state["model_calls"] == 3 and len(received) == 1
        assert any("read_required" in m.get("content", "") for m in inputs[1]["messages"])
        assert not any(event.type == "error" for event in events)
    else:
        assert len(inputs) == 1 and received == []
        assert state["error"] == "AGENT_ATTACHMENT_OUT_OF_SCOPE"


def test_recorded_business_drafts_identify_actual_finding_limit_without_echoing_content():
    from pydantic import ValidationError
    from app.application.orchestration.bounded_chat_agent import tool_validation_feedback
    from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1

    state_path = Path(__file__).resolve().parents[4] / (
        "tests/dsh_comparison_runtime/ws/data/bounded-chat-runs/"
        "7cac4ae6157c09ac67d3a95420b4b875f7dc5014746cb6badbe9fcfd1aeb3460/state.json"
    )
    recorded = json.loads(retained_artifact(state_path).read_text(encoding="utf-8"))
    drafts = [
        call["args"]["draft"]
        for message in recorded["transcript"]
        for call in message.get("tool_calls", [])
        if call["name"] == "submit_attachment_analysis"
    ]
    assert len(drafts) == 7  # Main calls 3..9; main 2 had invalid JSON, not a candidate DTO.
    failures = []
    for draft in drafts[:-1]:
        with pytest.raises(ValidationError) as exc:
            AttachmentAnalysisDraftV1.model_validate(draft)
        feedback = json.loads(tool_validation_feedback(exc.value))
        failures.append(feedback["errors"])
        assert all("input" not in error and "ctx" not in error for error in feedback["errors"])
        assert draft["claims"][0]["document"]["body"] not in json.dumps(
            feedback, ensure_ascii=False
        )
    assert failures[0][0]["type"] == "string_too_long"
    assert failures[0][0]["loc"] == ["claims", 3, "document", "body"]
    for errors, count in zip(failures[1:], [12, 12, 11, 10, 9], strict=True):
        assert (
            f"claims[document.slot=finding]: actual={count}, minimum=0, maximum=8"
            in errors[0]["msg"]
        )
        assert "document.slot=recommendation" not in errors[0]["msg"]
    assert len(AttachmentAnalysisDraftV1.model_validate(drafts[-1]).claims) == 11
    # This is actual recorded argument replay, not evidence of improved model behaviour.


@pytest.mark.anyio
@pytest.mark.parametrize(
    "topic,source_refs", [("设备巡检", ["attachment"]), ("课程回顾", ["attachment", "second"])]
)
async def test_slot_limit_feedback_drives_complete_resubmission_without_deleting_recommendations(
    tmp_path, topic, source_refs
):
    from app.schemas.events import AnswerDeltaEvent, DoneEvent

    sources = [
        SimpleNamespace(
            source_id=ref,
            text=f"{topic}原文。",
            content_sha256="a" * 64,
            text_sha256="b" * 64,
            source_version="1",
        )
        for ref in source_refs
    ]

    def claim(slot, body):
        return {
            "source_refs": source_refs,
            "document": {
                "slot": slot,
                "body": body,
                **({"title": topic} if slot == "finding" else {}),
                **({"audience": "读者"} if slot == "recommendation" else {}),
            },
        }

    valid = [claim("conclusion", topic), claim("overview", topic)]
    suggestions = [
        claim("recommendation", "补充记录以便确认。"),
        claim("recommendation", "建立后续清单。"),
    ]
    invalid = {"claims": valid + [claim("finding", f"原文片段{i}") for i in range(9)] + suggestions}
    repaired = {"claims": valid + [claim("finding", "综合原文片段0至8。")] + suggestions}
    captured = []

    async def delegate(request, **kwargs):
        captured.append(kwargs["attachment_analysis_draft"])
        yield AnswerDeltaEvent(content="受控交付，不代表真实模型核验")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            *(("read_attachment", {"attachment_ref": ref}) for ref in source_refs),
            ("submit_attachment_analysis", {"draft": invalid}),
            ("submit_attachment_analysis", {"draft": repaired}),
        ],
        read=lambda: sources,
        delegate=delegate,
    )
    returned_feedback = next(
        message["content"]
        for message in reversed(inputs[len(source_refs) + 1]["messages"])
        if message["role"] == "tool"
    )
    feedback = json.loads(returned_feedback)
    assert feedback["errors"][0]["loc"] == ["draft"]
    assert "actual=9, minimum=0, maximum=8" in feedback["errors"][0]["msg"]
    assert "Preserve valid fields" in feedback["next_action"]
    assert "原文片段" not in returned_feedback
    assert feedback["side_effects"] is False
    assert len(captured) == 1
    assert [c.document.body for c in captured[0].claims if c.document.slot == "recommendation"] == [
        "补充记录以便确认。",
        "建立后续清单。",
    ]
    assert sum(t["name"] == "read_attachment" for t in state["tool_calls"]) == len(source_refs)
    assert not any(event.type == "error" for event in events)
    schema = next(
        t["function"]["parameters"]
        for t in inputs[0]["tools"]
        if t["function"]["name"] == "submit_attachment_analysis"
    )
    assert "finding count 0..8" in json.dumps(schema)


def test_slot_feedback_reports_all_violated_groups_and_keeps_brief_and_record_paths():
    from pydantic import ValidationError
    from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1

    with pytest.raises(ValidationError) as exc:
        AttachmentAnalysisDraftV1.model_validate(
            {
                "claims": [
                    {
                        "source_refs": ["attachment"],
                        "document": {
                            "slot": "recommendation",
                            "audience": "读者",
                            "body": f"建议{i}",
                        },
                    }
                    for i in range(13)
                ]
            }
        )
    error = str(exc.value)
    for slot, actual, minimum, maximum in [("recommendation", 13, 0, 12)]:
        assert (
            f"claims[document.slot={slot}]: actual={actual}, minimum={minimum}, maximum={maximum}"
            in error
        )
    brief = {
        "claims": [
            {"source_refs": ["attachment"], "document": {"slot": "conclusion", "body": "短答"}}
        ]
    }
    assert len(AttachmentAnalysisDraftV1.model_validate(brief).claims) == 1
    record = {
        "source_refs": ["attachment"],
        "statement_kind": "fact",
        "source_type_column": 0,
        "record_set": {
            "title": "记录",
            "columns": ["来源", "记录"],
            "rows": [["原文明确", "已记载"]],
        },
    }
    assert len(AttachmentAnalysisDraftV1.model_validate({"claims": [record]}).claims) == 1
    rows = {
        **record,
        "record_set": {**record["record_set"], "rows": record["record_set"]["rows"] * 17},
    }
    accepted = AttachmentAnalysisDraftV1.model_validate({"claims": [rows, rows]})
    assert sum(len(c.record_set.rows) for c in accepted.claims) == 34


@pytest.mark.anyio
@pytest.mark.parametrize("corrected", [True, False])
async def test_long_free_answer_returns_to_original_graph_for_structured_submission(
    tmp_path, corrected
):
    from app.schemas.events import AnswerDeltaEvent, DoneEvent

    long_answer = "未经核验的长正文。" * 300
    source = SimpleNamespace(
        source_id="attachment",
        text="原文建议练习复述。",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    received = []

    async def delegate(request, **kwargs):
        received.append(kwargs["attachment_analysis_draft"])
        yield AnswerDeltaEvent(content="核验后的结构化结果")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    from itertools import chain

    turns = (
        [
            ("read_attachment", {"attachment_ref": "attachment"}),
            (None, {"content": long_answer}),
            (
                "submit_attachment_analysis",
                {
                    "draft": {
                        "claims": [
                            {
                                "source_refs": ["attachment"],
                                "document": {"slot": "conclusion", "body": "材料建议练习复述。"},
                            }
                        ]
                    }
                },
            ),
        ]
        if corrected
        else chain(
            [("read_attachment", {"attachment_ref": "attachment"})],
            until_stopped(tmp_path, (None, {"content": long_answer}), after=4, stop="deadline"),
        )
    )
    state, inputs, events, _ = await run_agent(
        tmp_path, turns, read=lambda: [source], delegate=delegate
    )
    assert state["model_calls"] == len(inputs) == (3 if corrected else 5)
    assert any(
        message["role"] == "user" and "Call submit_attachment_analysis" in message["content"]
        for message in inputs[2]["messages"]
    )
    assert sum(t["name"] == "read_attachment" for t in state["tool_calls"]) == 1
    assert any(
        op.get("reason_code") == "AGENT_ANALYSIS_FORMAT_INVALID"
        for op in state["execution_progress"]["operations"]
    )
    delivered = [event.content for event in events if event.type == "answer_delta"]
    assert delivered == (["核验后的结构化结果"] if corrected else [])
    assert len(received) == (1 if corrected else 0)
    if not corrected:
        assert state["error"] == "AGENT_DEADLINE_EXCEEDED"


@pytest.mark.anyio
@pytest.mark.parametrize("disposition,expected", [("reject", "failed"), ("clarify", "completed")])
async def test_delegated_terminal_route_preserves_rejection_without_error_event(
    tmp_path, disposition, expected
):
    from app.schemas.events import AnswerDeltaEvent, DoneEvent, RouteEvent

    async def delegate(request, **kwargs):
        yield RouteEvent(
            route="clarify",
            reason="ATTACHMENT_PRIMARY_FAILED",
            flags={"route_plan_disposition": disposition},
        )
        yield AnswerDeltaEvent(content="请查看交付说明")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    state, _, events, _ = await run_agent(tmp_path, [("existing_runtime", {})], delegate=delegate)
    assert state["execution_progress"]["status"] == expected
    assert state["files"] == []
    assert any(e.type == "route" for e in events)


@pytest.mark.anyio
async def test_real_graph_can_recover_beyond_old_call_and_recursion_limits(tmp_path):
    state, inputs, events, _ = await run_agent(
        tmp_path,
        [monthly_query_turn(month) for month in range(1, 9)]
        + [
            ("write_extracted_excel", table("bad/name")),
            ("write_extracted_excel", table()),
            (None, {}),
        ],
        query=monthly_query_result,
        chat_request=request().model_copy(
            update={
                "message": "整理清单，负责人待定。请逐月查询2024年1至8月订单数，并把前述清单生成Excel。"
            }
        ),
    )
    assert state["model_calls"] == len(inputs) == 11
    assert len(state["files"]) == 1 and state["files"][0]["rows"] == [["整理清单", "待确认"]]
    queries = [item for item in state["operations"].values() if "source_id" in item]
    assert [item["rows"] for item in queries] == [
        [[f"2024-{month:02d}", 1]] for month in range(1, 9)
    ]
    assert not any(e.type == "error" for e in events)
    # Actual new observations carry the task past the old limit before a real correction.
    for month, payload in enumerate(inputs[1:9], 1):
        assert any(
            m["role"] == "tool" and f"2024-{month:02d}-01" in m.get("content", "")
            for m in payload["messages"]
        )
    assert any(
        m["role"] == "tool" and "invalid_parameters" in m.get("content", "")
        for m in inputs[9]["messages"]
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "stop,expected", [("cancelled", "AGENT_CANCELLED"), ("deadline", "AGENT_DEADLINE_EXCEEDED")]
)
async def test_productive_queries_cannot_call_after_cancellation_or_deadline(
    tmp_path, stop, expected
):
    state, inputs, events, _ = await run_agent(
        tmp_path,
        until_stopped(tmp_path, monthly_query_turn, after=8, stop=stop),
        query=monthly_query_result,
        chat_request=request().model_copy(update={"message": "逐月查询2024年订单数，不生成文件。"}),
    )
    assert state["model_calls"] == len(inputs) == 8 and state["files"] == []
    assert len(state["tool_calls"]) == len(state["operations"]) == 7
    assert [item["rows"] for item in state["operations"].values()] == [
        [[f"2024-{month:02d}", 1]] for month in range(1, 8)
    ]
    assert all(item["outcome"] == "completed" for item in state["tool_calls"])
    assert state["error"] == expected
    assert any(e.type == "error" for e in events)


@pytest.mark.anyio
async def test_export_failure_resume_reuses_query_result_and_original_checkpoint(
    tmp_path, monkeypatch
):
    import app.application.orchestration.bounded_chat_agent as module

    original = module.write_table_candidate
    writes = []
    queries = []

    def writer(*args, **kwargs):
        writes.append(1)
        if len(writes) == 1:
            raise OSError("temporary output failure")
        return original(*args, **kwargs)

    monkeypatch.setattr(module, "write_table_candidate", writer)

    async def query(rule, start, end):
        queries.append(1)
        return {
            "columns": ["month", "count"],
            "rows": [["2025-01", 10]],
            "source_id": "sales",
            "source_profile": "validation_snapshot",
            "period_start": start,
            "period_end_exclusive": end,
        }

    state, _, events, agent = await run_agent(
        tmp_path,
        [
            (
                "fixed_monthly_query",
                {
                    "rule_id": "sales_order_count",
                    "period_start": "2025-01-01",
                    "period_end_exclusive": "2025-02-01",
                    "excel": True,
                },
            )
        ],
        query=query,
    )
    assert any(e.type == "error" for e in events) and len(queries) == 1
    agent.store.update(agent.run_id, resume=True, error=None)
    adapter = Adapter([(None, {})])
    events = [
        e
        async for e in agent.stream(
            request(),
            runtime=SimpleNamespace(resolve=lambda *a: adapter),
            sources=None,
            legacy=None,
            request_id_override="resumed",
        )
    ]
    assert not any(e.type == "error" for e in events)
    assert len(queries) == 1 and len(writes) == 2 and len(agent.state()["files"]) == 1
    assert agent.state()["model_calls"] == 2


def test_flag_is_off_by_default_and_mirrored_without_enabling_shared_runtime(monkeypatch):
    import re
    import yaml
    from app.core.config import FeatureFlags

    monkeypatch.delenv("FF_V2_BOUNDED_CHAT_AGENT_V1", raising=False)
    assert FeatureFlags(_env_file=None).bounded_chat_agent_v1 is False
    root = Path(__file__).resolve().parents[4]
    assert "FF_V2_BOUNDED_CHAT_AGENT_V1=false" in (root / ".env.example").read_text(
        encoding="utf-8"
    )
    assert re.search(
        r"^FF_V2_BOUNDED_CHAT_AGENT_V1=(true|false)$",
        configuration_surface_path(root, ".env").read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    assert (
        yaml.safe_load(
            (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
        )["feature_flags"]["bounded_chat_agent_v1"]
        is False
    )
    assert isinstance(
        yaml.safe_load(
            configuration_surface_path(root, "apps/api/config/application.local.yaml").read_text(
                encoding="utf-8"
            )
        )["feature_flags"]["bounded_chat_agent_v1"],
        bool,
    )


@pytest.mark.anyio
async def test_published_transport_duplicate_arguments_recover_through_graph_and_real_excel(
    tmp_path,
):
    from copy import deepcopy
    from openpyxl import load_workbook
    from pydantic import ValidationError
    from app.domain.model_access.tool_turn import ToolTurnRequestV1
    from app.tests.test_model_access_generator import FakeClient
    from app.tests.test_office_model_broker import model, reply

    source = SimpleNamespace(
        source_id="attachment",
        text="整理清单，负责人待定。",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    store, run = setup(tmp_path)
    valid = json.dumps(table(source="attachment"), ensure_ascii=False)
    # A non-document nested key: neither the first nor last sheet name may be selected.
    invalid = valid.replace(
        '"sheet_name": "事项"', '"sheet_name": "must-not-write", "sheet_name": "事项"'
    )
    assert invalid != valid
    turns = [
        ("read_attachment", json.dumps({"attachment_ref": "attachment"})),
        ("write_extracted_excel", invalid),
        ("write_extracted_excel", valid),
        (None, None),
    ]

    class Client(FakeClient):
        def request_json(self, policy, url, **kwargs):
            number = len(self.calls)
            assert number < len(turns), "Unexpected extra model request"
            payload = kwargs["payload"]
            if number == 2:
                state = store.read(run)
                assert state["files"] == []
                assert [call["name"] for call in state["tool_calls"]] == ["read_attachment"]
                assert not list(store.path(run).glob("*.xlsx"))
                diagnostics = [
                    json.loads(message["content"])
                    for message in payload["messages"]
                    if message["role"] == "assistant"
                    and "invalid_tool_arguments" in (message.get("content") or "")
                ]
                assert len(diagnostics) == 1
                assert (
                    diagnostics[0]["arguments"] == invalid and diagnostics[0]["executed"] is False
                )
                assert "Duplicate JSON object key" in diagnostics[0]["error"]
                assert any(
                    message["role"] == "user" and "not executed" in message["content"]
                    for message in payload["messages"]
                )
            for message in payload["messages"]:
                for call in message.get("tool_calls", []):
                    assert call["id"] != "transport-2" and call["function"]["arguments"] != invalid
                assert message.get("tool_call_id") != "transport-2"
            name, arguments = turns[number]
            response = reply(tool=name is not None)
            if name is not None:
                call = response["choices"][0]["message"]["tool_calls"][0]
                call.update(id=f"transport-{number + 1}")
                call["function"] = {"name": name, "arguments": arguments}
            self.responses = response
            return super().request_json(policy, url, **kwargs)

    client = Client(None)
    generator, _ = model(client=client)
    agent = BoundedChatAgent(
        store=store,
        run_id=run,
        guard=lambda: [],
        query=None,
        read_sources=lambda: [source],
        bind_sources=lambda ref: None,
    )
    events = [
        event
        async for event in agent.stream(
            request(),
            runtime=SimpleNamespace(resolve=lambda *args: generator),
            sources=None,
            legacy=None,
            request_id_override="test-request",
        )
    ]
    state = store.read(run)
    assert len(client.calls) == state["model_calls"] == 4
    assert [call["name"] for call in state["tool_calls"]] == [
        "read_attachment",
        "write_extracted_excel",
    ]
    assert state["model_measurements"][1]["invalid_tool_arguments"] is True
    assert len(state["files"]) == 1 and not any(event.type == "error" for event in events)
    assert state["execution_progress"]["status"] == "completed"
    book = load_workbook(store.path(run) / state["files"][0]["filename"])
    try:
        assert book.sheetnames == ["事项", "来源明细"]
        assert list(book["事项"].values) == [("事项", "负责人"), ("整理清单", "待确认")]
    finally:
        book.close()

    # Recovery is an outgoing-response diagnostic; the formal incoming history stays strict.
    first = client.calls[0][1]["payload"]
    incoming = {key: deepcopy(first[key]) for key in ("model", "messages", "tools")}
    incoming["messages"].append(
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "transport-2",
                    "type": "function",
                    "function": {"name": "write_extracted_excel", "arguments": invalid},
                }
            ],
        }
    )
    with pytest.raises(ValidationError, match="duplicate JSON key"):
        ToolTurnRequestV1.model_validate(incoming)
