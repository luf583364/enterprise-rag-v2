"""Reopen actual downloads and compare to independent expectations."""
from contextlib import closing
from io import BytesIO
import json
from openpyxl import load_workbook
from client import BASE, REPORT, login, query, save


def verify_sales(name):
    wire=json.loads((REPORT/'evidence'/(name+'.json')).read_text(encoding='utf-8'))
    table=next(e for e in wire['events'] if e['type']=='table')
    truth=dict(json.loads((REPORT/'evidence/independent-counts.json').read_text(encoding='utf-8'))['rows'])
    assert len(table['rows'])==12 and all(truth[row[0]]==row[1] for row in table['rows'])
    with closing(login()) as c:
        response=c.get('/api/chat/agent-runs',params={'session_id':wire['input']['session_id']});response.raise_for_status()
        run=next(r for r in response.json() if r['status']=='completed' and
                 json.loads((BASE/'ws/data/bounded-chat-runs'/r['run_id']/'state.json').read_text(encoding='utf-8'))['correlation_id']==wire['input']['client_correlation_id'])
        state=json.loads((BASE/'ws/data/bounded-chat-runs'/run['run_id']/'state.json').read_text(encoding='utf-8'))
        assert len(state['files'])==1
        data=c.get(state['files'][0]['url']);data.raise_for_status()
        book=load_workbook(BytesIO(data.content),read_only=True)
        assert list(book.worksheets[0].values)[1:]==[tuple(row) for row in table['rows']]
        assert book.worksheets[1].max_row==13
        book.close()
        save(name+'-verified',{'independent_month_values':12,'download_cells_match':True,
            'run_id':run['run_id'],'bytes':len(data.content),'candidate_model_calls':state['model_calls'],
            'tool_calls':state['tool_calls'],'wire_seconds':wire['seconds']})
        print(name,'all 12 independent counts and downloaded cells match')


def followup():
    previous=json.loads((REPORT/'evidence/candidate03-sales.json').read_text(encoding='utf-8'))
    with closing(login()) as c:
        response=c.get('/api/sessions');response.raise_for_status()
        current=next(s for s in response.json() if s['session_id']==previous['input']['session_id'])
        query(c,'candidate04-sales-2024','改成2024年，其余不变。',current)


def verify_extraction(name):
    wire=json.loads((REPORT/'evidence'/(name+'.json')).read_text(encoding='utf-8'))
    states=[json.loads(p.read_text(encoding='utf-8')) for p in (BASE/'ws/data/bounded-chat-runs').glob('*/state.json')]
    state=next(s for s in states if s['correlation_id']==wire['input']['client_correlation_id'])
    assert state['status']=='completed' and len(state['files'])==1
    expected=([['核对采购清单','张敏','2026年11月5日'],['准备培训材料','王磊','待确认'],['更新值班表','待确认','待确认']]
              if name.endswith('meeting') else [['核对采购清单','张敏']])
    with closing(login()) as c:
        r=c.get(state['files'][0]['url']);r.raise_for_status()
        book=load_workbook(BytesIO(r.content),read_only=True)
        assert list(book.worksheets[0].values)[1:]==[tuple(r) for r in expected]
        assert book.worksheets[1].max_row==len(expected)+1
        book.close()
        messages=c.get('/api/sessions/'+state['session_id']+'/messages');messages.raise_for_status()
        assert state['files'][0]['url'] in messages.text
    transcript=state['transcript']
    if name.endswith('meeting'):
        assert [t['name'] for t in state['tool_calls']]==['read_attachment','write_extracted_excel']
        assert any(m['type']=='tool' and '张敏负责核对采购清单' in m['content'] for m in transcript)
    else:
        a,b=state['tool_calls']
        assert a['arguments']['sheet_name']=='待办/清单' and b['arguments']['sheet_name']!='待办/清单'
        assert b['outcome']=='completed'
        assert any(m['type']=='tool' and 'side_effects' in m['content'] and 'invalid_parameters' in m['content'] for m in transcript)
    save(name+'-verified',{'download_rows_match':True,'history_link_present':True,'real_model_calls':state['model_calls'],
                          'run_id':state['run_id'],'tool_calls':state['tool_calls'],'injected_failure':False})
    print(name,'actual downloaded rows, tool context and history match')


if __name__=='__main__':
    import sys
    name=sys.argv[1]
    if name=='followup':followup()
    elif name.endswith(('meeting','correction')):verify_extraction(name)
    else:verify_sales(name)
