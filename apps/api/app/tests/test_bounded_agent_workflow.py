"""Real Agent graph with fake providers; no paid calls or permission expansion."""

import json
from types import SimpleNamespace

import pytest

from app.tests.test_bounded_chat_agent import Adapter, request, run_agent, setup


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
@pytest.mark.parametrize("has_analytics", [False, True])
async def test_plain_chat_does_not_require_query_catalog(tmp_path, monkeypatch, has_analytics):
    import app.api.bounded_agent as api

    checked = []
    actor = SimpleNamespace(has_capability=lambda capability: has_analytics)
    identities = SimpleNamespace(authorization=SimpleNamespace(resolve=lambda principal: actor))

    def forbidden_catalog(**kwargs):
        raise AssertionError("Plain chat must not require the analytics catalog")

    monkeypatch.setattr(api, "get_identity_service", lambda settings: identities)

    def guard(store, run_id, *_):
        checked.append(True)
        return store.read(run_id)

    monkeypatch.setattr(api, "guard", guard)
    monkeypatch.setattr(api, "knowledge_scope", lambda *args: None)
    chat = request().model_copy(update={"message": "解释一下总结与诊断的区别，不用查询。"})
    store, run = setup(tmp_path, chat)
    catalog = None if has_analytics else SimpleNamespace(list_rules=forbidden_catalog)
    agent = api.build_agent(
        (store, run),
        chat,
        object(),
        SimpleNamespace(data_query_rule_service=catalog),
        SimpleNamespace(flags=SimpleNamespace()),
        SimpleNamespace(bind_agent_attachment=lambda ref: None),
    )
    adapter = Adapter([(None, {"content": "总结提炼已有内容；诊断分析问题及其依据。"})])
    from app.schemas.events import AnswerDeltaEvent, DoneEvent

    async def governed(*args, **kwargs):
        yield AnswerDeltaEvent(content="总结提炼已有内容；诊断分析问题及其依据。")
        yield DoneEvent(request_id=kwargs["request_id_override"], latency_ms=0)

    events = [
        event
        async for event in agent.stream(
            chat,
            runtime=SimpleNamespace(resolve=lambda *args: adapter),
            sources=None,
            legacy=governed,
            request_id_override="test-workflow",
        )
    ]
    assert checked and store.read(run)["model_calls"] == 1
    assert not store.read(run)["tool_calls"]
    assert not any(event.type == "error" for event in events)
    assert any(event.type == "answer_delta" and "总结" in event.content for event in events)
    if has_analytics:
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as unavailable:
            await agent.query("sales_order_count", "2025-01-01", "2025-02-01")
        assert (unavailable.value.status_code, unavailable.value.detail) == (
            503,
            "data_query_rules_unavailable",
        )
        assert not store.read(run)["rules"]


@pytest.mark.anyio
async def test_unavailable_query_returns_limitation_without_sql_or_parameter_retry(tmp_path):
    calls = []

    async def query(*args):
        calls.append(args)
        raise AssertionError("Unlisted query must not execute")

    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            (
                "fixed_monthly_query",
                {
                    "rule_id": "invented_rule",
                    "period_start": "2025-01-01",
                    "period_end_exclusive": "2025-02-01",
                },
            ),
            (None, {"content": "当前没有可执行的该项查询，请管理员核对授权或提供有权使用的材料。"}),
        ],
        query=query,
        guard=lambda: [],
    )
    observation = json.loads(
        next(message["content"] for message in inputs[1]["messages"] if message["role"] == "tool")
    )
    assert observation["status"] == "unavailable" and observation["side_effects"] is False
    assert observation["reason_code"] == "AGENT_QUERY_NOT_AVAILABLE" and observation["next_action"]
    assert not calls and not state["operations"] and not state["files"]
    assert state["model_calls"] == 2 and not any(event.type == "table" for event in events)
    operation = next(
        item for item in state["execution_progress"]["operations"] if item["kind"] == "query"
    )
    assert (
        operation["status"] == "blocked" and operation["reason_code"] == "AGENT_QUERY_NOT_AVAILABLE"
    )
    # Declarations stay available for old checkpoints; the catalog is a hint, not authorization.
    assert any(tool["function"]["name"] == "fixed_monthly_query" for tool in inputs[0]["tools"])


@pytest.mark.anyio
async def test_permission_change_terminates_instead_of_becoming_repairable_feedback(tmp_path):
    checks = []

    def guard():
        checks.append(True)
        if len(checks) > 1:
            raise PermissionError("AGENT_SCOPE_REVOKED")
        return [{"rule_id": "sales_order_count"}]

    state, inputs, events, _ = await run_agent(
        tmp_path, [(None, {"content": "不得交付"})], guard=guard
    )
    assert not inputs and not state["tool_calls"]
    assert any(event.type == "error" and event.code == "AGENT_SCOPE_REVOKED" for event in events)
    assert not any(event.type == "answer_delta" for event in events)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "available,missing",
    [
        ("sales_order_count", "shipment_count"),
        ("shipment_count", "sales_order_count"),
    ],
)
async def test_missing_second_query_is_not_delivered_as_full_completion(
    tmp_path, available, missing
):
    calls = []

    async def query(rule, start, end):
        calls.append(rule)
        return {"columns": ["月份", "数量"], "rows": [["2025-06", 2]]}

    def turn(rule):
        return (
            "fixed_monthly_query",
            dict(rule_id=rule, period_start="2025-06-01", period_end_exclusive="2025-07-01"),
        )

    chat = request().model_copy(update={"message": "分别列出六月销售和物流月度明细。"})
    state, _, events, _ = await run_agent(
        tmp_path,
        [turn(available), turn(missing), (None, {})],
        chat_request=chat,
        query=query,
        guard=lambda: [{"rule_id": available, "display_name": "可查指标"}],
    )
    assert calls == [available]
    assert state["execution_progress"]["status"] == "limited"
    assert any(
        event.type == "warning" and event.code == "AGENT_QUERY_NOT_AVAILABLE" for event in events
    )
    assert any(event.type == "answer_delta" and "2025-06" in event.content for event in events)


@pytest.mark.anyio
@pytest.mark.parametrize("repeat_batch", [False, True])
async def test_valid_batch_is_retried_serially_without_duplicate_execution(tmp_path, repeat_batch):
    from app.infrastructure.llm.model_access_generator import SerialToolCallRequired
    from app.tests.test_bounded_chat_agent import monthly_query_result, monthly_query_turn

    calls = []

    async def query(rule, start, end):
        calls.append((rule, start, end))
        return await monthly_query_result(rule, start, end)

    turns = [(None, SerialToolCallRequired())]
    turns.extend(
        [(None, SerialToolCallRequired())]
        if repeat_batch
        else [monthly_query_turn(1), monthly_query_turn(2), (None, {"content": "完成"})]
    )
    state, inputs, events, _ = await run_agent(tmp_path, turns, query=query)
    assert any(
        "ONE call per turn" in str(message.get("content")) for message in inputs[1]["messages"]
    )
    if repeat_batch:
        assert not calls and not state["operations"]
        assert any(event.type == "error" and event.code == "AGENT_NO_PROGRESS" for event in events)
    else:
        assert calls == [
            ("sales_order_count", "2024-01-01", "2024-02-01"),
            ("sales_order_count", "2024-02-01", "2024-03-01"),
        ]
        assert state["execution_progress"]["status"] == "completed"


def test_catalog_miss_clears_only_the_successful_period_and_hides_invalid_arguments():
    from app.application.delivery.bounded_agent_delivery import unavailable_query_notices

    def receipt(start, end, outcome):
        return {
            "name": "fixed_monthly_query",
            "arguments": {
                "rule_id": "shipment_count",
                "period_start": start,
                "period_end_exclusive": end,
            },
            "outcome": outcome,
        }

    state = {
        "tool_calls": [
            receipt("2025-06-01", "2025-07-01", "unavailable"),
            receipt("invalid-start", "invalid-end", "unavailable"),
            receipt("2025-07-01", "2025-08-01", "completed"),
        ]
    }
    assert len(unavailable_query_notices(state)) == 2
    state["tool_calls"].append(receipt("2025-06-01", "2025-07-01", "completed"))
    (notice,) = unavailable_query_notices(state)
    assert "物流运单数" in notice and "invalid" not in notice
    state["tool_calls"].append(receipt("2025-08-01", "2025-09-01", "failed"))
    assert len(unavailable_query_notices(state, outcome_filter="failed")) == 1
    state["tool_calls"].append(receipt("2025-08-01", "2025-09-01", "completed"))
    assert not unavailable_query_notices(state, outcome_filter="failed")
    assert unavailable_query_notices(state) == (notice,)


@pytest.mark.anyio
async def test_distinct_metrics_with_equal_rows_remain_distinct_in_saved_table_delivery(tmp_path):
    rules = ("sales_order_count", "shipment_count")
    turns = [
        (
            "fixed_monthly_query",
            {"rule_id": rule, "period_start": "2025-06-01", "period_end_exclusive": "2025-07-01"},
        )
        for rule in rules
    ]

    async def query(*_):
        return {
            "source_profile": "synthetic",
            "source_id": "shared",
            "columns": ["月份", "数量"],
            "rows": [["2025-06", 2]],
        }

    chat = request().model_copy(update={"message": "列出各项指标的月度明细。"})
    _, _, events, _ = await run_agent(
        tmp_path,
        [*turns, (None, {})],
        chat_request=chat,
        query=query,
        guard=lambda: [{"rule_id": rule} for rule in rules],
    )
    text = "".join(event.content for event in events if event.type == "answer_delta")
    assert text.count("2025-06") == 2
    assert "销售订单数" in text and "物流运单数" in text


@pytest.mark.anyio
async def test_candidate_read_dependency_is_observed_then_verified_in_same_graph(tmp_path):
    from app.schemas.events import AnswerDeltaEvent, DoneEvent

    source = SimpleNamespace(
        source_id="attachment",
        text="验收期限为到货后五天。",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    draft = {
        "claims": [
            {"source_refs": ["attachment"], "document": {"slot": "finding", "body": source.text}}
        ]
    }
    verified = []

    async def delegate(*args, **kwargs):
        verified.append(kwargs["attachment_analysis_draft"])
        yield AnswerDeltaEvent(content="受控核验结果")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            ("submit_attachment_analysis", {"draft": draft}),
            ("read_attachment", {"attachment_ref": "attachment"}),
            ("submit_attachment_analysis", {"draft": draft}),
        ],
        read=lambda: [source],
        delegate=delegate,
    )
    dependency = json.loads(
        next(message["content"] for message in inputs[1]["messages"] if message["role"] == "tool")
    )
    assert dependency["status"] == "read_required"
    reading = json.loads(
        [message["content"] for message in inputs[2]["messages"] if message["role"] == "tool"][-1]
    )
    assert reading["status"] == "read" and reading["text"] == source.text
    pending = json.loads(state["transcript"][-1]["content"])
    assert pending["status"] == "submitted" and "not a completed" in pending["next_action"]
    assert len(verified) == 1 and state["model_calls"] == 3
    operations = state["execution_progress"]["operations"]
    dependency_op = next(
        item for item in operations if item.get("reason_code") == "AGENT_SOURCE_READ_REQUIRED"
    )
    assert dependency_op["status"] == "blocked"
    assert [event.content for event in events if event.type == "answer_delta"] == ["受控核验结果"]


@pytest.mark.anyio
async def test_empty_read_is_no_new_evidence_not_absence_or_parameter_failure(tmp_path):
    from app.tests.test_bounded_attachment_read import source
    from app.schemas.events import DoneEvent

    async def delegate(*args, **kwargs):
        yield DoneEvent(request_id="test-request", latency_ms=1)

    state, inputs, events, _ = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "attachment", "query": "no matching text"}),
            ("read_attachment", {"attachment_ref": "attachment", "query": "实际验收"}),
            (None, {"content": "实际验收段落记载完成92项。"}),
        ],
        read_manifest=lambda ref: source(),
        delegate=delegate,
    )
    miss = json.loads(
        next(message["content"] for message in inputs[1]["messages"] if message["role"] == "tool")
    )
    assert miss["status"] == "no_new_content" and miss["new_chunk_count"] == 0
    assert "not proof of absence" in miss["next_action"]
    assert state["execution_progress"]["operations"][1]["status"] == "completed"
    assert not any(event.type == "error" for event in events)
