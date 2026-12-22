import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
import time

import pytest

from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
from app.infrastructure.storage.bounded_agent_runs import AgentRunStore
from app.schemas.chat import ChatRequest
from app.tests._configuration_surface_fixtures import (
    local_application_config,
    local_environment_text,
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


def request(**values):
    return ChatRequest(
        message="请整理清单，负责人待定。",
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


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("code", "hint"),
    [
        ("egress_source_denied", "模型接收方"),
        ("network_permission_denied", "回答方式"),
        ("source_not_readable", "读取权限"),
        ("source_version_changed", "重新选择资料"),
    ],
)
async def test_model_policy_denial_preserves_error_and_finishes_run(tmp_path, code, hint):
    from app.application.model_access.model_runtime_stream import model_policy_error_event
    from app.domain.network_policy.errors import EgressPolicyDenied

    state, _, events, _ = await run_agent(tmp_path, [(None, EgressPolicyDenied(code))])
    error, done = events[-2:]
    assert state["error"] == error.code == code
    assert error == model_policy_error_event(code) and hint in error.message
    assert done.type == "done" and done.request_id == "test-request"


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
    chat_request=None,
    guard=None,
    request_id_override="test-request",
    knowledge_selection_enabled=False,
    query_envelope=None,
    resolved_monthly_export=None,
    attachment_draft_enabled=False,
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
        bind_sources=bindings.append,
        knowledge_selection_enabled=knowledge_selection_enabled,
        attachment_draft_enabled=attachment_draft_enabled,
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
            query_envelope=query_envelope,
            resolved_monthly_export=resolved_monthly_export,
        )
    ]
    return store.read(run), adapter.inputs, events, agent


@pytest.mark.anyio
@pytest.mark.parametrize("attachment_refs", [[], ["attachment"]])
async def test_model_receives_shared_presentation_and_only_relevant_attachment_guidance(
    tmp_path, attachment_refs
):
    chat_request = request().model_copy(update={"attachment_refs": attachment_refs})
    _, inputs, _, _ = await run_agent(
        tmp_path, [(None, {"content": "直接回答"})], chat_request=chat_request
    )
    prompt = inputs[0]["messages"][0]["content"]
    assert "基础 flowchart、graph、sequenceDiagram" in prompt
    assert "$$...$$" in prompt
    assert ("提交完整候选" in prompt) == bool(attachment_refs)
    # The legacy source reader keeps its strict replay declarations.
    assert "read_attachment" in {tool["function"]["name"] for tool in inputs[0]["tools"]}


@pytest.mark.anyio
async def test_no_selected_attachment_does_not_offer_attachment_read_for_a_named_kb_file(tmp_path):
    from app.tests.test_multi_goal_scope_issuance import _query_context

    chat_request = request().model_copy(
        update={
            "message": "只根据《企业手册.docx》介绍公司。",
            "resource_scope_mode": "scoped",
            "resource_ids": ["kb-selected"],
        }
    )

    def forbidden_read(_):
        raise AssertionError("No attachment is selected for this request")

    _, envelope, _ = _query_context(((chat_request.message, "knowledge.question_answer"),))
    state, inputs, events, _ = await run_agent(
        tmp_path,
        [(None, {"content": "需要检索所选知识资料。"})],
        chat_request=chat_request,
        read_manifest=forbidden_read,
        query_envelope=envelope,
    )
    tools = {t["function"]["name"] for t in inputs[0]["tools"]}
    assert not tools.intersection(
        {
            "read_attachment",
            "read_generated_table",
            "submit_attachment_analysis",
            "revise_generated_table",
            "analyze_attachment",
        }
    )
    assert {"search_enterprise_knowledge", "existing_runtime"} <= tools
    assert not tools & {"write_extracted_excel", "read_generated_table", "revise_generated_table"}
    assert state["sources"] == {} and state["tool_calls"] == []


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


def syntax_failure(name="fixed_monthly_query"):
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
    observations = [
        op.get("observation")
        for op in state["execution_progress"]["operations"]
        if op.get("observation")
    ]
    assert (
        len(observations) == 1
        and observations[0]["kind"] == "monthly_rows"
        and observations[0]["count"] == 2
    )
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
async def test_nested_json_recovery_still_delegates_unverified_candidates_with_original_request(
    tmp_path,
):
    from app.domain.model_access.tool_turn import ToolArgumentSyntaxDiagnosticV1
    from app.infrastructure.llm.model_access_generator import InvalidToolArgumentsError
    from app.schemas.events import AnswerDeltaEvent, DoneEvent

    proposal = {
        "claims": [
            {
                "source_refs": ["attachment"],
                "document": {"slot": "finding", "body": "原文第一项。"},
            },
            {
                "source_refs": ["attachment"],
                "document": {"slot": "finding", "body": "原文第二项。"},
            },
        ]
    }
    raw = json.dumps({"draft": proposal}, ensure_ascii=False).replace('第一项。"}},', '第一项。"},')
    failure = InvalidToolArgumentsError(
        ToolArgumentSyntaxDiagnosticV1(
            name="submit_attachment_analysis",
            id="failed-draft",
            arguments=raw,
            error="Expected property name",
        )
    )
    source = SimpleNamespace(
        source_id="attachment",
        text="原文第一项。原文第二项。",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    original = request(attachment_refs=["attachment"]).model_copy(
        update={"message": "整理这两项，只用文字，不要建议。"}
    )
    received = []

    async def delegate(actual_request, **kwargs):
        assert actual_request.message == original.message
        received.append(kwargs["attachment_analysis_draft"])
        yield AnswerDeltaEvent(content="独立核验后交付的正文")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "attachment"}),
            ("submit_attachment_analysis", failure),
            ("submit_attachment_analysis", {"draft": proposal}),
        ],
        read=lambda: [source],
        chat_request=original,
        delegate=delegate,
    )
    assert state["model_calls"] == 3 and len(received) == 1
    assert [c.document.body for c in received[0].claims] == ["原文第一项。", "原文第二项。"]
    assert len(inputs[-1]["messages"]) == 2
    assert [e.content for e in events if e.type == "answer_delta"] == ["独立核验后交付的正文"]
    assert not any(e.type == "error" for e in events)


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


def test_oversized_finding_reports_only_the_field_and_limit():
    from pydantic import ValidationError
    from app.application.orchestration.bounded_chat_agent import tool_validation_feedback
    from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1

    finding = {"slot": "finding", "title": "合成材料", "body": "合成正文" * 301}
    draft = {
        "claims": [
            {"source_refs": ["attachment"], "document": finding},
            {"source_refs": ["attachment"], "document": {"slot": "conclusion", "body": "摘要"}},
        ]
    }
    with pytest.raises(ValidationError) as exc:
        AttachmentAnalysisDraftV1.model_validate(draft)
    feedback = tool_validation_feedback(exc.value)
    (error,) = json.loads(feedback)["errors"]
    assert error["type"] == "string_too_long"
    assert error["loc"] == ["claims", 0, "document", "body"]
    assert "input" not in error and "ctx" not in error
    assert "合成正文" not in feedback


def test_recorded_business_drafts_identify_actual_finding_limit_without_echoing_content():
    from pydantic import ValidationError
    from app.application.orchestration.bounded_chat_agent import tool_validation_feedback
    from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1

    state_path = Path(__file__).resolve().parents[4] / (
        "tests/dsh_comparison_runtime/ws/data/bounded-chat-runs/"
        "7cac4ae6157c09ac67d3a95420b4b875f7dc5014746cb6badbe9fcfd1aeb3460/state.json"
    )
    try:
        raw = state_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        pytest.skip("Private DSH comparison run is unavailable for historical replay")
    recorded = json.loads(raw)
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
        local_environment_text(root),
        re.MULTILINE,
    )
    assert (
        yaml.safe_load(
            (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
        )["feature_flags"]["bounded_chat_agent_v1"]
        is False
    )
    assert isinstance(
        local_application_config(root)["feature_flags"]["bounded_chat_agent_v1"], bool
    )
