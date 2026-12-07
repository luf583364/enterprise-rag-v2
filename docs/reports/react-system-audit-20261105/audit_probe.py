"""Read-only design audit through the real Agent graph with synthetic providers.

Run with PYTHONPATH=tests/agent_comprehensive_runtime/python-packages;apps/api.
Assertions describe observed gaps, not desired production behavior.
"""
import asyncio
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from app.tests.test_bounded_chat_agent import request, run_agent
from app.schemas.events import AnswerDeltaEvent, DoneEvent


ROOT = Path(__file__).resolve().parents[3]


def chat(text):
    return request().model_copy(update={"message": text, "attachment_refs": []})


def result(state, inputs, events):
    return {
        "model_calls": state["model_calls"], "accepted_model_inputs": len(inputs),
        "tool_calls": len(state["tool_calls"]), "stored_operations": len(state["operations"]),
        "stored_files": len(state["files"]), "error": state.get("error"),
        "event_types": list(dict.fromkeys(e.type for e in events)),
        "answer": "".join(e.content for e in events if e.type == "answer_delta"),
        "tables": [e.rows for e in events if e.type == "table"],
    }


async def main():
    observations = {}
    with tempfile.TemporaryDirectory(prefix="react-audit-", dir=ROOT / "tests") as temp:
        base = Path(temp)
        state, inputs, events, _ = await run_agent(base / "ungrounded", [
            (None, {"content": "订单 RD202501010001 已于 2025 年 1 月 6 日发货。"})
        ], chat_request=chat("查询订单 RD202501010001 的实际发货状态，请给依据。"))
        observations["enterprise_fact_without_tool"] = result(state, inputs, events)
        assert not state["tool_calls"] and "已于" in observations["enterprise_fact_without_tool"]["answer"]

        async def query(rule, start, end):
            return {"columns": ["month", "count"], "rows": [["2025-01", 10], ["2025-02", 20]],
                    "source_id": "synthetic_sales", "source_profile": "validation_snapshot",
                    "period_start": start, "period_end_exclusive": end}

        args = {"rule_id": "sales_order_count", "period_start": "2025-01-01",
                "period_end_exclusive": "2025-03-01", "excel": False}
        state, inputs, events, _ = await run_agent(base / "shape", [
            ("fixed_monthly_query", args), (None, {"content": "应按用户要求用一句话说明。"})
        ], query=query, chat_request=chat("查询2025年前两个月的订单数，只用一句话回答，不要表格，不生成文件。"))
        observations["query_forces_table_and_discards_final_text"] = result(state, inputs, events)
        assert observations["query_forces_table_and_discards_final_text"]["tables"]
        assert "应按用户" not in observations["query_forces_table_and_discards_final_text"]["answer"]
        observation = json.loads(next(m["content"] for m in inputs[1]["messages"] if m["role"] == "tool"))
        observations["query_forces_table_and_discards_final_text"]["model_observation_fields"] = list(observation)
        assert "rows" not in observation

        delegated = []
        async def legacy(req, **kwargs):
            delegated.append({"message": req.message, "kwargs": sorted(kwargs)})
            yield AnswerDeltaEvent(content="既有知识流程返回的合成回答。")
            yield DoneEvent(request_id="test-request", latency_ms=1)

        combined = "查询2025年前两个月订单数并导出Excel，再结合企业知识库中的规则解释。"
        state, inputs, events, _ = await run_agent(base / "composition", [
            ("fixed_monthly_query", {**args, "excel": True}),
            ("search_enterprise_knowledge", {}),
        ], query=query, delegate=legacy, chat_request=chat(combined))
        observations["query_then_knowledge_loses_result_surface"] = result(state, inputs, events)
        observations["query_then_knowledge_loses_result_surface"]["delegation"] = delegated
        assert len(state["files"]) == 1 and len(state["operations"]) == 1
        assert not any(e.type in {"table", "agent_files"} for e in events)
        assert delegated[0]["message"] == combined and len(inputs) == 2

        state, inputs, events, _ = await run_agent(base / "loop", [
            ("fixed_monthly_query", {**args, "rule_id": "not_available"}) for _ in range(140)
        ], guard=lambda: [], chat_request=chat("查询当前获准的订单数；没有授权就说明限制。"))
        observations["unchanged_loop_reaches_progress_limit"] = result(state, inputs, events)
        observations["unchanged_loop_reaches_progress_limit"].update(
            last_accepted_message_count=len(inputs[-1]["messages"]),
            retained_progress_operations=len(state["execution_progress"]["operations"]),
            error_locations=state.get("error_locations"))
        assert state["model_calls"] > 50 and state.get("error") == "ValidationError"
        assert not state["operations"] and not state["files"]

    source_files = [
        "apps/api/app/api/chat.py", "apps/api/app/api/bounded_agent.py",
        "apps/api/app/application/bounded_chat_agent.py",
        "apps/api/app/infrastructure/llm/bounded_agent_model.py",
        "apps/api/app/domain/model_access/tool_turn.py",
        "apps/api/app/infrastructure/storage/bounded_agent_runs.py",
        "apps/api/app/application/bounded_agent_progress.py",
        "apps/api/app/domain/agent_run/task_progress_v2.py",
    ]
    output = {"date": "2026-11-05", "real_model_calls": 0, "business_database_calls": 0,
              "method": "scripted synthetic provider through real create_agent graph; no live HTTP acceptance",
              "source_sha256": {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in source_files},
              "observations": observations}
    (Path(__file__).parent / "observations.json").write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: {f: v[f] for f in ("model_calls", "tool_calls", "stored_files", "error")} for k, v in observations.items()}))


def supplement():
    from contextlib import ExitStack
    from fastapi import HTTPException
    import app.api.bounded_agent as api
    from app.domain.model_access.tool_turn import ToolTurnRequestV1
    from pydantic import ValidationError

    checked = []
    records = [{"run_id": "old-inaccessible"}, {"run_id": "current-accessible"}]
    def guard(store, run_id, *args):
        checked.append(run_id)
        if run_id == "old-inaccessible":
            raise HTTPException(403, "agent_current_scope_denied")
        return {"run_id": run_id}
    replacements = {
        "get_settings": lambda: object(), "get_container": lambda: object(),
        "get_identity_service": lambda settings: object(),
        "store_for": lambda settings: SimpleNamespace(list=lambda *args: records),
        "sessions": lambda *args: SimpleNamespace(current_revision=lambda sid: 1),
        "guard": guard, "view": lambda state: state,
    }
    with ExitStack() as stack:
        for name, value in replacements.items():
            stack.enter_context(patch.object(api, name, value))
        try:
            api.list_runs("owned-session", SimpleNamespace(user_id="owner"))
        except HTTPException as exc:
            blocked = {"http_status": exc.status_code, "checked_runs": list(checked),
                       "current_run_visited": "current-accessible" in checked}
        else:
            raise AssertionError("Expected the current all-or-nothing listing")
        records.pop(0)
        control = api.list_runs("owned-session", SimpleNamespace(user_id="owner"))
        assert control == [{"run_id": "current-accessible"}]
    try:
        ToolTurnRequestV1(model="fake", messages=[{"role": "user", "content": "synthetic"}] * 257)
    except ValidationError as exc:
        context_limit = [{"loc": e["loc"], "type": e["type"], "limit": e.get("ctx", {}).get("max_length")}
                         for e in exc.errors(include_input=False)]
    else:
        raise AssertionError("Expected the existing transport message bound")
    path = Path(__file__).parent / "observations.json"
    output = json.loads(path.read_text(encoding="utf-8"))
    output["observations"].update({
        "old_inaccessible_run_blocks_current_run_listing": {**blocked, "control_without_old_run": control,
            "method": "real list_runs function with synthetic per-run authorization refusal; no live HTTP"},
        "context_wire_bound": {"message_count": 257, "errors": context_limit,
            "method": "actual transport DTO validation; graph hits progress bound before this in repeated-tool probe"},
    })
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"run_listing": blocked, "context_wire_bound": context_limit}))


if __name__ == "__main__":
    import sys
    if "--supplement" in sys.argv:
        supplement()
    else:
        asyncio.run(main())
