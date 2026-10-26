"""Approved shared-load verification; read-only model metadata, no inference or publication."""
from datetime import UTC, datetime
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys

import httpx
import psutil
from dotenv import dotenv_values

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
REPORT = Path(__file__).resolve().parent
OUT = ROOT / 'artifacts/r2-release/cross-provider-20261025'
spec = importlib.util.spec_from_file_location('prepared', REPORT / 'prepare_cross_provider_load.py')
prepared = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepared)
workflow = prepared.previous
record = {'at':datetime.now(UTC).isoformat(),'requests':[], 'model_calls':0, 'model_config_writes':0}
try:
    package = workflow.package
    launch = json.loads((OUT / 'launch.json').read_text())
    manifest = json.loads((Path(package['target_directory']) / 'manifest.json').read_text())
    workflow.check_source(manifest)
    assert launch['source_sha256'] == package['target_source_sha256']
    listeners = workflow.maintenance.listeners(5100)
    assert len({c.pid for c in listeners}) == 1
    process = psutil.Process(listeners[0].pid)
    assert process.ppid() == launch['launcher_pid']
    assert process.cmdline() == [process.exe(), *launch['command'][1:]]
    assert process.cwd() == launch['cwd']
    assert psutil.Process(process.ppid()).create_time() == launch['launcher_created']
    assert not psutil.pid_exists(launch['old_pid'])
    environment = process.environ()  # Credentials remain in memory only.
    assert all(environment.get(k) == v for k,v in package['held_disabled_flags'].items())
    assert environment['OFFICE_AGENT_IMAGE'] == manifest['profiles']['target']['office_agent_image']
    assert {c.pid for c in workflow.maintenance.listeners(5173)} == {p['pid'] for p in launch['web']}
    assert all(psutil.Process(p['pid']).create_time() == p['created'] for p in launch['web'])
    record.update(api_pid=process.pid,api_created=process.create_time(),command=process.cmdline(),
        source_sha256=launch['source_sha256'],runtime_sha256=manifest['runtime_sha256'],
        frontend_unchanged=True,held_disabled_flags=package['held_disabled_flags'])
    values = dotenv_values(ROOT / '.env')
    with httpx.Client(base_url='http://127.0.0.1:5100',timeout=30,trust_env=False,
        headers={'Origin':'http://127.0.0.1:5173'}) as client:
        def request(method,path,**kwargs):
            response=client.request(method,path,**kwargs)
            record['requests'].append({'method':method,'path':path,'status':response.status_code})
            assert response.status_code == 200, 'unexpected status at ' + path
            return response
        request('GET','/health')
        request('GET','/readyz')
        logged_in=False
        try:
            request('POST','/api/auth/login',json={'username':values['SMOKE_USERNAME'],'password':values['SMOKE_PASSWORD']})
            logged_in=True
            available=request('GET','/api/model-access/v1/availability').json()
            record['methods']=[{'answer_method':m['answer_method'],'available':m['available'],
                'reason_code':m['reason_code'],'models':[{k:option[k] for k in
                ('model_id','provider_key','is_default','display_name')} for option in m['answer_model_options']]}
                for m in available['methods']]
            for method in ('cloud','web_search'):
                entry=next(m for m in record['methods'] if m['answer_method']==method)
                assert entry['available']
                assert {m['model_id'] for m in entry['models']} == {'glm-5.1','deepseek-flash','deepseek-v4-pro'}
                assert [m['model_id'] for m in entry['models'] if m['is_default']] == ['glm-5.1']
                assert {m['provider_key'] for m in entry['models']} == {'glm','deepseek'}
        finally:
            if logged_in:
                request('POST','/api/auth/logout',json={})
    with sqlite3.connect((ROOT/'data/app.db').as_uri()+'?mode=ro',uri=True) as db:
        revision=db.execute('select version_num from alembic_version').fetchone()[0]
        publication=db.execute("select activation_revision,json_extract(state_payload,'$.active_release_id') from model_access_workspaces").fetchall()
    assert revision == launch['database_revision']
    assert publication == [(launch['activation_revision'],launch['active_release_id'])]
    record.update(database_revision=revision,activation_revision=publication[0][0],active_release_id=publication[0][1],
        publication_unchanged=True,gate='passed')
except Exception as error:
    record.update(gate='failed',failure_type=type(error).__name__,failure=str(error))
    raise
finally:
    record['http_requests']=len(record['requests'])
    (REPORT/'cross-provider-shared-loaded.json').write_text(json.dumps(record,indent=2),encoding='utf-8')
    print(json.dumps({k:record.get(k) for k in ('gate','api_pid','publication_unchanged','http_requests','methods')}))
