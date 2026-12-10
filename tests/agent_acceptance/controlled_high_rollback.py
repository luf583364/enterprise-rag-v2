"""Approved isolated rollback through the existing API; no probe retries."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'tests/dsh_comparison_runtime'; WS=BASE/'ws'
E=ROOT/'docs/reports/agent-comprehensive-20261102/evidence'
def read(path): return json.loads(path.read_text(encoding='utf-8-sig'))
def write(path,value): path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
window_path=E/'controlled-high-authorized-window.json'
publication=read(E/'controlled-high-publication.json')
assert publication['published'] is True
out=E/'controlled-high-rollback.json';assert not out.exists()
proof={'status':'started','probes':[],'rolled_back':False,'draft_restored':False};write(out,proof)
os.chdir(WS)
from dotenv import load_dotenv,dotenv_values
load_dotenv(WS/'.env',override=True)
os.environ.update(LANGSMITH_TRACING='false',LANGCHAIN_TRACING_V2='false')
sys.path.insert(0,str(ROOT/'tests/agent_comprehensive_runtime/python-packages'))
sys.path.insert(0,str(WS/'apps/api'))
from app.core.config import get_settings
assert get_settings().database_url=='sqlite:///'+(WS/'data/app.db').as_posix()
from app.application.model_access.model_access_service import ModelAccessService,_probe_purpose
from dsh_comparison_verifier_binding34aux import draft_write
from dsh_comparison_transport import install
wire=BASE/'controlled-high-rollback-probes';wire.mkdir(exist_ok=False);install(wire)
original_test=ModelAccessService._test_connection
attempted=set()
def counted(self,connection,secret,model_id,purpose,*args,**kwargs):
    window=read(window_path)
    assert datetime.now(timezone.utc)<datetime.fromisoformat(window['expires_at'])
    key=(connection['connection_id'],model_id,_probe_purpose(purpose))
    assert key not in attempted and len(attempted)<6 and window['probe_operations']<12
    attempted.add(key);window['probe_operations']+=1;write(window_path,window)
    entry={'model':model_id,'purpose':purpose,'status':'started'};proof['probes'].append(entry);write(out,proof)
    result=original_test(self,connection,secret,model_id,purpose,*args,**kwargs)
    entry.update(status=result['status'],error_code=result.get('error_code'));write(out,proof)
    return result
ModelAccessService._test_connection=counted
from fastapi.testclient import TestClient
from app.main import app
env=dotenv_values(WS/'.env');api='/api/model-access/v1'
with TestClient(app,base_url='http://127.0.0.1:5128',headers={'Origin':'http://127.0.0.1:5198'}) as client:
    client.post('/api/auth/login',json={'username':env['SMOKE_USERNAME'],'password':env['SMOKE_PASSWORD']}).raise_for_status()
    def call(method,path,body=None):
        response=client.request(method,api+path,json=body);response.raise_for_status();return response.json()
    state=call('GET','/state');assert state==publication['state']
    draft=call('GET','/draft');assert draft['revision']==publication['saved_draft_revision']
    before=draft_write(draft,draft['revision'])
    target=call('GET','/releases/'+publication['before_state']['active_release_id'])
    try:
        response=client.post(api+'/rollback',json={'schema_version':'model-access.v1',
            'target_release_id':publication['before_state']['active_release_id'],
            'expected_activation_revision':state['activation_revision'],
            'change_reason':read(window_path)['approval_reference']})
        proof['http_status']=response.status_code
        if response.is_success:
            result=response.json()
            assert draft_write(result['release'],0)==draft_write(target,0)
            proof.update(rolled_back=True,status='rolled_back',state=result['state'])
        else:
            proof['status']='rollback_gate_failed_pending'
            detail=response.json().get('detail',{})
            proof['error_code']=detail.get('code') if isinstance(detail,dict) else None
    finally:
        current=call('GET','/draft')
        assert draft_write(current,current['revision'])=={**before,'expected_revision':current['revision']}
        saved=read(BASE/'controlled-high-draft-backup.json')
        restored=call('PUT','/draft',{**saved,'expected_revision':current['revision']})
        assert draft_write(restored,restored['revision'])=={**saved,'expected_revision':restored['revision']}
        proof.update(draft_restored=True,draft_revision=restored['revision'],ended_at=datetime.now(timezone.utc).isoformat())
        write(out,proof)
print(json.dumps({key:proof[key] for key in ('status','rolled_back','draft_restored')}))
