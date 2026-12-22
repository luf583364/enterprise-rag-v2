"""Query results survive output constraints and a subsequent capability handoff."""

from io import BytesIO
import re
from types import SimpleNamespace

from openpyxl import load_workbook
import pytest

from app.domain.agent_run.answer_view_model_v2 import (
    AnswerViewModelV2,
    _AnswerViewModelPayloadV2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.schemas.events import (
    AnswerDeltaEvent,
    AnswerViewEvent,
    CitationItem,
    CitationsEvent,
    DoneEvent,
    ErrorEvent,
)
from app.tests.test_bounded_chat_agent import request, run_agent
from app.tests.test_governed_sales_delivery import _analysis_output, _deliver
from app.tests.test_bounded_knowledge_loop import knowledge_view, selected_knowledge_legacy


@pytest.fixture
def anyio_backend():
    return "asyncio"


def args(*, excel=False, start="2025-01-01", end="2025-03-01"):
    return {
        "rule_id": "sales_order_count",
        "period_start": start,
        "period_end_exclusive": end,
        "excel": excel,
    }


def question(text):
    return request().model_copy(update={"message": text})


def answer(events):
    return "".join(event.content for event in events if event.type == "answer_delta")


async def old_query(rule, start, end):
    return {
        "columns": ["month", "count"],
        "rows": [["2025-01", 10], ["2025-02", 20]],
        "source_id": "synthetic_sales",
        "source_profile": "validation_snapshot",
        "period_start": start,
        "period_end_exclusive": end,
    }


def governed_view():
    _, view, _ = _deliver(_analysis_output(months=2))
    assert view is not None
    return view


def view_result(view):
    table = next((block for block in view.blocks if block.kind == "data_table"), None)
    columns = [column.column_id for column in table.columns] if table else []
    rows = []
    if table:
        for row in table.model_dump(mode="json")["rows"]:
            cells = {cell["column_id"]: cell["value"] for cell in row["cells"]}
            rows.append([cells[column] for column in columns])
    return {
        "columns": columns,
        "rows": rows,
        "source_id": "synthetic_sales",
        "source_profile": "validation_snapshot",
        "period_start": "2022-06-01",
        "period_end_exclusive": "2022-08-01",
        "answer_view": view.model_dump(mode="json"),
    }


def changed_view(view, **changes):
    """Structurally valid synthetic edge views, retaining the original plan reference."""
    payload = _AnswerViewModelPayloadV2.model_validate(
        {
            **view.model_dump(exclude={"schema_version", "content_hash"}),
            **changes,
        }
    )
    return AnswerViewModelV2(**payload.model_dump(), content_hash=canonical_sha256(payload))


@pytest.mark.anyio
@pytest.mark.parametrize(
    "query, table",
    [
        ("查询2025年前两个月订单数，不要表格，不生成文件。", False),
        ("查询2025年前两个月订单数，只用一句话回答。", False),
        ("查询2025年前两个月订单数，用表格展示。", True),
    ],
)
async def test_same_rows_follow_the_requested_output_shape(tmp_path, query, table):
    state, _, events, _ = await run_agent(
        tmp_path,
        [
            ("fixed_monthly_query", args()),
            (None, {"content": "模型补造的业务结论。"}),
        ],
        query=old_query,
        chat_request=question(query),
    )
    text = answer(events)
    assert "2025-01" in text and "2025-02" in text
    assert "10" in text and "20" in text
    assert ("| ---" in text) is table
    assert "模型补造" not in text
    assert not any(event.type == "error" for event in events)
    assert state["files"] == []
    if "一句话" in query:
        assert len([part for part in re.split(r"[。！？!?]+", text.strip()) if part]) == 1
        assert "\n" not in text.strip()
    if not table:
        assert not any(event.type == "table" for event in events)


@pytest.mark.anyio
async def test_real_governed_v2_retains_values_limitations_and_citation_identity(tmp_path):
    view = governed_view()
    original = view.model_dump(mode="json")
    table = next(block for block in view.blocks if block.kind == "data_table")
    limitations = [
        item.message for block in view.blocks if block.kind == "limitations" for item in block.items
    ]
    assert limitations and view.status == "partial"

    async def query(rule, start, end):
        return view_result(view)

    state, _, events, _ = await run_agent(
        tmp_path,
        [
            ("fixed_monthly_query", args(start="2022-06-01", end="2022-08-01")),
            (None, {"content": "所有指标都完整。"}),
        ],
        query=query,
        chat_request=question("查询2022年6月和7月月度数据，不要表格。"),
    )
    text = answer(events)
    for row in table.rows:
        for cell in row.cells:
            if cell.formatted_value:
                assert cell.formatted_value in text
    assert all(message in text for message in limitations)
    citations = [event for event in events if event.type == "citations"]
    assert citations and citations[-1].items == list(view.citations)
    assert next(iter(state["operations"].values()))["answer_view"] == original
    assert view.model_dump(mode="json") == original
    assert state["execution_progress"]["status"] == "limited"
    assert "所有指标都完整" not in text
    assert not any(event.type == "error" for event in events)


@pytest.mark.anyio
@pytest.mark.parametrize("failure", [False, True])
async def test_query_then_knowledge_keeps_exact_excel_and_preceding_result(
    tmp_path, monkeypatch, failure
):
    calls, delegated = [], []
    req = question("查询2025年前两个月订单数并导出Excel，再结合知识库制度解释。")
    handoff, selected_legacy, _, delivered = selected_knowledge_legacy(
        tmp_path, monkeypatch, req.message
    )
    req = req.model_copy(update={"message": handoff.packet.envelope.raw_query})

    async def query(rule, start, end):
        calls.append((rule, start, end))
        return await old_query(rule, start, end)

    async def knowledge(received, **kwargs):
        preparing = kwargs.get("goal_selection_parent_consumer") is not None
        if not preparing:
            delegated.append(received)
        if failure and not preparing:
            raise RuntimeError("synthetic knowledge runtime unavailable")
        async for event in selected_legacy(received, **kwargs):
            yield event

    state, _, events, agent = await run_agent(
        tmp_path,
        [
            ("fixed_monthly_query", args(excel=True)),
            ("search_enterprise_knowledge", {"goal_ids": [handoff.route.goals[0].goal_id]}),
            (None, {"content": "工具结果已经返回，不能补造结论。"}),
        ],
        query=query,
        delegate=knowledge,
        chat_request=req,
        request_id_override=handoff.grant.request_id,
        knowledge_selection_enabled=True,
    )
    assert calls == [("sales_order_count", "2025-01-01", "2025-03-01")]
    assert len(delegated) == 1 and delegated[0].message == req.message
    file_event = next(event for event in events if event.type == "agent_files")
    assert len(file_event.files) == len(state["files"]) == 1
    artifact = state["files"][0]
    assert artifact["url"] in answer(events)
    assert "2025-01" in answer(events) and "2025-02" in answer(events)
    data = (agent.store.path(agent.run_id) / (artifact["artifact_id"] + ".xlsx")).read_bytes()
    workbook = load_workbook(BytesIO(data), read_only=True)
    try:
        assert list(workbook["月度数据"].values) == [
            ("month", "count"),
            ("2025-01", 10),
            ("2025-02", 20),
        ]
    finally:
        workbook.close()
    if failure:
        assert any(event.type == "error" for event in events)
        assert state["execution_progress"]["status"] == "failed"
    else:
        assert delivered and all(
            claim.text in answer(events)
            for result in delivered
            for entry in result.projection.entries
            for claim in entry.claims
        )
        assert not any(event.type == "error" for event in events)


@pytest.mark.anyio
async def test_composite_last_citations_union_retains_original_identities(tmp_path, monkeypatch):
    view = governed_view()
    req = question("查询2022年6月和7月数据，结合企业制度解释，不要表格。")
    handoff, selected_legacy, _, delivered = selected_knowledge_legacy(
        tmp_path, monkeypatch, req.message
    )
    req = req.model_copy(update={"message": handoff.packet.envelope.raw_query})
    observed = []

    async def query(rule, start, end):
        return view_result(view)

    async def knowledge(received, **kwargs):
        if kwargs.get("execution_goal_selection") is not None:
            observed.append(received)
            yield AnswerDeltaEvent(content="制度适用范围需要分别确认。")
        async for event in selected_legacy(received, **kwargs):
            yield event

    state, _, events, _ = await run_agent(
        tmp_path,
        [
            ("fixed_monthly_query", args(start="2022-06-01", end="2022-08-01")),
            ("search_enterprise_knowledge", {"goal_ids": [handoff.route.goals[0].goal_id]}),
            (None, {"content": "模型不可补造的事实。"}),
        ],
        query=query,
        delegate=knowledge,
        chat_request=req,
        request_id_override=handoff.grant.request_id,
        knowledge_selection_enabled=True,
    )
    assert observed[0].verified_section_stream_version == req.verified_section_stream_version
    assert not any(event.type == "answer_view" for event in events)
    assert delivered and all(
        claim.text in answer(events)
        for result in delivered
        for entry in result.projection.entries
        for claim in entry.claims
    )
    assert "制度适用范围需要分别确认" not in answer(events)
    citations = next(event.items for event in reversed(events) if event.type == "citations")
    from app.application.conversation.chat_service import _project_primary_citation

    assert citations == [
        *view.citations,
        *[
            _project_primary_citation(item)
            for result in delivered
            for item in result.projection.citation_catalog
        ],
    ]
    assert len({item.citation_id for item in citations}) == len(citations)
    assert state["execution_progress"]["status"] == "limited"


@pytest.mark.anyio
@pytest.mark.parametrize("status", ["refused", "failed"])
async def test_nonready_query_view_is_not_published_as_complete(tmp_path, status):
    base = governed_view()
    blocks = [
        {
            "kind": "refusal",
            "block_id": "query-refusal",
            "order": 0,
            "binding": {},
            "title": "查询不可交付",
            "message": "当前范围无法完成本次查询。",
            "reason_code": "SYNTHETIC_QUERY_REFUSED",
            "recoverable": True,
        }
    ]
    if status == "failed":
        blocks = [block for block in base.model_dump()["blocks"] if block["kind"] == "limitations"]
    view = changed_view(base, status=status, blocks=blocks)

    async def query(rule, start, end):
        return view_result(view)

    state, _, events, _ = await run_agent(
        tmp_path,
        [
            ("fixed_monthly_query", args()),
            (None, {"content": "查询成功，全部完整。"}),
        ],
        query=query,
        chat_request=question("查询订单数，不要表格。"),
    )
    assert state["execution_progress"]["status"] == status
    assert "全部完整" not in answer(events)
    assert answer(events).strip()
    assert state["files"] == []


@pytest.mark.anyio
async def test_empty_governed_result_is_an_explained_result_not_a_model_answer(tmp_path):
    base = governed_view()
    blocks = []
    for block in base.model_dump()["blocks"]:
        if block["kind"] == "data_table":
            blocks.append({**block, "rows": [], "row_count": 0, "preview_row_count": 0})
        elif block["kind"] == "limitations":
            blocks.append(block)
    view = changed_view(base, blocks=blocks)

    async def query(rule, start, end):
        return view_result(view)

    state, _, events, _ = await run_agent(
        tmp_path,
        [
            ("fixed_monthly_query", args()),
            (None, {"content": "合计9999。"}),
        ],
        query=query,
        chat_request=question("查询订单数，不要表格。"),
    )
    assert "没有返回记录" in answer(events)
    assert "9999" not in answer(events)
    assert not any(event.type == "error" for event in events)
    assert state["operations"]


@pytest.mark.anyio
async def test_multiple_periods_preserve_both_ranges_and_one_combined_workbook(tmp_path):
    calls = []

    async def query(rule, start, end):
        calls.append((start, end))
        return {
            "columns": ["month", "count"],
            "rows": [[start[:7], 10 if "2024" in start else 20]],
            "source_id": "synthetic_sales",
            "source_profile": "validation_snapshot",
            "period_start": start,
            "period_end_exclusive": end,
        }

    periods = [
        {"period_start": "2024-01-01", "period_end_exclusive": "2024-02-01"},
        {"period_start": "2025-01-01", "period_end_exclusive": "2025-02-01"},
    ]
    state, _, events, _ = await run_agent(
        tmp_path,
        [
            (
                "fixed_monthly_query",
                {"rule_id": "sales_order_count", "periods": periods, "excel": True},
            ),
            (None, {"content": "自由文字不作为查询结果。"}),
        ],
        query=query,
        chat_request=question("查询2024和2025年1月订单数并生成Excel，不要表格。"),
    )
    assert calls == [(period["period_start"], period["period_end_exclusive"]) for period in periods]
    assert "2024-01" in answer(events) and "2025-01" in answer(events)
    assert len(state["files"]) == 1
    assert state["files"][0]["rows"] == [["2024-01", 10], ["2025-01", 20]]
    assert not any(event.type == "error" for event in events)


@pytest.mark.anyio
async def test_invalid_retained_view_fails_closed_without_model_fallback(tmp_path):
    result = view_result(governed_view())
    result["answer_view"]["content_hash"] = "0" * 64

    async def query(rule, start, end):
        return result

    state, _, events, _ = await run_agent(
        tmp_path,
        [
            ("fixed_monthly_query", args()),
            (None, {"content": "未核验的模型结果。"}),
        ],
        query=query,
        chat_request=question("查询月度订单数。"),
    )
    assert "未核验的模型结果" not in answer(events)
    assert any(event.type == "error" for event in events)
    assert state["execution_progress"]["status"] == "failed"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "query, file_expected",
    [
        ("查询订单数，不要生成文件。", False),
        ("查询订单数，不要导出Excel，只展示结果。", False),
        ("查询订单数，不要解释，生成Excel给我。", True),
        ("查询订单数，只在聊天展示。", False),
        ("查询订单数，仅在对话中显示表格。", False),
        ("查询订单数，只需要在当前聊天里回答。", False),
        ("查询订单数，不要只在聊天展示，还要生成Excel。", True),
        ("查询订单数，在聊天中展示，并生成Excel。", True),
    ],
)
async def test_user_file_constraint_outranks_model_excel_flag(tmp_path, query, file_expected):
    state, _, events, _ = await run_agent(
        tmp_path,
        [
            ("fixed_monthly_query", args(excel=True)),
            (None, {"content": "完成。"}),
        ],
        query=old_query,
        chat_request=question(query),
    )
    assert bool(state["files"]) is file_expected
    assert any(event.type == "agent_files" for event in events) is file_expected
    assert ("下载 Excel" in answer(events)) is file_expected
    assert not any(event.type == "error" for event in events)


@pytest.mark.anyio
@pytest.mark.parametrize("retry", [False, True])
async def test_query_failure_receipt_and_successful_retry_clear_only_the_failed_range(
    tmp_path, retry
):
    calls = []

    async def query(rule, start, end):
        calls.append((start, end))
        if len(calls) == 1:
            raise ConnectionError("private connection details must not reach the model")
        return await old_query(rule, start, end)

    turns = [("fixed_monthly_query", args())]
    if retry:
        # New independent results change the progress fingerprint before retrying.
        turns.append(("fixed_monthly_query", args(start="2024-01-01", end="2024-03-01")))
        turns.append(("fixed_monthly_query", args()))
    turns.append((None, {}))
    state, inputs, events, _ = await run_agent(
        tmp_path, turns, query=query, chat_request=question("查询订单数，只在聊天展示。")
    )
    receipt = str(inputs[1]["messages"])
    assert "AGENT_QUERY_EXECUTION_FAILED" in receipt
    assert "private connection" not in receipt
    assert len(calls) == (3 if retry else 1)
    assert ("技术故障" in answer(events)) is not retry
    assert state["execution_progress"]["status"] == ("completed" if retry else "failed")
    assert not state["files"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "failure",
    [
        PermissionError("revoked"),
        RuntimeError("AGENT_CANCELLED"),
        TimeoutError("AGENT_DEADLINE_EXCEEDED"),
    ],
)
async def test_query_control_failure_still_stops_subsequent_tools(tmp_path, failure):
    calls = []

    async def query(*_):
        calls.append(True)
        raise failure

    state, _, events, _ = await run_agent(
        tmp_path,
        [("fixed_monthly_query", args()), ("fixed_monthly_query", args(start="2024-01-01"))],
        query=query,
        chat_request=question("查询订单数。"),
    )
    assert calls == [True]
    assert not state["operations"] and not state["files"]
    assert any(event.type == "error" for event in events)


@pytest.mark.anyio
async def test_unchanged_query_failure_does_not_retry_without_progress(tmp_path):
    calls = []

    async def query(*_):
        calls.append(True)
        raise ConnectionError("synthetic outage")

    state, _, events, _ = await run_agent(
        tmp_path,
        [("fixed_monthly_query", args())] * 3,
        query=query,
        chat_request=question("查询订单数。"),
    )
    assert calls == [True]
    assert any(event.type == "error" and event.code == "AGENT_NO_PROGRESS" for event in events)
    assert not state["files"] and not state["operations"]


@pytest.mark.anyio
async def test_partial_query_batch_keeps_independent_ranges_without_complete_export(tmp_path):
    calls = []

    async def query(rule, start, end):
        calls.append(start)
        if start == "2025-02-01":
            raise TimeoutError("synthetic query timeout")
        return {
            "columns": ["month", "count"],
            "rows": [[start[:7], 2]],
            "period_start": start,
            "period_end_exclusive": end,
        }

    periods = [
        {"period_start": f"2025-0{n}-01", "period_end_exclusive": f"2025-0{n + 1}-01"}
        for n in (1, 2, 3)
    ]
    state, _, events, agent = await run_agent(
        tmp_path,
        [
            (
                "fixed_monthly_query",
                {"rule_id": "sales_order_count", "periods": periods, "excel": True},
            ),
            (None, {}),
        ],
        query=query,
        chat_request=question("查询三个月订单数，导出完整Excel。"),
    )
    assert calls == ["2025-01-01", "2025-02-01", "2025-03-01"]
    assert len(state["operations"]) == 2
    assert (
        "2025-01" in answer(events) and "2025-03" in answer(events) and "技术故障" in answer(events)
    )
    assert state["execution_progress"]["status"] == "limited" and not state["files"]
    from app.infrastructure.storage.bounded_agent_runs import AgentRunStore
    from app.application.delivery.bounded_agent_delivery import unavailable_query_notices

    assert unavailable_query_notices(
        AgentRunStore(agent.store.root).read(agent.run_id)
    ) == unavailable_query_notices(state)


@pytest.mark.anyio
async def test_query_async_cancellation_is_not_a_recoverable_receipt(tmp_path):
    import asyncio

    calls = []

    async def query(*_):
        calls.append(True)
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await run_agent(
            tmp_path,
            [("fixed_monthly_query", args())] * 2,
            query=query,
            chat_request=question("查询订单数。"),
        )
    assert calls == [True]


@pytest.mark.anyio
async def test_query_cancellation_does_not_deliver_retained_results(tmp_path, monkeypatch):
    import asyncio
    from app.application.orchestration.bounded_chat_agent import BoundedChatAgent

    calls = []

    async def query(rule, start, end):
        calls.append(start)
        if len(calls) == 1:
            return await old_query(rule, start, end)
        raise asyncio.CancelledError()

    def no_delivery(*_):
        pytest.fail("A cancelled graph must not try to deliver retained operations")

    monkeypatch.setattr(BoundedChatAgent, "operation_events", no_delivery)
    turns = [
        ("fixed_monthly_query", args()),
        ("fixed_monthly_query", args(start="2025-03-01", end="2025-04-01")),
    ]
    with pytest.raises(asyncio.CancelledError):
        await run_agent(tmp_path, turns, query=query, chat_request=question("查询订单数。"))
    assert calls == ["2025-01-01", "2025-03-01"]


@pytest.mark.anyio
@pytest.mark.parametrize("truncated", [False, True])
async def test_partial_workbook_carries_original_limits_and_discloses_preview_scope(
    tmp_path,
    truncated,
):
    view = governed_view()
    if truncated:
        # Upstream preview metadata is synthetic; original visible values stay intact.
        blocks = []
        for block in view.model_dump()["blocks"]:
            if block["kind"] == "data_table":
                block = {**block, "row_count": 201, "artifact_id": "upstream-full-table"}
            blocks.append(block)
        view = changed_view(view, blocks=blocks)
    result = view_result(view)
    limits = [
        item.message for block in view.blocks if block.kind == "limitations" for item in block.items
    ]

    async def query(rule, start, end):
        return result

    state, _, events, agent = await run_agent(
        tmp_path,
        [
            ("fixed_monthly_query", args(excel=True, start="2022-06-01", end="2022-08-01")),
            (None, {"content": "完整导出全部数据。"}),
        ],
        query=query,
        chat_request=question("查询2022年6月和7月数据，生成Excel。"),
    )
    assert len(state["files"]) == 1
    artifact = state["files"][0]
    workbook = load_workbook(
        agent.store.path(agent.run_id) / (artifact["artifact_id"] + ".xlsx"),
        read_only=True,
    )
    try:
        assert "交付说明" in workbook.sheetnames
        notes = "\n".join(
            str(value) for row in workbook["交付说明"].values for value in row if value is not None
        )
        assert all(message in notes for message in limits)
        assert "部分结果" in notes
        assert list(workbook["月度数据"].values)[1:] == list(map(tuple, result["rows"]))
        if truncated:
            assert "201" in notes and "不是全量导出" in notes
            assert "201" in answer(events)
            assert len(list(workbook["月度数据"].values)) - 1 < 201
    finally:
        workbook.close()
    assert "完整导出全部数据" not in answer(events)
    assert state["execution_progress"]["status"] == "limited"


@pytest.mark.anyio
async def test_receive_view_alone_preserves_canonical_attachment_citations(tmp_path):
    from app.domain.agent_run.answer_view_model import AnswerViewModelV1
    from app.tests.test_answer_view_model_contract_v1 import _view

    base = _view()
    citations = tuple(
        item.model_copy(
            update={
                "source_type": "temporary_attachment",
                "file_id": "owned-attachment",
                "file_name": "合成附件.txt",
                "source_span": "段落1",
            }
        )
        for item in base.citations
    )
    view = AnswerViewModelV1.create(
        **base.model_dump(exclude={"schema_version", "content_hash", "citations"}),
        citations=citations,
    )
    source = SimpleNamespace(
        source_id="owned-attachment",
        text=next(block.body for block in view.blocks if block.kind == "summary"),
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    draft = {
        "claims": [
            {
                "source_refs": ["owned-attachment"],
                "document": {"slot": "finding", "body": source.text},
            }
        ]
    }

    async def attachment(received, **kwargs):
        kwargs["delivery_view_consumer"](view)
        yield AnswerDeltaEvent(content=source.text)
        yield DoneEvent(request_id=kwargs["request_id_override"], latency_ms=1)

    state, _, events, _ = await run_agent(
        tmp_path,
        [
            ("fixed_monthly_query", args()),
            ("read_attachment", {"attachment_ref": "owned-attachment"}),
            ("submit_attachment_analysis", {"draft": draft}),
        ],
        query=old_query,
        delegate=attachment,
        read=lambda: [source],
        chat_request=question("查询订单数，再结合已有附件说明。").model_copy(
            update={"attachment_refs": ["owned-attachment"]}
        ),
    )
    final = next(event.items for event in reversed(events) if event.type == "citations")
    assert final == list(citations)
    assert all(item.source_type == "temporary_attachment" for item in final)
    assert all(item.file_id == "owned-attachment" for item in final)
    assert "2025-01" in answer(events) and source.text in answer(events)
    assert not any(event.type == "error" for event in events)
    assert state["execution_progress"]["status"] == "completed"


@pytest.mark.anyio
async def test_report_summary_subview_cannot_replace_the_composite_answer(tmp_path):
    from app.application.delivery.governed_sales_delivery import build_report_answer_view
    from app.schemas.events import ReportSummaryEvent
    from app.tests.test_report_snapshot_v4_projection import _v4

    report, output, catalog, plan = _v4()
    _, base, _ = _deliver(output, catalog=catalog)
    pending = build_report_answer_view(
        answer=base,
        delivery_plan=plan,
        analysis_output=output,
        citation_catalog=catalog,
        report=report,
        artifact_status="pending",
    )
    original = governed_view()
    reporting_calls = []

    async def query(rule, start, end):
        return view_result(original)

    async def reporting(received, **kwargs):
        reporting_calls.append(True)
        yield ReportSummaryEvent(view_model=pending)
        yield AnswerDeltaEvent(content="后续报表的独立摘要。")
        yield DoneEvent(request_id=kwargs["request_id_override"], latency_ms=1)

    state, _, events, _ = await run_agent(
        tmp_path,
        [
            ("fixed_monthly_query", args(start="2022-06-01", end="2022-08-01")),
            ("existing_runtime", {}),
            (None, {"content": "未执行的报表摘要不能作为结果。"}),
        ],
        query=query,
        delegate=reporting,
        chat_request=question("查询2022年6月和7月订单数，再汇总报表。"),
    )
    assert not any(event.type in {"report_summary", "answer_view"} for event in events)
    assert not reporting_calls and "后续报表的独立摘要" not in answer(events)
    table = next(block for block in original.blocks if block.kind == "data_table")
    assert all(
        cell.formatted_value in answer(events)
        for row in table.rows
        for cell in row.cells
        if cell.formatted_value
    )
    assert next(event.items for event in reversed(events) if event.type == "citations") == list(
        original.citations
    )
    assert state["execution_progress"]["status"] == "limited"
    assert not any(event.type == "error" for event in events)


@pytest.mark.anyio
@pytest.mark.parametrize("done", [True, False])
async def test_knowledge_limited_progress_and_missing_done_cannot_become_complete(
    tmp_path, monkeypatch, done
):
    from app.domain.agent_run.task_progress_v2 import ExecutionTaskProgressV2
    from app.schemas.events import TaskProgressEvent

    req = question("查询订单数，再结合制度解释。")
    handoff, selected_legacy, _, _ = selected_knowledge_legacy(tmp_path, monkeypatch, req.message)
    req = req.model_copy(update={"message": handoff.packet.envelope.raw_query})

    async def limited(received, **kwargs):
        preparing = kwargs.get("goal_selection_parent_consumer") is not None
        async for event in selected_legacy(received, **kwargs):
            if not preparing and event.type == "done":
                yield TaskProgressEvent(
                    progress=ExecutionTaskProgressV2(
                        request_id=kwargs["request_id_override"],
                        sequence=1,
                        plan_revision=0,
                        phase="delivery",
                        status="limited",
                    )
                )
                if not done:
                    continue
            yield event

    state, _, events, _ = await run_agent(
        tmp_path,
        [
            ("fixed_monthly_query", args()),
            ("search_enterprise_knowledge", {"goal_ids": [handoff.route.goals[0].goal_id]}),
            (None, {"content": "未完成要求不能冒充已完成。"}),
        ],
        query=old_query,
        delegate=limited,
        chat_request=req,
        request_id_override=handoff.grant.request_id,
        knowledge_selection_enabled=True,
    )
    assert "2025-01" in answer(events)
    assert state["execution_progress"]["status"] == "limited"
    assert next(iter(state["capability_results"].values()))["status"] == (
        "limited" if done else "failed"
    )
    assert not any(
        event.progress.status == "completed" for event in events if event.type == "task_progress"
    )
    if not done:
        assert any(
            event.type == "warning" and event.code == "AGENT_KNOWLEDGE_SUBTASK_INCOMPLETE"
            for event in events
        )


@pytest.mark.anyio
@pytest.mark.parametrize("total_case", ["unique", "missing", "ambiguous"])
async def test_only_total_uses_a_unique_verified_sum_or_explains_the_gap(
    tmp_path,
    monkeypatch,
    total_case,
):
    if total_case != "missing":
        from app.tests.test_governed_analytics_execution_v2 import _standard_report_compilation
        from app.tests.test_governed_sales_evidence_pipeline import _standard_result
        from app.tests.test_governed_sales_analysis import _coordinator

        compilation, *_ = _standard_report_compilation(monkeypatch, "month")
        evidence = _standard_result(compilation)
        source = evidence.metric_results[0].analysis_input
        output = _coordinator()[0].analyze(source, produced_at=source.handoff_at)
        _, view, _ = _deliver(output)
        assert view is not None
        primary = next(
            block
            for block in view.blocks
            if block.kind == "data_table" and block.label == "analysis.report.primary"
        )
        expected = next(
            item
            for block in view.blocks
            if block.kind == "metric_grid"
            for item in block.items
            if set(item.evidence_ids) <= set(primary.binding.evidence_ids)
        )
        if total_case == "unique":
            # Synthetic single-total edge; retain one already-verified item, never add values.
            blocks = [
                block.model_copy(update={"items": (expected,)})
                if block.kind == "metric_grid"
                else block
                for block in view.blocks
            ]
            view = changed_view(view, blocks=blocks)
        expected_text = expected.formatted_value if total_case == "unique" else None
        query_text = "查询2025年11月销售订单数，只要本期总数，不要表格，不生成文件。"
        start, end = "2025-11-01", "2025-12-01"
    else:
        view = governed_view()
        assert not any(block.kind == "metric_grid" for block in view.blocks)
        expected_text = None
        query_text = "查询2022年6月和7月销售订单数，只要总数，不要表格，不生成文件。"
        start, end = "2022-06-01", "2022-08-01"
    result = view_result(view)
    limits = [
        item.message for block in view.blocks if block.kind == "limitations" for item in block.items
    ]

    async def query(rule, period_start, period_end_exclusive):
        return {
            **result,
            "period_start": period_start,
            "period_end_exclusive": period_end_exclusive,
        }

    state, _, events, _ = await run_agent(
        tmp_path,
        [
            ("fixed_monthly_query", args(start=start, end=end)),
            (None, {"content": "合计999999个订单。"}),
        ],
        query=query,
        chat_request=question(query_text),
    )
    text = answer(events)
    assert "999999" not in text
    assert not any(event.type in {"table", "agent_files", "error"} for event in events)
    assert all(message in text for message in limits)
    if expected_text is not None:
        assert expected_text in text
        assert "2025-10" not in text
        assert "4 count" not in text
    else:
        assert any(term in text for term in ("未提供", "无法", "尚无", "唯一", "不明确"))
        assert any(term in text for term in ("总数", "合计", "汇总"))
        if total_case == "missing":
            assert "2022-06" not in text and "2022-07" not in text
        assert state["execution_progress"]["status"] == "limited"


@pytest.mark.parametrize(
    "query, total_only",
    [
        ("查询销售数据，仅需本期总额。", True),
        ("不要只看总额，要详细月度表格。", False),
    ],
)
def test_total_presentation_respects_negation_scope(query, total_only):
    from app.domain.query_routing.lf_metric_intent import lf_chat_output_shapes, lf_chat_total_only

    assert lf_chat_total_only(query) is total_only
    assert ("table" in lf_chat_output_shapes(query)) is not total_only
