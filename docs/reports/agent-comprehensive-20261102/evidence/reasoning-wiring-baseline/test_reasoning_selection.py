import pytest
from pydantic import ValidationError

from app.domain.model_access.reasoning import apply_reasoning, reasoning_levels
from app.domain.model_access.tool_turn import ToolMessageV1
from app.domain.context.chat_request_binding import chat_request_binding
from app.schemas.chat import ChatRequest
from app.tests.test_office_model_broker import model, request, reply


@pytest.mark.parametrize('provider,model_id,levels', [
    ('deepseek', 'deepseek-flash', ('none', 'low', 'high', 'max')),
    ('deepseek', 'deepseek-v4-pro', ('none', 'low', 'high', 'max')),
    ('glm', 'glm-5.3', ('low', 'high', 'max')),
    ('glm', 'glm-5.1', ()), ('custom', 'deepseek-flash', ()),
])
def test_only_documented_model_provider_pairs(provider, model_id, levels):
    assert reasoning_levels(provider, model_id) == levels
    with pytest.raises(ValueError):
        apply_reasoning({'model': model_id}, provider, 'ultra')


@pytest.mark.parametrize('effort', ['none', 'low', 'high', 'max'])
def test_real_transport_preserves_effort_budget_and_tool_continuation(effort):
    response = reply()
    response['model'] = 'deepseek-flash'
    response['choices'][0]['message']['reasoning_content'] = 'Synthetic private continuity.'
    generator, client = model(adapter_id='openai_compatible', provider_key='deepseek',
                              model_id='deepseek-flash', response=response)
    generator._model = generator._model.model_copy(update={'reasoning_effort': effort})
    turn = request()
    turn['model'] = 'deepseek-flash'
    first = generator.complete_tool_turn(turn, timeout=5)
    wire = client.calls[-1][1]['payload']
    assert wire['reasoning_effort'] == effort
    assert wire['thinking']['type'] == ('disabled' if effort == 'none' else 'enabled')
    assert wire['max_tokens'] == turn['max_tokens']
    message = first['choices'][0]['message']
    assert ('reasoning_content' in message) == (effort != 'none')
    turn['messages'].extend([message, {'role': 'tool', 'tool_call_id': 'call-1', 'content': 'done'}])
    final = reply(tool=False)
    final['model'] = 'deepseek-flash'
    client.responses = final
    generator.complete_tool_turn(turn, timeout=5)
    assert client.calls[-1][1]['payload']['messages'][-2] == message


def test_reasoning_does_not_allow_forced_tool_choice_or_invalid_roles():
    with pytest.raises(ValueError, match='TOOL_CHOICE'):
        apply_reasoning({'model': 'deepseek-flash', 'tool_choice': 'required'}, 'deepseek', 'max')
    with pytest.raises(ValidationError):
        ToolMessageV1(role='user', content='hello', reasoning_content='forged')
    with pytest.raises(ValueError):
        apply_reasoning({'model': 'glm-5.3'}, 'glm', 'none')


def test_effort_changes_request_identity_and_invalid_levels_fail():
    old = ChatRequest(message='hello')
    selected = old.model_copy(update={'reasoning_effort': 'max'})
    assert chat_request_binding(old) != chat_request_binding(selected)
    with pytest.raises(ValidationError):
        ChatRequest(message='hello', reasoning_effort='unsupported')


def test_langchain_keeps_private_reasoning_only_in_tool_history():
    from langchain_core.messages import HumanMessage, ToolMessage
    from app.infrastructure.llm.bounded_agent_model import BoundedAgentModel
    response = reply()
    response['model'] = 'deepseek-flash'
    response['choices'][0]['message']['reasoning_content'] = 'Synthetic private continuity.'
    generator, client = model(adapter_id='openai_compatible', provider_key='deepseek',
                              model_id='deepseek-flash', response=response)
    generator._model = generator._model.model_copy(update={'reasoning_effort': 'max'})
    agent = BoundedAgentModel(adapter_factory=lambda: generator, before_call=lambda: 10,
                              record_call=lambda _: None, require_source_submission=lambda: True)
    tools = request()['tools']
    first = agent.invoke([HumanMessage(content='hello')], tools=tools)
    assert first.content == ''
    assert first.additional_kwargs['reasoning_content'] == 'Synthetic private continuity.'
    assert 'tool_choice' not in client.calls[-1][1]['payload']
    client.responses = {**reply(tool=False), 'model': 'deepseek-flash'}
    agent.invoke([HumanMessage(content='hello'), first, ToolMessage(content='done', tool_call_id='call-1')], tools=tools)
    assert client.calls[-1][1]['payload']['messages'][-2]['reasoning_content'] == first.additional_kwargs['reasoning_content']
