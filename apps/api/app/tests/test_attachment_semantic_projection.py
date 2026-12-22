"""The live semantic-task path must describe only representable attachment fields."""

import json

import pytest

from app.domain.context.temporary_attachment_scope import (
    TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL as FULL,
    TEMPORARY_ATTACHMENT_TARGETED_GOAL as TARGETED,
)
from app.domain.query_routing.semantic_task_context import adapt_task_candidate, task_prompt
from app.tests.test_p6_attachment_single_goal_recovery import _case


def test_attachment_schema_scopes_projection_to_attachment_goals():
    def requirement(attachment):
        text = task_prompt(
            "分析文件",
            "",
            (FULL, TARGETED, "knowledge.question_answer"),
            attachment_context=attachment,
        )
        schema = json.JSONDecoder().raw_decode(text.split("输出schema：", 1)[1].lstrip())[0]
        return schema["$defs"]["TaskRequirementV1"]

    normal = requirement(False)
    scoped = requirement(True)
    assert "allOf" not in normal
    assert scoped["properties"]["constraints"] == normal["properties"]["constraints"]
    (rule,) = scoped["allOf"]
    assert set(rule["if"]["properties"]["goal_type"]["enum"]) == {FULL, TARGETED}
    fields = rule["then"]["properties"]
    assert fields["subjects"]["maxItems"] == fields["constraints"]["maxItems"] == 0
    assert set(fields["output_intent"]["enum"]) == {"answer", "list", "summary"}


@pytest.mark.parametrize(
    "query",
    [
        "仅依据附件，按仓库比较两个月的库存数量和变动比例，以吨为单位。",
        "核对文件内第三季度的退款额，并列出对应行号。",
    ],
)
def test_attachment_conditions_survive_in_native_query(query):
    routing, model, store, _, envelope, packet = _case(query=query)
    routing.attachment_shipment_continuation_enabled = True
    routing._semantic_task_context_enabled = True
    calls = []

    def generate(text, memory, *, semantic_goals, attachment_context):
        calls.append((text, memory, attachment_context))
        prompt = task_prompt(text, "", semantic_goals, attachment_context=attachment_context)
        example = json.JSONDecoder().raw_decode(prompt.split("附件分析字段示例：", 1)[1])[0]
        raw = json.dumps(
            {
                "schema_version": "semantic-task-candidate.v1",
                "requirements": [
                    {**example, "span": {"start": 0, "end": len(text)}, "objective": text}
                ],
                "desired_output": "analysis",
                "deliverable_spec": {"response_mode": "inline_analysis"},
                "confidence": 0.96,
            }
        )
        return adapt_task_candidate(raw, text, semantic_goals).model_dump_json()

    model.generate = generate
    result = routing.route(packet=packet, envelope=envelope)
    assert result.status == "proceed"
    assert result.goals[0].standalone_query == query
    assert calls == [(query, [], True)] and store.calls
