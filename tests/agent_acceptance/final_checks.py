"""Independent content assertions over actual employee downloads and histories."""
from collections import Counter
from contextlib import closing
from io import BytesIO
import json
from openpyxl import load_workbook
from client import BASE,REPORT,login,save

def events(value):
    return value.get('events') or [json.loads(line[6:]) for line in value['wire'].splitlines() if line.startswith('data: ')]

def main():
    folder=REPORT/'evidence'
    states=[json.loads(p.read_text(encoding='utf-8')) for p in (BASE/'ws/data/bounded-chat-runs').glob('*/state.json')]
    states={s['correlation_id']:s for s in states}
    truth=dict(json.loads((folder/'independent-counts.json').read_text(encoding='utf-8'))['rows'])
    checked=[]
    with closing(login()) as c:
        for name,months in [
            ('ui-sales-2025',[f'2025-{m:02}' for m in range(1,13)]),
            ('ui-sales-2024',[f'2024-{m:02}' for m in range(1,13)]),
            ('candidate07-two-quarters',[f'2025-{m:02}' for m in [1,2,3,7,8,9]]),
            ('candidate07-cross-year',[f'2024-{m:02}' for m in [10,11,12]]+[f'2025-{m:02}' for m in [1,2,3]]),
            ('final-comparison',list(truth)),('final-long-7',['2024-01']),
            ('final-clarification-1',[f'2025-{m:02}' for m in [1,2,3]]),
            ('measured-sales',[f'2025-{m:02}' for m in range(1,13)]),
            ('final-integrated-sales-2024',[f'2024-{m:02}' for m in range(1,13)]),
        ]:
            value=json.loads((folder/(name+'.json')).read_text(encoding='utf-8'));es=events(value)
            state=states[value['input']['client_correlation_id']]
            tables=[e for e in es if e['type']=='table'];assert len(tables)==1,name
            rows=tables[0]['rows'];assert [r[0] for r in rows]==months,(name,rows)
            assert all(truth[r[0]]==r[1] for r in rows),name
            for artifact in state['files']:
                r=c.get(artifact['url']);r.raise_for_status()
                book=load_workbook(BytesIO(r.content),read_only=True)
                assert list(book.worksheets[0].values)[1:]==[tuple(row) for row in artifact['rows']],name
                book.close()
            history=c.get('/api/sessions/'+state['session_id']+'/messages');history.raise_for_status()
            assert all(a['url'] in history.text for a in state['files']),name
            checked.append({'case':name,'run_id':state['run_id'],'months':months,'independent_values_match':True,
                'downloaded_files_verified':len(state['files']),'history_links':True})
        name='ui-meeting';value=json.loads((folder/(name+'.json')).read_text(encoding='utf-8'));state=states[value['input']['client_correlation_id']]
        assert [t['name'] for t in state['tool_calls']]==['read_attachment','write_extracted_excel']
        assert state['files'][0]['rows']==[['核对采购清单','张敏','2026年11月5日'],['准备培训材料','王磊','待确认'],['更新值班表','待确认','待确认']]
        book=load_workbook(BASE/'ui-meeting.xlsx',read_only=True)
        assert list(book.worksheets[0].values)[1:]==[tuple(r) for r in state['files'][0]['rows']]
        book.close()
        checked.append({'case':name,'run_id':state['run_id'],'actual_download_three_rows_match':True,'missing_values_not_invented':True})
    no_actions=['ui-chat','ui-followup','candidate04-rewrite','candidate04-discuss','final-clarification-0','final-clarification-2']+[f'final-long-{i}' for i in range(7)]
    for name in no_actions:
        value=json.loads((folder/(name+'.json')).read_text(encoding='utf-8'));state=states[value['input']['client_correlation_id']]
        assert state['tool_calls']==[] and state['files']==[],name
        checked.append({'case':name,'tool_calls':0,'files':0})
    rag=json.loads((folder/'ui-rag.json').read_text(encoding='utf-8'));es=events(rag)
    text=''.join(e['content'] for e in es if e['type']=='answer_delta')
    assert all(t in text for t in ['8:30','12:00','13:00','17:00'])
    citations=[i for e in es if e['type']=='citations' for i in e['items']]
    assert citations and all(i['page']==1 and i['file_name']=='考勤1.png' for i in citations)
    source=json.loads((folder/'ui-rag-source.json').read_text(encoding='utf-8'))
    assert source['sessionId']==rag['input']['session_id'] and '第 1 页' in source['body'] and '8:30' in source['body']
    checked.append({'case':'ui-rag','source_page':1,'original_image_manually_checked':True,'history_citation_opened':True})
    for name in ['final-counts.csv','final-missing-header.csv','candidate07-premise']:
        value=json.loads((folder/(name+'.json')).read_text(encoding='utf-8'))
        text=''.join(e['content'] for e in events(value) if e['type']=='answer_delta')
        expected={'final-counts.csv':['甲','乙','10','14','20','22'],
            'final-missing-header.csv':['表头','负责人','准备材料','张敏'],
            'candidate07-premise':['增加4','增加2','不成立','原因']}[name]
        assert all(t in text.replace(' ','') for t in expected),name
        checked.append({'case':name,'independent_fixture_fields_match':True})
    measured=[]
    transports=[json.loads(line) for line in (BASE/'transport-measurements.jsonl').read_text().splitlines()]
    for name in ['measured-chat','measured-sales','final-integrated-sales-2024','ui-meeting','ui-rag']:
        value=json.loads((folder/(name+'.json')).read_text(encoding='utf-8'));state=states[value['input']['client_correlation_id']]
        calls=[r for r in transports if r['run_id']==state['run_id']];counts=Counter(r['kind'] for r in calls)
        assert counts['tool_model']==state['model_calls'],(name,counts)
        measured.append({'case':name,'run_id':state['run_id'],'full_request_model_calls':counts['model']+counts['tool_model'],
            'candidate_model_calls':state['model_calls'],'other_model_calls':counts['model'],'embedding_calls':counts['embedding'],
            'tool_calls':len(state['tool_calls']),'seconds':value.get('seconds',state['updated_at']-state['created_at']),
            'first_result_seconds':value.get('first_result_seconds'),'provider_seconds':sum(r['seconds'] for r in calls)})
    save('final-content-checks',checked);save('whole-request-costs',measured)
    print('Content checks passed:',len(checked));print(json.dumps(measured,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
