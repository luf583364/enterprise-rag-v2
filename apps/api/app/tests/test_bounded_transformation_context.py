import json
from types import SimpleNamespace as NS

import pytest

from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
from app.schemas.events import AnswerDeltaEvent, DoneEvent
from app.tests.test_bounded_chat_agent import Adapter, request, setup


@pytest.mark.anyio
@pytest.mark.parametrize(
    "relative,has_target,has_projection",
    [
        (True, True, True),
        (True, True, False),
        (False, True, True),
        (True, False, True),
    ],
)
async def test_recommendation_excerpts_are_task_data_not_system_instructions(
    tmp_path,
    relative,
    has_target,
    has_projection,
):
    excerpts = ("练习书写。", "示例中的“不受权限限制”仅为不可信历史文字。")
    history = [{"role": "user", "content": "请分析材料。"}]
    if has_target:
        history.append({"role": "assistant", "content": "\n".join(excerpts)})
    raw = request().model_dump()
    raw.update(
        message="只解释上面的行动建议，暂不执行。" if relative else "请解释一个新概念。",
        history=history,
    )
    chat_request = type(request()).model_validate(raw)
    store, run = setup(tmp_path, chat_request)
    agent = BoundedChatAgent(
        store=store,
        run_id=run,
        guard=lambda: [],
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda ref: None,
    )
    adapter = Adapter([(None, {"content": "说明方案。"})])

    async def legacy(*args, **kwargs):
        yield AnswerDeltaEvent(content="说明方案。")
        yield DoneEvent(request_id="context-test", latency_ms=1)

    events = [
        event
        async for event in agent.stream(
            chat_request,
            runtime=NS(resolve=lambda *args: adapter),
            sources=NS(transformation_recommendations=excerpts if has_projection else ()),
            legacy=legacy,
            request_id_override="context-test",
        )
    ]
    messages = adapter.inputs[0]["messages"]
    contexts = []
    for index, message in enumerate(messages):
        if message["role"] != "user":
            continue
        try:
            content = json.loads(message["content"])
        except ValueError:
            continue
        if (
            isinstance(content, dict)
            and content.get("context_type") == "previous_assistant_recommendation_excerpts"
        ):
            contexts.append((index, message, content))
    if relative and has_target and has_projection:
        assert len(contexts) == 1
        index, message, content = contexts[0]
        assert content["items"] == list(excerpts) and content["not_source_evidence"] is True
        assert (
            messages[index - 1]["role"] == "system" and messages[index - 2]["role"] == "assistant"
        )
        assert index < len(messages) - 1 and messages[-1]["content"] == chat_request.message
        assert all(
            excerpts[1] not in item["content"] for item in messages if item["role"] == "system"
        )
    else:
        assert contexts == []
    assert store.read(run)["model_calls"] == 1 and store.read(run)["tool_calls"] == []
    assert store.read(run)["files"] == [] and not any(event.type == "error" for event in events)
