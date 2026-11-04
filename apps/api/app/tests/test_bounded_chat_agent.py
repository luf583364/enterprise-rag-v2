import json
from pathlib import Path
from types import SimpleNamespace
import time

import pytest

from app.application.bounded_chat_agent import BoundedChatAgent
from app.infrastructure.storage.bounded_agent_runs import AgentRunStore
from app.schemas.chat import ChatRequest


@pytest.fixture
def anyio_backend():return 'asyncio'


def request(**values):
    return ChatRequest(message='整理清单，负责人待定。请生成Excel。',session_id='owned-session',
                       client_correlation_id='original-request',expected_session_revision=0,**values)


def setup(tmp_path,chat_request=None):
    store=AgentRunStore(tmp_path/'runs');state,_=store.bind('owner',chat_request or request(),300)
    return store,state['run_id']


def test_same_request_replays_but_changed_input_conflicts(tmp_path):
    store,run=setup(tmp_path)
    assert store.bind('owner',request(),300)[1] is False
    with pytest.raises(ValueError,match='input_conflict'):
        store.bind('owner',request().model_copy(update={'message':'different'}),300)
    with pytest.raises(ValueError,match='session_run_in_progress'):
        store.bind('owner',request().model_copy(update={'client_correlation_id':'another'}),300)
    assert AgentRunStore(store.root).read(run)['model_calls']==0


def test_new_transport_negotiation_does_not_rebind_old_task(tmp_path):
    store,run=setup(tmp_path)
    store.change(run,lambda s:s['payload'].pop('verified_section_stream_version',None))
    changed=request().model_copy(update={'verified_section_stream_version':'verified-section-stream.v1'})
    assert store.bind('owner',changed,300)[1] is False


def test_model_accounting_deadline_and_cancel_survive_restart(tmp_path):
    store,run=setup(tmp_path)
    deadline=store.read(run)['deadline']
    assert deadline is None
    assert store.reserve_model(run) is None
    for _ in range(11):store.reserve_model(run)
    restarted=AgentRunStore(store.root)
    assert restarted.read(run)['model_calls']==12
    restarted.reserve_model(run)
    assert restarted.read(run)['model_calls']==13 and restarted.read(run)['deadline']==deadline
    store.update(run,status='cancelled')
    with pytest.raises(RuntimeError,match='CANCELLED'):store.reserve_model(run)
    store.update(run,status='failed',deadline=time.time()-1)
    with pytest.raises(TimeoutError):store.reserve_model(run)


def test_model_without_execution_deadline_keeps_published_output_budget():
    from app.infrastructure.llm.bounded_agent_model import BoundedAgentModel
    class CapturingAdapter(Adapter):
        def office_binding_metadata(self):return {'model':'deepseek-v4-pro','max_output_tokens':32768}
        def complete_tool_turn(self,payload,**kwargs):
            self.options=kwargs
            return super().complete_tool_turn(payload,**kwargs)
    adapter=CapturingAdapter([(None,{'content':'done'})])
    model=BoundedAgentModel(adapter_factory=lambda:adapter,before_call=lambda:None,
        record_call=lambda _:None,require_source_submission=lambda:True)
    model.invoke('Read the source',tools=[{'type':'function','function':{
        'name':'read_attachment','description':'Read authorized source',
        'parameters':{'type':'object','properties':{}}}}])
    assert adapter.options['timeout'] is None
    assert adapter.inputs[0]['max_tokens']==32768
    assert not any('Execution time remaining' in message.get('content','')
                   for message in adapter.inputs[0]['messages'])


class Adapter:
    def __init__(self,turns):self.turns=iter(turns);self.inputs=[]
    def office_binding_metadata(self):return {'model':'fake','max_output_tokens':1000}
    def complete_tool_turn(self,payload,**kwargs):
        from app.domain.model_access.tool_turn import ToolTurnRequestV1
        ToolTurnRequestV1.model_validate(payload)
        self.inputs.append(payload)
        name,args=next(self.turns)
        if isinstance(args,Exception):raise args
        message={'role':'assistant','content':args.get('content','完成')} if name is None else {
            'role':'assistant','content':None,'tool_calls':[{'id':f'call-{len(self.inputs)}','type':'function',
                'function':{'name':name,'arguments':json.dumps(args,ensure_ascii=False)}}]}
        return {'choices':[{'message':message}]}


def until_stopped(tmp_path, turn, *, after, stop):
    """An inexhaustible fake transport; only actual journal controls stop the graph."""
    count=0
    while True:
        count+=1
        if count==after:
            store=AgentRunStore(tmp_path/'runs')
            run=store.list('owner','owned-session')[0]['run_id']
            if stop=='cancelled':store.update(run,status='cancelled')
            else:store.update(run,deadline=time.time()-1)
        yield turn


def table(sheet='事项',source='user-input'):
    return {'table':{'sheet_name':sheet,'columns':['事项','负责人'],
                    'rows':[{'source_ref':source,'quote':'整理清单，负责人待定。','values':['整理清单',None]}]}}


async def run_agent(tmp_path,turns,*,read=None,query=None,delegate=None,read_manifest=None,read_generated_tables=lambda ref:(),chat_request=None):
    chat_request=chat_request or request()
    store,run=setup(tmp_path,chat_request);adapter=Adapter(turns);bindings=[]
    agent=BoundedChatAgent(store=store,run_id=run,guard=lambda:[],query=query,
        read_sources=read or (lambda:()),read_manifest=read_manifest,read_generated_tables=read_generated_tables,bind_sources=bindings.append)
    async def legacy(*args,**kwargs):
        raise AssertionError('unexpected legacy invocation')
        yield
    events=[e async for e in agent.stream(chat_request,runtime=SimpleNamespace(resolve=lambda *a:adapter),
        sources=None,legacy=delegate or legacy,request_id_override='test-request')]
    return store.read(run),adapter.inputs,events,agent


@pytest.mark.anyio
@pytest.mark.parametrize('query,expected_context', [
    ('把上面的行动建议整理为表格。', True),
    ('回到上面对《视频总结.docx》的完整分析，把其中的可执行原文方法和补充建议一并整理成 Excel 行动清单。', True),
    ('根据文档上面对项目的完整分析计算成本。', False),
])
async def test_prior_output_reference_designates_existing_history_without_copying_its_content(tmp_path,query,expected_context):
    old='原文观点与明确补充建议均需保留。'
    original=request().model_dump()
    original.update(message=query,history=[
        {'role':'user','content':'分析材料。'},{'role':'assistant','content':old}])
    state,inputs,events,_=await run_agent(tmp_path,[(None,{'content':'格式说明'})],
        chat_request=ChatRequest.model_validate(original))
    messages=inputs[0]['messages']
    previous=next(i for i,m in enumerate(messages) if m['role']=='assistant')
    assert (messages[previous+1]['role']=='system') is expected_context
    assert any('input being transformed' in m.get('content','') for m in messages) is expected_context
    assert sum(old in (m.get('content') or '') for m in messages)==1
    assert state['model_calls']==1 and state['tool_calls']==[]


@pytest.mark.anyio
async def test_real_graph_passes_read_result_into_write_and_generates_exact_file(tmp_path):
    source=SimpleNamespace(source_id='attachment',text='整理清单，负责人待定。',content_sha256='a'*64,
                           text_sha256='b'*64,source_version='1')
    state,inputs,events,_=await run_agent(tmp_path,[('read_attachment',{'attachment_ref':'attachment'}),
        ('write_extracted_excel',table(source='attachment')),(None,{})],read=lambda:[source])
    assert state['model_calls']==3 and len(state['files'])==1
    assert any(m['role']=='tool' and '整理清单' in m['content'] for m in inputs[1]['messages'])
    assert state['files'][0]['rows']==[['整理清单','待确认']]
    assert not any(e.type=='error' for e in events)


@pytest.mark.anyio
@pytest.mark.parametrize('model_id',['deepseek-flash','deepseek-v4-pro','legacy-model'])
async def test_source_submission_choice_preserves_model_tool_selection_and_final_answer(tmp_path,monkeypatch,model_id):
    monkeypatch.setattr(Adapter,'office_binding_metadata',lambda self:{'model':model_id,'max_output_tokens':1000})
    source=SimpleNamespace(source_id='attachment',text='整理清单，负责人待定。',content_sha256='a'*64,
        text_sha256='b'*64,source_version='1')
    state,inputs,events,_=await run_agent(tmp_path,[('read_attachment',{'attachment_ref':'attachment'}),
        ('write_extracted_excel',table(source='attachment')),(None,{})],read=lambda:[source])
    assert 'tool_choice' not in inputs[0]
    assert inputs[1].get('tool_choice')==('required' if model_id.startswith('deepseek-') else None)
    assert not any('main model calls remain' in m.get('content','') for m in inputs[1]['messages'])
    assert 'tool_choice' not in inputs[2]
    assert state['model_calls']==3 and len(state['files'])==1
    assert not any(event.type=='error' for event in events)


@pytest.mark.anyio
async def test_invalid_parameters_reach_next_turn_without_side_effects(tmp_path):
    state,inputs,events,_=await run_agent(tmp_path,[('write_extracted_excel',table('bad/name')),
        ('write_extracted_excel',table()),(None,{})])
    errors=[m for m in inputs[1]['messages'] if m['role']=='tool']
    assert json.loads(errors[0]['content'])['side_effects'] is False
    assert len(state['files'])==1 and state['model_calls']==3
    assert [t['outcome'] for t in state['tool_calls']][-1]=='completed'


def syntax_failure(name='write_extracted_excel'):
    from app.domain.model_access.tool_turn import ToolArgumentSyntaxDiagnosticV1
    from app.infrastructure.llm.model_access_generator import InvalidToolArgumentsError
    return InvalidToolArgumentsError(ToolArgumentSyntaxDiagnosticV1(
        name=name,id='malformed-call',arguments='{"table":}}',
        error='Expecting value; line 1, column 10, position 9'))


@pytest.mark.anyio
async def test_malformed_arguments_return_to_same_graph_without_execution(tmp_path):
    state,inputs,events,_=await run_agent(tmp_path,[('write_extracted_excel',syntax_failure()),
        ('write_extracted_excel',table()),(None,{})])
    assert state['model_calls']==3 and len(state['files'])==1
    assert len(state['tool_calls'])==1
    feedback=inputs[1]['messages']
    assert feedback[-1]['role']=='user' and 'not executed' in feedback[-1]['content']
    assert any('malformed-call' in message.get('content','') for message in feedback)
    assert not any(message.get('tool_calls') for message in feedback)
    assert not any('bounded_tool_arguments_invalid' in message for message in feedback)
    assert state['model_measurements'][0]['invalid_tool_arguments'] is True
    assert not any(event.type=='error' for event in events)


@pytest.mark.anyio
async def test_repeated_malformed_arguments_continue_until_real_deadline(tmp_path):
    state,inputs,events,_=await run_agent(tmp_path,until_stopped(tmp_path,
        ('write_extracted_excel',syntax_failure()),after=7,stop='deadline'))
    assert state['model_calls']==len(inputs)==7
    assert state['files']==[] and state['tool_calls']==[]
    assert state['error']=='AGENT_DEADLINE_EXCEEDED'
    assert any(event.type=='error' for event in events)


@pytest.mark.anyio
@pytest.mark.parametrize('stop', ['cancelled','deadline'])
async def test_malformed_response_cannot_retry_after_cancel_or_deadline(tmp_path,stop):
    store,run=setup(tmp_path)
    class StoppedAdapter(Adapter):
        def complete_tool_turn(self,payload,**kwargs):
            self.inputs.append(payload)
            if stop=='cancelled':store.update(run,status='cancelled')
            else:store.update(run,deadline=time.time()-1)
            raise syntax_failure()
    adapter=StoppedAdapter([])
    agent=BoundedChatAgent(store=store,run_id=run,guard=lambda:[],query=None,
        read_sources=lambda:(),bind_sources=lambda ref:None)
    async def legacy(*args,**kwargs):
        raise AssertionError('unexpected delegated call')
        yield
    events=[event async for event in agent.stream(request(),runtime=SimpleNamespace(resolve=lambda *a:adapter),
        sources=None,legacy=legacy,request_id_override='test-request')]
    state=store.read(run)
    assert len(adapter.inputs)==state['model_calls']==1
    assert state['files']==[] and state['tool_calls']==[]
    assert any(event.type=='error' for event in events)


@pytest.mark.anyio
async def test_export_reuses_verified_file_and_refuses_changed_values(tmp_path):
    state,_,_,agent=await run_agent(tmp_path,[('write_extracted_excel',table()),(None,{})])
    path=agent.store.path(agent.run_id)/'extracted.xlsx';before=path.stat().st_mtime_ns
    agent.export('extracted','事项',['事项','负责人'],[['整理清单','待确认']],[('user-input','原文摘录',1)])
    assert path.stat().st_mtime_ns==before
    with pytest.raises(ValueError,match='CONTENT_CONFLICT'):
        agent.export('extracted','事项',['事项','负责人'],[['另一个事项','待确认']])


@pytest.mark.anyio
async def test_disjoint_periods_preserve_all_rows_in_one_table_and_download(tmp_path):
    calls=[]
    async def query(rule,start,end):
        calls.append((rule,start,end))
        return {'columns':['month','count'],'rows':[[start[:7],10]],'source_id':'sales',
                'source_profile':'validation_snapshot','period_start':start,'period_end_exclusive':end}
    periods=[{'period_start':'2025-01-01','period_end_exclusive':'2025-04-01'},
             {'period_start':'2025-07-01','period_end_exclusive':'2025-10-01'}]
    state,_,events,_=await run_agent(tmp_path,[('fixed_monthly_query',
        {'rule_id':'sales_order_count','periods':periods,'excel':True}),(None,{})],query=query)
    assert len(calls)==2 and state['model_calls']==2
    tables=[e for e in events if e.type=='table']
    assert len(tables)==1 and tables[0].rows==[['2025-01',10],['2025-07',10]]
    assert len(state['files'])==1 and state['files'][0]['rows']==tables[0].rows


@pytest.mark.anyio
async def test_read_without_write_uses_grounded_attachment_delivery(tmp_path):
    from app.schemas.events import AnswerDeltaEvent, DoneEvent
    source=SimpleNamespace(source_id='attachment',text='original cells',content_sha256='a'*64,
                           text_sha256='b'*64,source_version='1')
    calls=[]
    async def delegate(request,**kwargs):
        calls.append(kwargs['attachment_capability'])
        yield AnswerDeltaEvent(content='verified original cells')
        yield DoneEvent(request_id='test-request',latency_ms=1)
    state,_,events,_=await run_agent(tmp_path,[('read_attachment',{'attachment_ref':'attachment'}),(None,{})],
        read=lambda:[source],delegate=delegate)
    assert calls==[True] and state['delegation']=='attachment'
    assert [e.content for e in events if e.type=='answer_delta']==['verified original cells']


@pytest.mark.anyio
@pytest.mark.parametrize('owned',[True,False])
async def test_submission_before_read_recovers_only_for_authorized_source(tmp_path,owned):
    from app.schemas.events import AnswerDeltaEvent,DoneEvent
    source=SimpleNamespace(source_id='attachment',text='材料原文。',content_sha256='a'*64,
        text_sha256='b'*64,source_version='1')
    proposal={'claims':[{'source_refs':['attachment'],'document':{'slot':'conclusion','body':'材料原文。'}}]}
    received=[]
    async def delegate(request,**kwargs):
        received.append(kwargs['attachment_analysis_draft'])
        yield AnswerDeltaEvent(content='核验后的答案')
        yield DoneEvent(request_id='test-request',latency_ms=1)
    state,inputs,events,_=await run_agent(tmp_path,[('submit_attachment_analysis',{'draft':proposal}),
        ('read_attachment',{'attachment_ref':'attachment'}),('submit_attachment_analysis',{'draft':proposal})],
        read=lambda:[source] if owned else [],delegate=delegate)
    if owned:
        assert state['model_calls']==3 and len(received)==1
        assert any('read_required' in m.get('content','') for m in inputs[1]['messages'])
        assert not any(event.type=='error' for event in events)
    else:
        assert len(inputs)==1 and received==[]
        assert state['error']=='AGENT_ATTACHMENT_OUT_OF_SCOPE'


@pytest.mark.anyio
@pytest.mark.parametrize('corrected',[True,False])
async def test_long_free_answer_returns_to_original_graph_for_structured_submission(tmp_path,corrected):
    from app.schemas.events import AnswerDeltaEvent,DoneEvent
    long_answer='未经核验的长正文。'*300
    source=SimpleNamespace(source_id='attachment',text='原文建议练习复述。',content_sha256='a'*64,
        text_sha256='b'*64,source_version='1')
    received=[]
    async def delegate(request,**kwargs):
        received.append(kwargs['attachment_analysis_draft'])
        yield AnswerDeltaEvent(content='核验后的结构化结果')
        yield DoneEvent(request_id='test-request',latency_ms=1)
    from itertools import chain
    turns=([('read_attachment',{'attachment_ref':'attachment'}),(None,{'content':long_answer}),
        ('submit_attachment_analysis',{'draft':{'claims':[{'source_refs':['attachment'],
          'document':{'slot':'conclusion','body':'材料建议练习复述。'}}]}})]
        if corrected else chain([('read_attachment',{'attachment_ref':'attachment'})],
            until_stopped(tmp_path,(None,{'content':long_answer}),after=4,stop='deadline')))
    state,inputs,events,_=await run_agent(tmp_path,turns,read=lambda:[source],delegate=delegate)
    assert state['model_calls']==len(inputs)==(3 if corrected else 5)
    assert inputs[2]['messages'][-1]['role']=='user'
    assert 'Call submit_attachment_analysis' in inputs[2]['messages'][-1]['content']
    assert sum(t['name']=='read_attachment' for t in state['tool_calls'])==1
    assert any(op.get('reason_code')=='AGENT_ANALYSIS_FORMAT_INVALID'
        for op in state['execution_progress']['operations'])
    delivered=[event.content for event in events if event.type=='answer_delta']
    assert delivered==(['核验后的结构化结果'] if corrected else [])
    assert len(received)==(1 if corrected else 0)
    if not corrected:assert state['error']=='AGENT_DEADLINE_EXCEEDED'


@pytest.mark.anyio
@pytest.mark.parametrize('disposition,expected', [('reject','failed'),('clarify','completed')])
async def test_delegated_terminal_route_preserves_rejection_without_error_event(tmp_path,disposition,expected):
    from app.schemas.events import AnswerDeltaEvent, DoneEvent, RouteEvent
    async def delegate(request,**kwargs):
        yield RouteEvent(route='clarify',reason='ATTACHMENT_PRIMARY_FAILED',
                         flags={'route_plan_disposition':disposition})
        yield AnswerDeltaEvent(content='请查看交付说明')
        yield DoneEvent(request_id='test-request',latency_ms=1)
    state,_,events,_=await run_agent(tmp_path,[('existing_runtime',{})],delegate=delegate)
    assert state['execution_progress']['status']==expected
    assert state['files']==[]
    assert any(e.type=='route' for e in events)


@pytest.mark.anyio
async def test_real_graph_can_recover_beyond_old_call_and_recursion_limits(tmp_path):
    state,inputs,events,_=await run_agent(tmp_path,
        [('write_extracted_excel',table('bad/name'))]*9+
        [('write_extracted_excel',table()),(None,{})])
    assert state['model_calls']==len(inputs)==11
    assert len(state['files'])==1 and state['files'][0]['rows']==[['整理清单','待确认']]
    assert not any(e.type=='error' for e in events)
    # Each retry is the original graph's next model turn, with the prior tool error.
    assert all(any(m['role']=='tool' and 'invalid_parameters' in m.get('content','')
                   for m in payload['messages']) for payload in inputs[1:10])


@pytest.mark.anyio
@pytest.mark.parametrize('stop,expected', [('cancelled','AGENT_CANCELLED'),('deadline','AGENT_DEADLINE_EXCEEDED')])
async def test_repeated_invalid_parameters_cannot_call_after_cancellation_or_deadline(tmp_path,stop,expected):
    state,inputs,events,_=await run_agent(tmp_path,until_stopped(tmp_path,
        ('write_extracted_excel',table('bad/name')),after=8,stop=stop))
    assert state['model_calls']==len(inputs)==8 and state['files']==[]
    assert state['error']==expected
    assert any(e.type=='error' for e in events)


@pytest.mark.anyio
async def test_export_failure_resume_reuses_query_result_and_original_checkpoint(tmp_path,monkeypatch):
    import app.application.bounded_chat_agent as module
    original=module.write_table_candidate; writes=[];queries=[]
    def writer(*args,**kwargs):
        writes.append(1)
        if len(writes)==1:raise OSError('temporary output failure')
        return original(*args,**kwargs)
    monkeypatch.setattr(module,'write_table_candidate',writer)
    async def query(rule,start,end):
        queries.append(1)
        return {'columns':['month','count'],'rows':[['2025-01',10]],'source_id':'sales',
                'source_profile':'validation_snapshot','period_start':start,'period_end_exclusive':end}
    state,_,events,agent=await run_agent(tmp_path,[('fixed_monthly_query',{'rule_id':'sales_order_count',
        'period_start':'2025-01-01','period_end_exclusive':'2025-02-01','excel':True})],query=query)
    assert any(e.type=='error' for e in events) and len(queries)==1
    agent.store.update(agent.run_id,resume=True,error=None)
    adapter=Adapter([(None,{})])
    events=[e async for e in agent.stream(request(),runtime=SimpleNamespace(resolve=lambda *a:adapter),
        sources=None,legacy=None,request_id_override='resumed')]
    assert not any(e.type=='error' for e in events)
    assert len(queries)==1 and len(writes)==2 and len(agent.state()['files'])==1
    assert agent.state()['model_calls']==2


def test_flag_is_off_by_default_and_mirrored_without_enabling_shared_runtime(monkeypatch):
    import yaml
    from app.core.config import FeatureFlags
    monkeypatch.delenv('FF_V2_BOUNDED_CHAT_AGENT_V1',raising=False)
    assert FeatureFlags(_env_file=None).bounded_chat_agent_v1 is False
    root=Path(__file__).resolve().parents[4]
    for name in ['.env','.env.example']:
        assert 'FF_V2_BOUNDED_CHAT_AGENT_V1=false' in (root/name).read_text(encoding='utf-8')
    for name in ['application.local.yaml','application.example.yaml']:
        assert yaml.safe_load((root/'apps/api/config'/name).read_text(encoding='utf-8'))['feature_flags']['bounded_chat_agent_v1'] is False


@pytest.mark.anyio
async def test_published_transport_duplicate_arguments_recover_through_graph_and_real_excel(tmp_path):
    from copy import deepcopy
    from openpyxl import load_workbook
    from pydantic import ValidationError
    from app.domain.model_access.tool_turn import ToolTurnRequestV1
    from app.tests.test_model_access_generator import FakeClient
    from app.tests.test_office_model_broker import model, reply

    source=SimpleNamespace(source_id='attachment',text='整理清单，负责人待定。',
        content_sha256='a'*64,text_sha256='b'*64,source_version='1')
    store,run=setup(tmp_path)
    valid=json.dumps(table(source='attachment'),ensure_ascii=False)
    # A non-document nested key: neither the first nor last sheet name may be selected.
    invalid=valid.replace('"sheet_name": "事项"','"sheet_name": "must-not-write", "sheet_name": "事项"')
    assert invalid!=valid
    turns=[('read_attachment',json.dumps({'attachment_ref':'attachment'})),
           ('write_extracted_excel',invalid),('write_extracted_excel',valid),(None,None)]

    class Client(FakeClient):
        def request_json(self,policy,url,**kwargs):
            number=len(self.calls)
            assert number<len(turns), 'Unexpected extra model request'
            payload=kwargs['payload']
            if number==2:
                state=store.read(run)
                assert state['files']==[]
                assert [call['name'] for call in state['tool_calls']]==['read_attachment']
                assert not list(store.path(run).glob('*.xlsx'))
                diagnostics=[json.loads(message['content']) for message in payload['messages']
                    if message['role']=='assistant' and 'invalid_tool_arguments' in (message.get('content') or '')]
                assert len(diagnostics)==1
                assert diagnostics[0]['arguments']==invalid and diagnostics[0]['executed'] is False
                assert 'Duplicate JSON object key' in diagnostics[0]['error']
                assert payload['messages'][-1]['role']=='user' and 'not executed' in payload['messages'][-1]['content']
            for message in payload['messages']:
                for call in message.get('tool_calls',[]):
                    assert call['id']!='transport-2' and call['function']['arguments']!=invalid
                assert message.get('tool_call_id')!='transport-2'
            name,arguments=turns[number]
            response=reply(tool=name is not None)
            if name is not None:
                call=response['choices'][0]['message']['tool_calls'][0]
                call.update(id=f'transport-{number+1}')
                call['function']={'name':name,'arguments':arguments}
            self.responses=response
            return super().request_json(policy,url,**kwargs)

    client=Client(None)
    generator,_=model(client=client)
    agent=BoundedChatAgent(store=store,run_id=run,guard=lambda:[],query=None,
        read_sources=lambda:[source],bind_sources=lambda ref:None)
    events=[event async for event in agent.stream(request(),
        runtime=SimpleNamespace(resolve=lambda *args:generator),sources=None,legacy=None,
        request_id_override='test-request')]
    state=store.read(run)
    assert len(client.calls)==state['model_calls']==4
    assert [call['name'] for call in state['tool_calls']]==['read_attachment','write_extracted_excel']
    assert state['model_measurements'][1]['invalid_tool_arguments'] is True
    assert len(state['files'])==1 and not any(event.type=='error' for event in events)
    assert state['execution_progress']['status']=='completed'
    book=load_workbook(store.path(run)/state['files'][0]['filename'])
    try:
        assert book.sheetnames==['事项','来源明细']
        assert list(book['事项'].values)==[('事项','负责人'),('整理清单','待确认')]
    finally:book.close()

    # Recovery is an outgoing-response diagnostic; the formal incoming history stays strict.
    first=client.calls[0][1]['payload']
    incoming={key:deepcopy(first[key]) for key in ('model','messages','tools')}
    incoming['messages'].append({'role':'assistant','content':None,'tool_calls':[{
        'id':'transport-2','type':'function',
        'function':{'name':'write_extracted_excel','arguments':invalid}}]})
    with pytest.raises(ValidationError,match='duplicate JSON key'):
        ToolTurnRequestV1.model_validate(incoming)
