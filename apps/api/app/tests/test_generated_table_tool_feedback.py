"""Synthetic regression for observed parameter shapes; no reports or provider calls."""

from copy import deepcopy
import asyncio
import json
from types import SimpleNamespace as NS

import pytest
from langchain_core.messages import ToolMessage
from pydantic import ValidationError

from app.application.orchestration.bounded_agent_table_edit import apply_generated_table_edit
from app.domain.agent_run.generated_table_edit import GeneratedTableEditV1
from app.schemas.events import DoneEvent
from app.tests.test_bounded_chat_agent import Adapter, run_agent
from app.tests.test_generated_table_edit import base as example_base


@pytest.fixture
def anyio_backend():
    return "asyncio"


def incompatible_rebuild_attempts():
    # The observed shape was five requested rows against a two-row/four-column base.
    # Values and identities here are synthetic, not an equivalent replay of user data.
    original = example_base()
    base = original.model_copy(update={"rows": original.rows[:2]})
    wrong_axis = {
        "edit": {
            "base_ref": base.base_ref,
            "row_numbers": [1, 2, 3, 4, 5],
            "new_columns": list(base.columns),
            "new_values": [
                [f"topic-{i}", f"action-{i}", f"method-{i}", "source-label"] for i in range(5)
            ],
            "new_column_kinds": ["supplementary"] * 5,
        }
    }
    fixed_axis_only = deepcopy(wrong_axis)
    fixed_axis_only["edit"]["new_column_kinds"] = ["supplementary"] * 4
    return base, [wrong_axis, fixed_axis_only]


def last_feedback(payload):
    return next(message for message in reversed(payload["messages"]) if message["role"] == "tool")


@pytest.mark.anyio
@pytest.mark.parametrize("attempt", [0, 1])
async def test_rebuild_shape_rejections_keep_diagnostics_and_can_select_new_candidate_tool(
    tmp_path, monkeypatch, attempt
):
    base, attempts = incompatible_rebuild_attempts()
    raw = attempts[attempt]
    before = deepcopy(raw)
    saved_base = base.model_dump(mode="json")
    if attempt == 0:
        with pytest.raises(ValidationError, match="expected 4 kinds; received 5"):
            GeneratedTableEditV1.model_validate(raw["edit"])
        diagnostic = "expected 4 kinds; received 5"
    else:
        edit = GeneratedTableEditV1.model_validate(raw["edit"])
        with pytest.raises(ValueError, match="AGENT_GENERATED_TABLE_COLUMNS_CONFLICT"):
            apply_generated_table_edit(base, edit)
        without_column_conflict = edit.model_copy(update={"new_columns": ("a", "b", "c", "d")})
        with pytest.raises(ValueError, match="AGENT_GENERATED_TABLE_ROW_OUT_OF_RANGE"):
            apply_generated_table_edit(base, without_column_conflict)
        diagnostic = "AGENT_GENERATED_TABLE_COLUMNS_CONFLICT"

    source_ref = base.rows[0].source_refs[0]
    source = NS(
        source_id=source_ref,
        text="Source text for the fake verifier.",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    draft = {
        "claims": [
            {
                "source_refs": [source_ref],
                "document": {"slot": "conclusion", "body": "A new unverified candidate."},
            }
        ]
    }
    delivered = []

    async def legacy(request, **kwargs):
        delivered.append(kwargs["attachment_analysis_draft"])
        yield DoneEvent(request_id="test-request", latency_ms=1)

    original = Adapter.complete_tool_turn

    def choose_from_feedback(self, payload, **kwargs):
        if len(self.inputs) == 2:
            feedback = last_feedback(payload)
            assert feedback["tool_call_id"] == "call-2"
            assert diagnostic in feedback["content"]
            if attempt == 0:
                value = json.loads(feedback["content"])
                assert value["status"] == "invalid_parameters" and value["side_effects"] is False
                assert value["errors"] and diagnostic in json.dumps(value["errors"])
                assert value["tool_contract"] and value["next_action"]
            else:
                value = json.loads(feedback["content"])
                assert value["status"] == "invalid_parameters" and value["side_effects"] is False
                assert value["error"] == diagnostic
                assert value["tool_contract"] and value["next_action"]
            assert "submit_attachment_analysis" in feedback["content"]
            assert "correct the parameters and retry revise_generated_table" in feedback["content"]
            assert (
                "cannot add base rows, overwrite original columns, or rebuild a list"
                in feedback["content"]
            )
            declared = next(
                t["function"]["description"]
                for t in payload["tools"]
                if t["function"]["name"] == "revise_generated_table"
            )
            assert declared in feedback["content"]
            # Fake choice tests the existing graph edge, not real model judgement or answer quality.
            self.turns = iter([("submit_attachment_analysis", {"draft": draft})])
        return original(self, payload, **kwargs)

    monkeypatch.setattr(Adapter, "complete_tool_turn", choose_from_feedback)

    copied = []
    original_copy = ToolMessage.model_copy

    def observe_copy(self, **kwargs):
        result = original_copy(self, **kwargs)
        if any(
            marker in str(kwargs.get("update", {}).get("content", ""))
            for marker in ("Tool contract:", '"tool_contract":')
        ):
            copied.append(
                (
                    self.content,
                    result.content,
                    self.model_dump(exclude={"content"}),
                    result.model_dump(exclude={"content"}),
                )
            )
        return result

    monkeypatch.setattr(ToolMessage, "model_copy", observe_copy)
    state, inputs, events, agent = await run_agent(
        tmp_path,
        [("read_attachment", {"attachment_ref": source_ref}), ("revise_generated_table", raw)],
        read=lambda: [source],
        read_generated_tables=lambda ref: (base,),
        delegate=legacy,
    )
    assert len(inputs) == state["model_calls"] == 3 and len(delivered) == 1
    assert state["table_bases"][base.base_ref] == saved_base
    assert raw == before and base.model_dump(mode="json") == saved_base
    assert not state["files"] and not state.get("table_edit")
    assert len(copied) == 1
    old_content, new_content, old_metadata, new_metadata = copied[0]
    old_payload, new_payload = json.loads(old_content), json.loads(new_content)
    assert {key: new_payload[key] for key in old_payload if key != "next_action"} == {
        key: value for key, value in old_payload.items() if key != "next_action"
    }
    assert set(new_payload) - set(old_payload) == (
        {"tool_contract"} if attempt == 0 else {"tool_contract", "next_action"}
    )
    assert new_metadata == old_metadata
    assert any(
        op["status"] == "failed" and op.get("reason_code") == "AGENT_TOOL_PARAMETERS_INVALID"
        for op in state["execution_progress"]["operations"]
    )
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

    async with AsyncSqliteSaver.from_conn_string(
        str(agent.store.path(agent.run_id) / "checkpoint.sqlite")
    ) as saver:
        checkpoint = await saver.aget_tuple({"configurable": {"thread_id": agent.run_id}})
    restored = next(
        m
        for m in checkpoint.checkpoint["channel_values"]["messages"]
        if isinstance(m, ToolMessage) and m.tool_call_id == "call-2"
    )
    assert restored.content == new_content and restored.status == new_metadata["status"]
    assert restored.name == new_metadata["name"] and restored.id


@pytest.mark.anyio
async def test_legitimate_edit_can_correct_kind_shape_without_switching_tools(tmp_path):
    from app.tests.test_bounded_agent_verified_delivery import View

    base = example_base()
    # This fixture uses the same already-read source identity as the base.
    source = NS(
        source_id="att_current",
        text="Source text.",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    base = base.model_copy(
        update={
            "rows": tuple(row.model_copy(update={"source_chunk_ids": None}) for row in base.rows)
        }
    )
    edit = {
        "base_ref": base.base_ref,
        "row_numbers": [1],
        "new_columns": ["New criterion"],
        "new_values": [["A proposed criterion"]],
        "new_column_kinds": ["supplementary", "supplementary"],
    }
    fixed = deepcopy(edit)
    fixed["new_column_kinds"] = ["supplementary"]
    captured = []

    async def legacy(request, **kwargs):
        captured.append(kwargs["attachment_analysis_draft"])
        kwargs["delivery_view_consumer"](View(view_model_id="fake", blocks=[]))
        yield DoneEvent(request_id="test-request", latency_ms=1)

    state, inputs, _, _ = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "att_current"}),
            ("revise_generated_table", {"edit": edit}),
            ("revise_generated_table", {"edit": fixed}),
        ],
        read=lambda: [source],
        read_generated_tables=lambda ref: (base,),
        delegate=legacy,
    )
    assert len(inputs) == 3 and len(captured) == 1
    assert captured[0].claims[0].record_set.rows[0][:-1] == base.rows[0].values
    assert state["table_edit"] == GeneratedTableEditV1.model_validate(fixed).model_dump(mode="json")


@pytest.mark.anyio
async def test_missing_authorized_base_stays_fatal_without_recovery_hint(tmp_path):
    edit = {
        "base_ref": "unavailable",
        "row_numbers": [1],
        "new_columns": ["criterion"],
        "new_values": [["value"]],
    }
    state, inputs, events, _ = await run_agent(
        tmp_path, [("revise_generated_table", {"edit": edit})]
    )
    assert len(inputs) == 1
    assert state["error"] == "AGENT_GENERATED_TABLE_BASE_UNAVAILABLE"
    assert any(event.type == "error" for event in events)
    assert not state.get("analysis_draft") and not state["files"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "failure",
    [
        PermissionError("AGENT_SOURCE_VERSION_CHANGED"),
        RuntimeError("AGENT_CANCELLED"),
        TimeoutError("AGENT_DEADLINE_EXCEEDED"),
        asyncio.CancelledError(),
    ],
)
async def test_runtime_control_exceptions_are_not_parameter_recovery(
    tmp_path, monkeypatch, failure
):
    import app.application.orchestration.bounded_chat_agent as module

    base = example_base()
    source = NS(
        source_id="att_current",
        text="Source text.",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )

    def fail(*args):
        raise failure

    monkeypatch.setattr(module, "apply_generated_table_edit", fail)
    inputs = []
    original = Adapter.complete_tool_turn

    def capture(self, payload, **kwargs):
        inputs.append(payload)
        return original(self, payload, **kwargs)

    monkeypatch.setattr(Adapter, "complete_tool_turn", capture)
    job = run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "att_current"}),
            (
                "revise_generated_table",
                {
                    "edit": {
                        "base_ref": base.base_ref,
                        "row_numbers": [1],
                        "new_columns": ["criterion"],
                        "new_values": [["value"]],
                    }
                },
            ),
        ],
        read=lambda: [source],
        read_generated_tables=lambda ref: (base,),
    )
    if isinstance(failure, asyncio.CancelledError):
        with pytest.raises(asyncio.CancelledError):
            await job
    else:
        state, _, _, _ = await job
        assert state["error"] == str(failure)
        assert not state["files"] and not state.get("analysis_draft")
    assert len(inputs) == 2
    assert not any("Tool contract:" in str(m.get("content")) for p in inputs for m in p["messages"])


@pytest.mark.anyio
async def test_semantic_repair_mode_preserves_revision_only_feedback(tmp_path):
    from app.domain.agent_run.attachment_analysis_draft import AttachmentDraftReviewV1
    from app.domain.query_routing.hashing import canonical_sha256
    from app.tests.test_bounded_agent_verified_delivery import View
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

    source = NS(
        source_id="attachment",
        text="A source.",
        content_sha256="a" * 64,
        text_sha256="b" * 64,
        source_version="1",
    )
    draft = {
        "claims": [
            {
                "source_refs": ["attachment"],
                "document": {"slot": "conclusion", "body": "Unsupported candidate."},
            }
        ]
    }

    async def legacy(request, **kwargs):
        candidate = kwargs["attachment_analysis_draft"]
        kwargs["attachment_draft_review_consumer"](
            AttachmentDraftReviewV1(
                request_id="test-request",
                draft_hash=canonical_sha256(candidate),
                rejected_documents=[
                    {
                        "candidate_index": 0,
                        "slot": "conclusion",
                        "reason_code": "ATTACHMENT_SEMANTIC_NOT_ENTAILED",
                    }
                ],
            )
        )
        kwargs["delivery_view_consumer"](View(view_model_id="partial", status="partial", blocks=[]))
        yield DoneEvent(request_id="test-request", latency_ms=1)

    state, inputs, _, agent = await run_agent(
        tmp_path,
        [
            ("read_attachment", {"attachment_ref": "attachment"}),
            ("submit_attachment_analysis", {"draft": draft}),
            (
                "revise_generated_table",
                {
                    "edit": {
                        "base_ref": "unavailable",
                        "row_numbers": [1],
                        "new_columns": ["criterion"],
                        "new_values": [["value"]],
                    }
                },
            ),
            (None, {}),
        ],
        read=lambda: [source],
        delegate=legacy,
    )
    assert len(inputs) == state["model_calls"] == 4 and not state["files"]
    assert not state.get("error")
    async with AsyncSqliteSaver.from_conn_string(
        str(agent.store.path(agent.run_id) / "checkpoint.sqlite")
    ) as saver:
        checkpoint = await saver.aget_tuple({"configurable": {"thread_id": agent.run_id}})
    result = next(
        m
        for m in checkpoint.checkpoint["channel_values"]["messages"]
        if isinstance(m, ToolMessage) and m.tool_call_id == "call-3"
    )
    assert result.status == "error"
    assert "Revise the rejected items" in result.content
    assert "targeted read_attachment with a gap on that same source only" in result.content
    assert "Tool contract:" not in result.content and "next_action:" not in result.content
