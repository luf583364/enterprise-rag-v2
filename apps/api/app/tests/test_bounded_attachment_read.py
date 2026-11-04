import json
from hashlib import sha256

import pytest

from app.domain.agent_run.attachment_read import AttachmentReadSource, select_attachment_read
from app.domain.context.attachment_analysis import AttachmentAnalysisManifestV1, AttachmentSegmentV1, AttachmentSourceLocatorV1
from app.tests.test_bounded_chat_agent import run_agent


def source():
    texts=['历史口径说明。'*1500, '实际验收：2024年完成92项，范围为已验收项目；100项为规划目标。']
    manifest=AttachmentAnalysisManifestV1(attachment_ref='attachment',file_name='年份与验收.docx',
        content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        content_hash=sha256('\n'.join(texts).encode()).hexdigest(),segments=tuple(
            AttachmentSegmentV1(segment_id=f'block:{i}',kind='text',text=text,
                locator=AttachmentSourceLocatorV1(source_span=f'paragraph:{i}')) for i,text in enumerate(texts)))
    return AttachmentReadSource(manifest,'version-1','a'*64)


def test_partial_read_keeps_original_locations_and_targeted_reread():
    first=select_attachment_read(source())
    assert first['read_scope']=='partial' and '完成92项' not in first['text']
    assert first['next_chunk_id'] and first['unread_chunk_count']>0
    second=select_attachment_read(source(),query='实际验收')
    assert '完成92项' in second['text']
    assert second['read_chunks'][0]['locator']['source_span']=='paragraph:1'
    assert second['manifest_hash']==first['manifest_hash']
    with pytest.raises(ValueError,match='CHUNK_UNKNOWN'):
        select_attachment_read(source(),chunk_ids=['other-source'])


def test_literal_query_miss_explains_recovery_without_claiming_absence():
    result=select_attachment_read(source(),query='历史口径 实际验收')
    assert result['matching_chunk_count']==0 and result['text']==''
    assert result['query_mode']=='exact_substring'
    assert 'omit query and chunk_ids' in result['read_hint']
    assert result['index']


@pytest.mark.anyio
async def test_sequential_pages_reach_beyond_visible_index_and_bind_all_read_text(tmp_path):
    from app.schemas.events import DoneEvent

    texts = [f'Inspection result {i}: safe' for i in range(70)]
    manifest = AttachmentAnalysisManifestV1(attachment_ref='attachment', file_name='inspections.docx',
        content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        content_hash=sha256('\n'.join(texts).encode()).hexdigest(), segments=tuple(
            AttachmentSegmentV1(segment_id=f'block:{i}', kind='text', text=text,
                locator=AttachmentSourceLocatorV1(source_span=f'paragraph:{i}')) for i, text in enumerate(texts)))
    material = AttachmentReadSource(manifest, 'v1', 'a'*64)
    first = select_attachment_read(material)
    second = select_attachment_read(material, start_at_chunk_id=first['next_chunk_id'])
    assert not first['index_complete']
    assert second['next_chunk_id'] not in {item['chunk_id'] for item in first['index']}
    with pytest.raises(ValueError, match='SELECTION_CONFLICT'):
        select_attachment_read(material, query='safe', start_at_chunk_id=first['next_chunk_id'])

    async def legacy(*args, **kwargs):
        assert len(kwargs['attachment_analysis_draft'].claims[0].source_chunk_ids) == 70
        yield DoneEvent(request_id='test-request', latency_ms=1)

    state, inputs, events, _ = await run_agent(tmp_path, [
        ('read_attachment', {'attachment_ref':'attachment'}),
        ('read_attachment', {'attachment_ref':'attachment','start_at_chunk_id':first['next_chunk_id']}),
        ('read_attachment', {'attachment_ref':'attachment','start_at_chunk_id':second['next_chunk_id']}),
        ('submit_attachment_analysis', {'draft':{'claims':[{'source_refs':['attachment'],
            'document':{'slot':'conclusion','body':'Inspection results are recorded.'}}]}}),
    ], read_manifest=lambda ref:material, delegate=legacy)
    pages = [json.loads(item['content']) for item in inputs[-1]['messages'] if item['role']=='tool']
    assert [p['cumulative_read_scope'] for p in pages] == ['partial','partial','complete']
    assert [p['new_chunk_count'] for p in pages] == [32,32,6]
    assert [chunk['text'] for page in pages for chunk in page['read_chunks']] == texts
    assert not any(event.type=='error' for event in events)


@pytest.mark.anyio
async def test_tool_can_select_the_existing_read_limit_without_splitting_short_source(tmp_path):
    from app.domain.agent_run.attachment_read import READ_CHUNK_LIMIT
    from app.schemas.events import DoneEvent
    manifest=AttachmentAnalysisManifestV1(attachment_ref='attachment',file_name='短材料.docx',
        content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        content_hash='b'*64,segments=tuple(AttachmentSegmentV1(segment_id=f'block:{i}',kind='text',
            text=f'第{i}段坚持书写。',locator=AttachmentSourceLocatorV1(source_span=f'paragraph:{i}')) for i in range(10)))
    material=AttachmentReadSource(manifest,'version-1','a'*64)
    ids=[chunk['chunk_id'] for chunk in select_attachment_read(material)['read_chunks']]
    assert len(ids)==10
    async def legacy(*args,**kwargs):
        assert set(kwargs['attachment_analysis_draft'].claims[0].source_chunk_ids)==set(ids)
        yield DoneEvent(request_id='test-request',latency_ms=1)
    proposal={'claims':[{'source_refs':['attachment'],'document':{'slot':'conclusion','body':'材料建议坚持书写。'}}]}
    state,inputs,events,_=await run_agent(tmp_path,[
        ('read_attachment',{'attachment_ref':'attachment','query':'多项 关键词'}),
        ('read_attachment',{'attachment_ref':'attachment','chunk_ids':ids}),
        ('submit_attachment_analysis',{'draft':proposal}),
    ],read_manifest=lambda ref:material,delegate=legacy)
    definition=next(item for item in inputs[0]['tools'] if item['function']['name']=='read_attachment')
    assert definition['function']['parameters']['properties']['chunk_ids']['maxItems']==READ_CHUNK_LIMIT
    assert len(state['sources']['attachment']['read_chunks'])==10 and state['model_calls']==3
    assert not any(event.type=='error' for event in events)


def test_long_english_chunk_is_not_an_empty_non_advancing_read():
    original=source()
    segment=original.manifest.segments[0].model_copy(update={'text':'A detailed English source. '*350})
    manifest=original.manifest.model_copy(update={'segments':(segment,),
        'content_hash':sha256(segment.text.encode()).hexdigest()})
    result=select_attachment_read(AttachmentReadSource(manifest,'v1','a'*64))
    assert result['text'] and result['read_chunks']
    assert result['single_chunk_over_char_budget'] is True
    assert len(result['read_chunks'])==1


@pytest.mark.anyio
async def test_graph_passes_new_range_to_model_and_records_real_read_operations(tmp_path):
    gap={'missing':'2024实际完成数','impact':'规划与实际不可直接判为冲突',
         'target':'实际验收段落','stop_when':'确认年份、范围与实际值'}
    # The final ordinary response is delegated through the existing governed path.
    async def legacy(*args,**kwargs):
        from app.schemas.events import DoneEvent
        yield DoneEvent(request_id='test-request',latency_ms=1)
    state,inputs,events,_=await run_agent(tmp_path,[
        ('read_attachment',{'attachment_ref':'attachment'}),
        ('read_attachment',{'attachment_ref':'attachment','query':'实际验收','gap':gap}),
        (None,{}),
    ],read_manifest=lambda ref:source(),delegate=legacy)
    tool_results=[json.loads(item['content']) for item in inputs[2]['messages'] if item['role']=='tool']
    assert len(tool_results)==2 and tool_results[1]['new_chunk_count']>0
    assert '完成92项' in '\n'.join(chunk['text'] for chunk in tool_results[1]['read_chunks'])
    assert all('text' not in result for result in tool_results)
    operations=[item for item in state['execution_progress']['operations'] if item['kind']!='analyze']
    assert [op['kind'] for op in operations]==['read','read','verify']
    assert all(op['status']=='completed' and op['elapsed_ms']>=0 for op in operations)
    assert '规划与实际不可直接判为冲突' in operations[1]['detail']
    assert all(op['source_name']=='年份与验收.docx' for op in operations[:2])
    assert not any(event.type=='error' for event in events)


@pytest.mark.anyio
async def test_model_reads_one_copy_while_exact_excerpt_and_saved_source_keep_full_text(tmp_path):
    from app.tests.test_bounded_chat_agent import table
    marker='整理清单，负责人待定。'
    text='附件正文。'*80+marker
    manifest=AttachmentAnalysisManifestV1(attachment_ref='attachment',file_name='清单.docx',
        content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        content_hash=sha256(text.encode()).hexdigest(),segments=(AttachmentSegmentV1(
            segment_id='block:1',kind='text',text=text,
            locator=AttachmentSourceLocatorV1(source_span='paragraph:1')),))
    material=AttachmentReadSource(manifest,'version-1','a'*64)
    state,inputs,events,_=await run_agent(tmp_path,[
        ('read_attachment',{'attachment_ref':'attachment'}),
        ('write_extracted_excel',table(source='attachment')),(None,{})],
        read_manifest=lambda ref:material)
    result=next(message['content'] for message in inputs[1]['messages'] if message['role']=='tool')
    data=json.loads(result)
    assert result.count(marker)==1 and 'text' not in data
    assert data['read_chunks'][0]['text']==text
    assert data['read_chunks'][0]['locator']['source_span']=='paragraph:1'
    assert data['read_scope']=='complete' and data['read_chars']==len(text)
    assert data['content_sha256']==material.content_sha256 and data['manifest_hash']==manifest.manifest_hash
    assert state['sources']['attachment']['text']==text
    assert state['files'][0]['rows']==[['整理清单','待确认']]
    assert state['model_calls']==3 and not any(event.type=='error' for event in events)


@pytest.mark.anyio
async def test_multiple_distinct_gaps_can_be_read_before_export_beyond_three_calls(tmp_path):
    from openpyxl import load_workbook

    labels=('甲项', '乙项', '丙项', '丁项')
    texts=[f'{label}核对，负责人待定。'+'背景说明。'*1800 for label in labels]
    manifest=AttachmentAnalysisManifestV1(attachment_ref='attachment',file_name='多环节登记单.docx',
        content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        content_hash=sha256('\n'.join(texts).encode()).hexdigest(),segments=tuple(
            AttachmentSegmentV1(segment_id=f'block:{i}',kind='text',text=text,
                locator=AttachmentSourceLocatorV1(source_span=f'paragraph:{i}')) for i,text in enumerate(texts)))
    material=AttachmentReadSource(manifest,'version-1','a'*64)
    turns=[]
    for index,label in enumerate(labels):
        args={'attachment_ref':'attachment','query':label}
        if index:
            args['gap']={'missing':label+'登记内容','impact':'无法核对该环节',
                         'target':label+'原文','stop_when':'已读到该环节的事项及负责人'}
        turns.append(('read_attachment',args))
    turns.extend([
        ('write_extracted_excel',{'table':{'sheet_name':'核对事项','columns':['事项','负责人'],
            'rows':[{'source_ref':'attachment','quote':'丁项核对，负责人待定。',
                     'values':['丁项核对',None]}]}}),
        (None,{}),
    ])
    state,inputs,events,agent=await run_agent(tmp_path,turns,read_manifest=lambda ref:material)
    results=[json.loads(message['content']) for message in inputs[4]['messages'] if message['role']=='tool']
    assert len(results)==4 and all(result['new_chunk_count']>0 for result in results)
    assert all(any(label in chunk['text'] for chunk in result['read_chunks'])
               for label,result in zip(labels,results,strict=True))
    assert len(state['sources']['attachment']['read_chunks'])>=4
    assert state['model_calls']==len(inputs)==6 and len(state['files'])==1
    assert state['files'][0]['rows']==[['丁项核对','待确认']]
    workbook=load_workbook(agent.store.path(agent.run_id)/state['files'][0]['filename'])
    try:
        assert list(workbook['核对事项'].values)==[('事项','负责人'),('丁项核对','待确认')]
    finally:
        workbook.close()
    assert not any(event.type=='error' for event in events)
