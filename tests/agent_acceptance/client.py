"""Bounded real-entry acceptance; persist evidence without login secrets."""
import json
from contextlib import closing
from pathlib import Path
import time
from uuid import uuid4
import httpx
from dotenv import dotenv_values

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'tests/agent_comprehensive_runtime'
REPORT=ROOT/'docs/reports/agent-comprehensive-20261102'
URL='http://127.0.0.1:5118'

def save(name,value):
    folder=REPORT/'evidence';folder.mkdir(exist_ok=True)
    (folder/(name+'.json')).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')

def login(admin=False):
    c=httpx.Client(base_url=URL,timeout=300,trust_env=False,headers={'Origin':'http://127.0.0.1:5188'})
    if admin:
        env=dotenv_values(BASE/'ws/.env');credentials={'username':env['SMOKE_USERNAME'],'password':env['SMOKE_PASSWORD']}
    else:credentials=json.loads((ROOT/'tests/ca27/credentials.json').read_text())
    c.post('/api/auth/login',json=credentials).raise_for_status()
    return c

def session(c,title):
    a=c.get('/api/model-access/v1/availability');a.raise_for_status();a=a.json()
    s=c.post('/api/sessions',json={'session_type':'dialogue','title':title,'network_preference':{'contract_version':'network-policy.v1','answer_method':'cloud','expected_availability_revision':a['availability_revision']}})
    s.raise_for_status();return s.json()

def query(c,name,message,s=None,attachment_refs=None):
    s=s or session(c,name)
    payload={'message':message,'session_id':s['session_id'],'history':[],'stream':True,'client_correlation_id':str(uuid4()),'expected_session_revision':s['message_revision'],'workspace_mode':'auto','delivery_preference':'answer','network_contract_version':'network-policy.v1','answer_method':'cloud','expected_network_binding_revision':s['network_binding']['revision'],'attachment_refs':attachment_refs or [],'execution_progress_version':'execution-task-progress.v2','delivery_stream_version':'delivery-stream.v1'}
    started=time.perf_counter();first=None;events=[];status=None
    with c.stream('POST','/api/chat',json=payload) as r:
        status=r.status_code
        if status!=200:r.read();events=[{'type':'http_error','status':status,'detail':r.text}]
        else:
            for line in r.iter_lines():
                if not line.startswith('data: '):continue
                event=json.loads(line[6:]);events.append(event)
                if first is None and event['type'] in ('answer_delta','answer_view','table'):first=time.perf_counter()-started
    result={'entry':'POST /api/chat','type':'real model/real API','input':payload,'seconds':time.perf_counter()-started,'first_result_seconds':first,'status':status,'events':events}
    save(name,result)
    print(json.dumps({'case':name,'status':status,'seconds':result['seconds'],'event_types':list(dict.fromkeys(e['type'] for e in events)),'errors':[e.get('code') for e in events if e['type']=='error']},ensure_ascii=False))
    return result

def upload(c,name,path,s):
    import mimetypes
    with path.open('rb') as source:
        r=c.post('/api/chat/attachments',data={'session_id':s['session_id']},files={'file':(path.name,source,mimetypes.guess_type(path.name)[0] or 'application/octet-stream')})
    save(name+'-upload',{'status':r.status_code,'body':r.json()})
    r.raise_for_status()
    return r.json()['attachment_ref']

def renew_approved_grants():
    actor='04819050-e0bc-45d5-9f07-5923dfe5ae4e'
    paths=['/api/admin/database-sources/'+s+'/grants' for s in ('sales_lf_2024_2025','logistics_lf_2024_2025')]
    paths += ['/api/admin/data-query-rules/'+s+'/grants' for s in ('sales_order_count','sales_amount_total','sales_actual_payable_total','shipment_count','delivery_quantity_total')]
    results=[]
    with closing(login(True)) as c:
        for path in paths:
            current=c.get(path);current.raise_for_status()
            grant=next(g for g in current.json() if g['subject_type']=='USER' and g['subject_id']==actor)
            if grant['valid_until'].startswith('2026-11-02T15:59:00') or grant['valid_until'].startswith('2026-11-02T23:59:00'):
                results.append({'endpoint':path,'grant':grant});continue
            body={'subject_type':'USER','subject_id':actor,'valid_until':'2026-11-02T23:59:00+08:00','grant_reason':'负责人明确批准本轮隔离综合验收原范围临时续期'}
            if '/data-query-rules/' in path:body['expected_revision']=grant['revision']
            r=c.post(path,json=body)
            r.raise_for_status();results.append({'endpoint':path,'grant':r.json()})
            save('approved-isolated-renewal',results)
    save('approved-isolated-renewal',results)
    print('Only the approved seven existing resource grants renewed in isolated API')

if __name__=='__main__':
    import sys
    if sys.argv[1]=='renew':renew_approved_grants()
    elif sys.argv[1]=='baseline':
        with closing(login()) as c:
            for name,message in [('baseline-chat','你好，请用一句话介绍自己。'),('baseline-no-query','只解释销售订单数按月统计是什么意思，先不要查询，也不要生成文件。'),('baseline-sales','查询2025年每个月的销售订单数，完整展示并生成Excel。')]:query(c,name,message)
