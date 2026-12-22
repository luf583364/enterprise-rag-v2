"""The production query seam preserves the governed view, including empty results."""

from types import SimpleNamespace

import pytest

from app.tests.test_bounded_chat_agent import request, setup
from app.tests.test_bounded_query_delivery import changed_view, governed_view


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
@pytest.mark.parametrize("export_turn", [True, False])
async def test_resolved_monthly_export_queries_the_owned_year_and_writes_matching_rows(
    tmp_path, export_turn
):
    from openpyxl import load_workbook
    from app.api.bounded_agent import resolved_monthly_export_query
    from app.domain.context.agent import ConversationQueryAgent
    from app.schemas.chat import ChatTurn
    from app.tests.test_bounded_chat_agent import run_agent
    from app.tests.test_bounded_query_delivery import args, question, answer
    from app.tests.test_bounded_request_time import envelope

    original = "查询2025年每个月的销售订单数，完整展示。"
    export = "请把刚才的全部月份导出成 Excel。"
    raw = export if export_turn else "改成2024年，其余不变。"
    history = [ChatTurn(role="user", content=original)]
    if not export_turn:
        history.append(ChatTurn(role="user", content=export))
    request = question(raw).model_copy(update={"history": history, "workspace_mode": "auto"})
    plan = ConversationQueryAgent.explicit_context_plan(raw, history)
    resolved = resolved_monthly_export_query(request, plan)
    year = 2025 if export_turn else 2024
    assert resolved is not None and "导出全部月份为 Excel" in resolved
    months = [[f"{year}-{month:02d}", 100 + month] for month in range(1, 13)]
    calls = []

    async def query(rule, start, end):
        calls.append((rule, start, end))
        return {
            "columns": ["月份", "销售订单数（单）"],
            "rows": months,
            "source_id": "synthetic_sales",
            "source_profile": "validation_snapshot",
            "period_start": start,
            "period_end_exclusive": end,
        }

    start, end = f"{year}-01-01", f"{year + 1}-01-01"
    turns = [
        ("fixed_monthly_query", args(start=f"{year - 1}-01-01", end=start)),
        ("fixed_monthly_query", args(start=start, end=end)),
        (None, {}),
    ]
    state, inputs, events, agent = await run_agent(
        tmp_path,
        turns,
        query=query,
        chat_request=request,
        query_envelope=envelope(),
        resolved_monthly_export=resolved,
        guard=lambda: [
            {
                "rule_id": "sales_order_count",
                "metric_id": "sales_order_count",
                "display_name": "销售订单数",
            }
        ],
    )
    assert calls == [("sales_order_count", start, end)]
    assert [m["content"] for m in inputs[0]["messages"] if m["role"] == "user"] == [resolved]
    body = answer(events)
    assert "销售订单数（单）" in body and all(
        f"| {month} | {count} |" in body for month, count in months
    )
    file = state["files"][0]
    assert len(state["files"]) == 1 and file["rows"] == months
    book = load_workbook(agent.store.path(agent.run_id) / file["filename"], read_only=True)
    try:
        assert list(book.worksheets[0].values)[1:] == [tuple(row) for row in months]
    finally:
        book.close()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "status,detail,recoverable",
    [
        (503, "data_query_unavailable", True),
        (503, "data_query_audit_unavailable", False),
        (403, "data_query_forbidden", False),
        (409, "agent_source_changed", False),
        (422, "invalid_parameters", False),
    ],
)
async def test_production_adapter_recovers_only_query_transport_failure(
    tmp_path, monkeypatch, status, detail, recoverable
):
    import app.api.bounded_agent as api
    import app.api.data_platform as data
    from fastapi import HTTPException

    rule = SimpleNamespace(
        rule_id="sales_order_count",
        rule_version="1",
        definition_hash="a" * 64,
        metric_id="sales_order_count",
        source_id="sales_order_analytics",
        display_name="订单数",
        can_execute=True,
    )
    actor = SimpleNamespace(has_capability=lambda _: True)
    identities = SimpleNamespace(authorization=SimpleNamespace(resolve=lambda _: actor))
    rules = SimpleNamespace(list_rules=lambda **_: [rule], require_query=lambda **_: rule)
    monkeypatch.setattr(api, "get_identity_service", lambda _: identities)
    monkeypatch.setattr(api, "guard", lambda store, run_id, *_: store.read(run_id))

    async def query(*_):
        raise HTTPException(status, detail)

    monkeypatch.setattr(data, "_query", query)
    store, run = setup(tmp_path)
    agent = api.build_agent(
        (store, run),
        request(),
        object(),
        SimpleNamespace(data_query_rule_service=rules),
        object(),
        SimpleNamespace(bind_agent_attachment=lambda _: None),
    )
    with pytest.raises(ConnectionError if recoverable else HTTPException) as caught:
        await agent.query("sales_order_count", "2025-04-01", "2025-07-01")
    if not recoverable:
        assert caught.value.status_code == status and caught.value.detail == detail
    assert not store.read(run)["operations"]


@pytest.mark.anyio
@pytest.mark.parametrize("empty", [False, True])
async def test_production_query_adapter_keeps_full_view_and_rule_pin(tmp_path, monkeypatch, empty):
    import app.api.bounded_agent as api
    import app.api.data_platform as data

    view = governed_view()
    if empty:
        blocks = [
            {**block, "rows": [], "row_count": 0, "preview_row_count": 0}
            if block["kind"] == "data_table"
            else block
            for block in view.model_dump()["blocks"]
            if block["kind"] in {"data_table", "limitations"}
        ]
        view = changed_view(view, blocks=blocks)
    rule = SimpleNamespace(
        rule_id="sales_order_count",
        rule_version="1",
        definition_hash="a" * 64,
        metric_id="sales_order_count",
        source_id="sales_order_analytics",
        display_name="订单数",
        can_execute=True,
    )
    actor = SimpleNamespace(has_capability=lambda capability: True)
    identities = SimpleNamespace(authorization=SimpleNamespace(resolve=lambda principal: actor))
    rules = SimpleNamespace(list_rules=lambda **kwargs: [rule], require_query=lambda **kwargs: rule)
    monkeypatch.setattr(api, "get_identity_service", lambda settings: identities)
    monkeypatch.setattr(api, "guard", lambda store, run_id, *_: store.read(run_id))
    monkeypatch.setattr(
        api, "get_app_config", lambda: SimpleNamespace(analytics={"source_profile": "synthetic"})
    )

    async def query(*args):
        return SimpleNamespace(request_id="query-result", answer_view=view)

    monkeypatch.setattr(data, "_query", query)
    store, run = setup(tmp_path)
    agent = api.build_agent(
        (store, run),
        request(),
        object(),
        SimpleNamespace(data_query_rule_service=rules),
        object(),
        SimpleNamespace(bind_agent_attachment=lambda ref: None),
    )
    result = await agent.query("sales_order_count", "2024-06-01", "2024-08-01")
    assert result["answer_view"] == view.model_dump(mode="json")
    assert store.read(run)["rules"] == {"sales_order_count": "a" * 64}
    assert result["columns"]
    assert bool(result["rows"]) is not empty


def test_only_knowledge_citations_bind_kb_documents_and_empty_events_keep_pins(
    tmp_path, monkeypatch
):
    import app.api.bounded_agent as api
    from app.domain.agent_run.answer_view_model import CitationItemV2
    from app.schemas.events import CitationItem

    actor = SimpleNamespace(has_capability=lambda capability: False)
    identities = SimpleNamespace(authorization=SimpleNamespace(resolve=lambda principal: actor))
    monkeypatch.setattr(api, "get_identity_service", lambda settings: identities)
    monkeypatch.setattr(api, "guard", lambda store, run_id, *_: store.read(run_id))
    store, run = setup(tmp_path)
    store.update(run, knowledge_scope={"kb_ids": ["kb"]})
    looked_up = []

    def document(kb, ref):
        looked_up.append(ref)
        return object() if ref == "document" else None

    agent = api.build_agent(
        (store, run),
        request(),
        object(),
        SimpleNamespace(knowledge_base_change_store=SimpleNamespace(get_document=document)),
        object(),
        SimpleNamespace(bind_agent_attachment=lambda ref: None),
    )
    agent.pin_citations([CitationItem(citation_id="knowledge", file_id="document")])
    agent.pin_citations(
        [
            CitationItemV2(
                citation_id="attachment-citation",
                evidence_id="attachment-evidence",
                source_type="temporary_attachment",
                file_id="attachment",
            )
        ]
    )
    agent.pin_citations([])
    assert looked_up == ["document"]
    assert store.read(run)["knowledge_documents"] == [{"kb_id": "kb", "document_id": "document"}]


@pytest.mark.anyio
async def test_explicit_no_file_prevents_the_actual_query_export_effect(tmp_path):
    from app.tests.test_bounded_chat_agent import run_agent
    from app.tests.test_bounded_query_delivery import args, old_query, question

    state, inputs, events, _ = await run_agent(
        tmp_path,
        [("fixed_monthly_query", args(excel=True)), (None, {})],
        query=old_query,
        chat_request=question("查询2025年前两个月订单数，不生成文件，不要表格。"),
    )
    assert not state["files"]
    assert not any(event.type == "agent_files" for event in events)
    assert not any(event.type == "error" for event in events)
    assert len(inputs) == 2


@pytest.mark.anyio
async def test_direct_query_checks_authoritative_period_and_delivery_before_io(tmp_path):
    from app.tests.test_bounded_chat_agent import run_agent
    from app.tests.test_bounded_query_delivery import args, question
    from app.tests.test_bounded_request_time import envelope

    actual = []

    async def query(rule, start, end):
        actual.append((rule, start, end))
        return {
            "columns": ["month", "count"],
            "rows": [["2025-04", 8], ["2025-05", 2], ["2025-06", 6]],
            "source_id": "synthetic_sales",
            "source_profile": "validation_snapshot",
            "period_start": start,
            "period_end_exclusive": end,
        }

    text = "查2025年第二季度订单数，按月，只在聊天中展示表格，不生成文件。"
    correct = args(start="2025-04-01", end="2025-07-01", excel=True)
    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            ("fixed_monthly_query", args(start="2024-04-01", end="2024-07-01")),
            ("fixed_monthly_query", {**correct, "rule_id": "sales_amount_total"}),
            ("fixed_monthly_query", correct),
            (None, {}),
        ],
        query=query,
        chat_request=question(text),
        query_envelope=envelope(),
        guard=lambda: [
            {"rule_id": metric, "display_name": metric, "metric_id": metric}
            for metric in ("sales_order_count", "sales_amount_total")
        ],
    )
    assert actual == [("sales_order_count", "2025-04-01", "2025-07-01")]
    assert any(
        "AGENT_QUERY_CONDITIONS_MISMATCH" in (m.get("content") or "") for m in inputs[2]["messages"]
    )
    text = "".join(event.content for event in events if event.type == "answer_delta")
    assert (
        not state["files"]
        and "| ---" in text
        and all(month in text for month in ("2025-04", "2025-05", "2025-06"))
    )


@pytest.mark.anyio
@pytest.mark.parametrize("text", ["查2025年第二季度的。", "查2025年第二季度订单数，不按月。"])
async def test_direct_query_does_not_guess_the_metric_or_override_the_grouping(tmp_path, text):
    from app.schemas.events import AnswerDeltaEvent, DoneEvent
    from app.tests.test_bounded_chat_agent import run_agent
    from app.tests.test_bounded_query_delivery import args, question
    from app.tests.test_bounded_request_time import envelope

    async def query(*args):
        pytest.fail("The proposed monthly query has no matching user instruction")

    async def delegate(request, **kwargs):
        assert request.message == text
        yield AnswerDeltaEvent(content="请确认所需指标和统计口径。")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    _, inputs, _, _ = await run_agent(
        tmp_path,
        [("fixed_monthly_query", args(start="2025-04-01", end="2025-07-01")), (None, {})],
        query=query,
        delegate=delegate,
        chat_request=question(text),
        query_envelope=envelope(),
        guard=lambda: [
            {
                "rule_id": "sales_order_count",
                "metric_id": "sales_order_count",
                "display_name": "订单数",
            }
        ],
    )
    assert any(
        "AGENT_QUERY_CONDITIONS_MISMATCH" in (m.get("content") or "") for m in inputs[1]["messages"]
    )


@pytest.mark.anyio
async def test_direct_agent_rejects_query_when_user_only_wants_an_explanation(tmp_path):
    from app.schemas.events import AnswerDeltaEvent, DoneEvent
    from app.tests.test_bounded_chat_agent import run_agent
    from app.tests.test_bounded_query_delivery import args, question

    async def delegate(request, **kwargs):
        yield AnswerDeltaEvent(content="仅复述需求。")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    async def query(*args):
        pytest.fail("A prohibited query must never reach the data tool")

    state, inputs, events, _ = await run_agent(
        tmp_path,
        [("fixed_monthly_query", args()), (None, {})],
        query=query,
        delegate=delegate,
        chat_request=question("先不要查询，只告诉我你理解的需求。"),
    )
    assert not state["operations"] and not state["files"]
    assert any("AGENT_USER_CONSTRAINT" in (m.get("content") or "") for m in inputs[1]["messages"])
    assert any(event.type == "answer_delta" and event.content == "仅复述需求。" for event in events)


@pytest.mark.anyio
async def test_relative_month_tool_uses_the_original_run_clock(tmp_path):
    from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
    from app.tests.test_bounded_chat_agent import Adapter
    from app.tests.test_bounded_query_delivery import args, question
    from app.tests.test_bounded_request_time import envelope

    chat = question("查询上个月的订单数。")
    store, run = setup(tmp_path, chat)
    store.update(
        run,
        request_time_context={
            "received_at": "2025-03-01T00:00:00+00:00",
            "timezone": "Asia/Shanghai",
        },
    )
    actual = []

    async def query(rule, start, end):
        actual.append((start, end))
        return {
            "columns": ["month", "count"],
            "rows": [["2025-02", 2]],
            "period_start": start,
            "period_end_exclusive": end,
        }

    model = Adapter(
        [("fixed_monthly_query", args(start="2025-02-01", end="2025-03-01")), (None, {})]
    )
    agent = BoundedChatAgent(
        store=store,
        run_id=run,
        query=query,
        read_sources=lambda: (),
        bind_sources=lambda _: None,
        relative_time_enabled=True,
        guard=lambda: [
            {
                "rule_id": "sales_order_count",
                "metric_id": "sales_order_count",
                "display_name": "订单数",
            }
        ],
    )
    events = [
        event
        async for event in agent.stream(
            chat,
            runtime=SimpleNamespace(resolve=lambda *a: model),
            sources=None,
            legacy=None,
            query_envelope=envelope("2025-04-02T00:00:00+00:00"),
            request_id_override="frozen-clock",
        )
    ]
    assert actual == [("2025-02-01", "2025-03-01")]
    assert not any(event.type == "error" for event in events)
