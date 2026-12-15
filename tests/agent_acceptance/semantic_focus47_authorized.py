"""One approved 30-minute diagnostic window; normal isolated APIs and cleanup."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'tests/dsh_comparison_runtime'
WS=BASE/'ws'
E=ROOT/'docs/reports/agent-comprehensive-20261102/evidence'
OUT=E/'request-coverage-diagnostic-window.json'
RUN=BASE/'coverage47-real'
UNTIL='2026-11-04T07:13:55+00:00'
USER='04819050-e0bc-45d5-9f07-5923dfe5ae4e'
ROLE='88e6e312-b694-4ec7-a302-3874cca98176'
REASON='Owner approved two fixed original/synthetic documents, DeepSeek attachment_analysis only, eight diagnostic tasks and at most sixteen verifier calls, until 2026-11-04T07:13:55Z; no business acceptance or configuration changes.'
before_verifier = sys.argv[1:] == ['--continue-before-verification']
resume = sys.argv[1:] == ['--resume-unstarted'] or before_verifier
prior = json.loads(OUT.read_text(encoding='utf-8')) if resume else None
if resume:
    assert prior['diagnostic_exit_code']==1 and prior['temporary_capability_absent']
    assert len(prior['grants'])==len(prior['revoked'])==8
    assert RUN.resolve().is_relative_to(BASE.resolve())
    if before_verifier:
        assert json.loads((RUN/'run-summary.json').read_text())['provider_calls']==0
        expected_files={'run-summary.json','R46_actual_added_future-attempt.json','R46_actual_added_future-http.json'}
        assert {p.name for p in RUN.iterdir() if p.is_file()}==expected_files
        archives=[p for p in RUN.iterdir() if p.is_dir()]
        assert len(archives)<=1 and all(p.name.startswith('pre-verifier-host-failure') for p in archives)
        archive=RUN/('pre-verifier-host-failure-2' if archives else 'pre-verifier-host-failure');archive.mkdir()
        for item in list(RUN.iterdir()):
            if item.is_file():
                destination=(archive/item.name).resolve()
                assert destination.is_relative_to(RUN.resolve())
                item.rename(destination)
    else:
        assert not any(RUN.iterdir())
    # No HTTP attempt marker, model log or receipt exists: none of the eight tasks started.
    first=E/('request-coverage-diagnostic-source-hash-block.json' if before_verifier and len(archives) else
             'request-coverage-diagnostic-routing-block.json' if before_verifier else 'request-coverage-diagnostic-first-setup-failure.json')
    assert not first.exists()
    first.write_bytes(OUT.read_bytes())
    if not before_verifier:RUN.rmdir()
else:
    assert not OUT.exists() and not RUN.exists()
assert datetime.now(timezone.utc)<datetime.fromisoformat(UNTIL)
os.chdir(WS)
from dotenv import load_dotenv, dotenv_values
load_dotenv(WS/'.env',override=True)
os.environ.update(LANGSMITH_TRACING='false',LANGCHAIN_TRACING_V2='false')
sys.path.insert(0,str(ROOT/'tests/agent_comprehensive_runtime/python-packages'))
sys.path.insert(0,str(WS/'apps/api'))
from app.core.config import get_settings
assert get_settings().database_url=='sqlite:///'+(WS/'data/app.db').as_posix()
from fastapi.testclient import TestClient
from app.infrastructure.governed_http import GovernedHttpClient
from semantic_focus46_execute import JsonOnlyDiagnosticTransport, load_coverage
from semantic_focus46_preflight import load_inputs, FIXTURES
from app.main import app

proof={'approved_until':UNTIL,'approval':REASON,'documents':[],'grants':[],'revoked':[],'manager_active':False}
if resume:
    proof['resumed_before_first_task']=True
    proof['documents']=prior['documents']
def save(): OUT.write_text(json.dumps(proof,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def checked(response):
    response.raise_for_status()
    return response.json()
env=dotenv_values(WS/'.env')
employee_credentials=json.loads((ROOT/'tests/ca27/credentials.json').read_text(encoding='utf-8'))
admin_credentials={'username':env['SMOKE_USERNAME'],'password':env['SMOKE_PASSWORD']}
options={'base_url':'http://127.0.0.1:5128','headers':{'Origin':'http://127.0.0.1:5198'}}
def login(client,credentials): checked(client.post('/api/auth/login',json=credentials))
def manager(admin,enable):
    role=next(item for item in checked(admin.get('/api/admin/roles'))['items'] if item['id']==ROLE)
    capabilities=checked(admin.get(f'/api/admin/roles/{ROLE}/capabilities'))['capabilities']
    assert [item['key'] for item in capabilities]==['network.egress_grant.manage']
    body={'expected_role_version':role['version'],'reason':REASON}
    if enable:
        assert datetime.now(timezone.utc)<datetime.fromisoformat(UNTIL)
        checked(admin.post(f'/api/admin/users/{USER}/roles',json={**body,'role_id':ROLE,'valid_until':UNTIL}))
    else:
        checked(admin.request('DELETE',f'/api/admin/users/{USER}/roles/{ROLE}',json=body))
    proof['manager_active']=enable;save()

private=Path(tempfile.mkdtemp(prefix='coverage47-'))
headers_path=private/'headers.json'
request_path=BASE/'coverage47-requests.json'
try:
    # Setup cannot issue any supplier request, including OCR or model probes.
    with JsonOnlyDiagnosticTransport(GovernedHttpClient,limit=0), TestClient(app,**options) as employee, TestClient(app,**options) as admin:
        login(employee,employee_credentials);login(admin,admin_credentials)
        assert checked(employee.get('/api/auth/me'))['user_id']==USER
        before=checked(admin.get(f'/api/admin/users/{USER}/roles'))
        assert 'network.egress_grant.manage' not in before['capabilities']
        proof['before_capabilities']=before['capabilities'];save()
        coverage=load_coverage()
        cases=[{'case_id':case['case_id'],'kind':'entailment'} for case in load_inputs()]
        cases += [{'case_id':case['id'],'kind':'coverage'} for case in coverage['cases']]
        availability=checked(employee.get('/api/model-access/v1/availability'))
        tasks=json.loads(request_path.read_text(encoding='utf-8')) if resume else []
        if resume:
            sessions=checked(employee.get('/api/sessions'))
            for task in tasks:
                current=next(item for item in sessions if item['session_id']==task['request']['session_id'])
                if before_verifier and task['case_id']=='R46_actual_added_future':
                    assert current['message_revision'] in (2,4)
                    task['request']['expected_session_revision']=current['message_revision']
                    task['request']['client_correlation_id']=str(uuid4())
                else:
                    assert current['message_revision']==task['request']['expected_session_revision']==0
        for case in ([] if resume else cases):
            assert datetime.now(timezone.utc)<datetime.fromisoformat(UNTIL)
            session=checked(employee.post('/api/sessions',json={'session_type':'dialogue','title':'固定核验 '+case['case_id'],
                'network_preference':{'contract_version':'network-policy.v1','answer_method':'cloud',
                                     'expected_availability_revision':availability['availability_revision']}}))
            original=case['case_id']=='R46_actual_added_future'
            path=(BASE/'dsh-comparison/视频总结.docx') if original else FIXTURES/'synthetic_inspection.docx'
            expected=('c1b0fa0d50eb30675836b9af975db38a190ad032553da4a034e8f5979f3ff90b' if original else
                      '9fed9dea210a273d792e66fa0f31456fe2b35fa381422c0858f8a09dd8d74159')
            assert hashlib.sha256(path.read_bytes()).hexdigest()==expected
            with path.open('rb') as stream:
                uploaded=checked(employee.post('/api/chat/attachments',data={'session_id':session['session_id']},
                    files={'file':(path.name,stream,'application/vnd.openxmlformats-officedocument.wordprocessingml.document')}))
            ref=uploaded['attachment_ref']
            proof['documents'].append({'case_id':case['case_id'],'session_id':session['session_id'],
                'attachment_ref':ref,'sha256':expected});save()
            query=coverage['request'] if case['kind']=='coverage' else '请分析上传文件，概述登记内容。'
            tasks.append({**case,'request':{'message':query,'session_id':session['session_id'],'history':[],
                'stream':False,'client_correlation_id':str(uuid4()),'expected_session_revision':session['message_revision'],
                'workspace_mode':'auto','delivery_preference':'answer','network_contract_version':'network-policy.v1',
                'answer_method':'cloud','expected_network_binding_revision':session['network_binding']['revision'],
                'attachment_refs':[ref],'attachment_analysis_refresh':True}})
        manager(admin,True)
        try:
            grants='/api/admin/network-policy/egress-grants'
            recipient=next(item for item in checked(employee.get(grants+'/recipients'))['items']
                           if item['destination_id']=='deepseek-official')
            for doc in proof['documents']:
                source=checked(employee.get(grants+'/source',params={'source_kind':'attachment','source_id':'original:'+doc['attachment_ref']}))['source']
                assert source['content_hash']==doc['sha256']
                granted=checked(employee.post(grants,json={'source_kind':'attachment','source_id':source['source_id'],
                    'source_version':source['version'],'content_hash':source['content_hash'],
                    'destination_id':recipient['destination_id'],'destination_revision':recipient['destination_revision'],
                    'purpose':'attachment_analysis','reason':REASON,'expires_at':UNTIL}))
                proof['grants'].append(granted);save()
        finally: manager(admin,False)
        headers={'Origin':'http://127.0.0.1:5198','Cookie':'; '.join(f'{key}={value}' for key,value in employee.cookies.items())}
        headers_path.write_text(json.dumps(headers),encoding='utf-8')
        request_path.write_text(json.dumps(tasks,ensure_ascii=False,indent=2),encoding='utf-8')
    remaining=max(1,int((datetime.fromisoformat(UNTIL)-datetime.now(timezone.utc)).total_seconds())-20)
    child=subprocess.run([str(ROOT/'apps/api/.venv/Scripts/python.exe'),str(ROOT/'tests/agent_acceptance/semantic_focus46_execute.py'),
        '--execute','--headers',str(headers_path),'--requests',str(request_path),'--output',str(RUN)],
        cwd=ROOT,timeout=remaining)
    proof['diagnostic_exit_code']=child.returncode;save()
finally:
    # Cleanup uses the same scoped management capability; never changes publication.
    with JsonOnlyDiagnosticTransport(GovernedHttpClient,limit=0), TestClient(app,**options) as employee, TestClient(app,**options) as admin:
        login(employee,employee_credentials);login(admin,admin_credentials)
        if proof['grants']:
            manager(admin,True)
            try:
                for grant in proof['grants']:
                    result=checked(employee.patch('/api/admin/network-policy/egress-grants/'+grant['grant_id'],
                        json={'expected_revision':grant['revision'],'status':'REVOKED'}))
                    proof['revoked'].append({'grant_id':result['grant_id'],'status':result['status']});save()
            finally: manager(admin,False)
        proof['after_capabilities']=checked(admin.get(f'/api/admin/users/{USER}/roles'))['capabilities']
        proof['temporary_capability_absent']='network.egress_grant.manage' not in proof['after_capabilities']
        proof['ended_at']=datetime.now(timezone.utc).isoformat();save()
    if headers_path.exists():headers_path.unlink()
    private.rmdir()
print(json.dumps({'grants':len(proof['grants']),'revoked':len(proof['revoked']),
    'temporary_capability_absent':proof.get('temporary_capability_absent'),'exit_code':proof.get('diagnostic_exit_code')}))
