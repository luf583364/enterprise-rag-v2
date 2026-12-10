"""One explicitly approved isolated publication; normal APIs, no source material."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'tests/dsh_comparison_runtime'; WS=BASE/'ws'
E=ROOT/'docs/reports/agent-comprehensive-20261102/evidence'
WINDOW=E/'coverage48-authorized-window.json'
OUT=E/'coverage48-publication.json'
BACKUP=BASE/'coverage48-draft-backup.json'
API='/api/model-access/v1'

def read(path): return json.loads(path.read_text(encoding='utf-8'))
def write(path,value): path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def live():
    window=read(WINDOW)
    assert window['approval_reference'].startswith('call_881609ee26c340cb854a53720af622a8')
    assert datetime.now(timezone.utc)<datetime.fromisoformat(window['last_new_task_at'].replace('Z','+00:00'))
    return window

assert not OUT.exists() and not BACKUP.exists()
live()
for item in read(E/'coverage48-source-manifest.json')['frozen_model_integration']:
    assert hashlib.sha256((WS/item['path']).read_bytes()).hexdigest()==item['frozen_snapshot_sha256']
os.chdir(WS)
from dotenv import load_dotenv, dotenv_values
load_dotenv(WS/'.env',override=True)
os.environ.update(LANGSMITH_TRACING='false',LANGCHAIN_TRACING_V2='false')
sys.path.insert(0,str(ROOT/'tests/agent_comprehensive_runtime/python-packages'))
sys.path.insert(0,str(WS/'apps/api'))
from app.core.config import get_settings
assert get_settings().database_url=='sqlite:///'+(WS/'data/app.db').as_posix()
from fastapi.testclient import TestClient
from app.main import app
from app.application.model_access.model_access_service import _probe_purpose
from dsh_comparison_verifier_binding34aux import draft_write
from dsh_comparison_transport import install
wire=BASE/'coverage48-probes';wire.mkdir(exist_ok=False);install(wire)
env=dotenv_values(WS/'.env')
proposal=read(E/'coverage48-flash-binding-proposal.json')
proof={'status':'started','probes':[],'published':False,'draft_restored':False}
write(OUT,proof)

with TestClient(app,base_url='http://127.0.0.1:5128',headers={'Origin':'http://127.0.0.1:5198'}) as client:
    response=client.post('/api/auth/login',json={'username':env['SMOKE_USERNAME'],'password':env['SMOKE_PASSWORD']})
    response.raise_for_status()
    def call(method,path,body=None):
        response=client.request(method,API+path,json=body)
        if not response.is_success:
            raise RuntimeError(f'{method} {path}: HTTP {response.status_code}')
        return response.json()
    state=call('GET','/state');draft=call('GET','/draft')
    assert state['active_release_id']==proposal['observed_cas']['active_release_id']
    assert state['activation_revision']==proposal['observed_cas']['activation_revision']
    assert draft['revision']==proposal['observed_cas']['draft_revision']
    original=draft_write(draft,draft['revision']);write(BACKUP,original)
    published=call('GET','/releases/'+state['active_release_id'])
    desired=draft_write(published,draft['revision'])
    desired['purpose_bindings']=proposal['proposed_purpose_bindings_write']
    proof['before_state']=state;proof['before_draft_revision']=draft['revision'];write(OUT,proof)
    updated=None
    try:
        live();updated=call('PUT','/draft',desired)
        expected={**desired,'expected_revision':updated['revision']}
        assert draft_write(updated,updated['revision'])==expected
        proof['saved_draft_revision']=updated['revision'];write(OUT,proof)
        validation=call('POST','/draft/validate',{'schema_version':'model-access.v1','expected_revision':updated['revision']})
        attempted=set()
        while validation['issues']:
            assert all(issue['code']=='MODEL_TEST_REQUIRED' for issue in validation['issues']), 'Non-probe gate failed'
            issue=validation['issues'][0];field=issue['field_path']
            if field=='search_service':
                connection=next(c for c in updated['connections'] if c['connection_id']==updated['search_service']['connection_id'])
                body={'schema_version':'model-access.v1','connection_id':connection['connection_id'],'connection_revision':connection['revision']}
            else:
                parts=field.split('.');assert len(parts)==2 and parts[0]=='purpose_bindings'
                binding=updated['purpose_bindings'][int(parts[1])]
                model=next(m for m in updated['models'] if m['model_entry_id']==binding['model_entry_id'])
                connection=next(c for c in updated['connections'] if c['connection_id']==model['connection_id'])
                body={'schema_version':'model-access.v1','connection_id':connection['connection_id'],'connection_revision':connection['revision'],'model_id':model['model_id'],'purpose_id':binding['purpose_id']}
            key=(body['connection_id'],body.get('model_id'),_probe_purpose(body.get('purpose_id')))
            assert key not in attempted and len(attempted)<6
            attempted.add(key);window=live();assert window['probe_operations']<window['probe_limit']
            window['probe_operations']+=1;write(WINDOW,window)
            entry={'request':body,'status':'attempt_started'};proof['probes'].append(entry);write(OUT,proof)
            result=call('POST','/connection-tests',body)
            entry.update(status=result['status'],result=result);write(OUT,proof)
            print(json.dumps({'model':body.get('model_id'),'purpose':body.get('purpose_id'),'probe_status':result['status']}),flush=True)
            assert result['status']=='passed','Probe failed; no retry or publication'
            previous=len(validation['issues'])
            validation=call('POST','/draft/validate',{'schema_version':'model-access.v1','expected_revision':updated['revision']})
            assert len(validation['issues'])<previous,'No gate progress'
        proof['validation']=validation;write(OUT,proof)
        assert validation['status']=='ready' and call('GET','/state')==state
        assert draft_write(call('GET','/draft'),updated['revision'])==expected
        live()
        result=call('POST','/releases',{'schema_version':'model-access.v1','expected_draft_revision':updated['revision'],'expected_activation_revision':state['activation_revision'],'change_reason':live()['approval_reference']})
        proof.update(published=True,status='published_single_attachment_binding',state=result['state'])
        write(OUT,proof)
        print(json.dumps({'published':True,'release_id':result['state']['active_release_id']}),flush=True)
    except BaseException as exc:
        proof['status']='publication_gate_failed';proof['error_class']=type(exc).__name__;write(OUT,proof)
        raise
    finally:
        if not proof['published'] and updated is not None:
            current=call('GET','/draft')
            assert draft_write(current,current['revision'])=={**desired,'expected_revision':current['revision']},'Draft drift: do not overwrite'
            restored=call('PUT','/draft',{**original,'expected_revision':current['revision']})
            assert draft_write(restored,restored['revision'])=={**original,'expected_revision':restored['revision']}
            proof['draft_restored']=True;proof['restored_draft_revision']=restored['revision']
        proof['ended_at']=datetime.now(timezone.utc).isoformat();write(OUT,proof)
