"""Owner-authorized configuration-only reload; reuse the normal-stop procedure."""
from pathlib import Path
import importlib.util
import json
import hashlib
import subprocess
import sqlite3
import sys
import time
from datetime import datetime, UTC
import psutil
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / 'artifacts/r2-release/attachment-preauth-20261025'
BASE = ROOT / 'artifacts/r2-release/cross-provider-20261025'
spec = importlib.util.spec_from_file_location('maintenance', ROOT / 'artifacts/r2-release/attachment-reload-20261025-01/reload.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
m.OUT = OUT
m.TARGET = BASE / 'target'
prior = json.loads((BASE / 'launch.json').read_text())
m.OLD_STUB = prior['launcher_pid']
m.OLD_STUB_CREATED = prior['launcher_created']
m.OLD_PID = 53272
m.OLD_CREATED = 1792937411.465
m.OLD_LOG = BASE / 'api.stderr.log'

def prepare():
    manifest = json.loads((m.TARGET / 'manifest.json').read_text())
    assert not m.check_source(manifest), 'source drift; configuration-only maintenance'
    old = psutil.Process(m.OLD_PID)
    stub = psutil.Process(m.OLD_STUB)
    assert abs(old.create_time() - m.OLD_CREATED) < .002
    m.OLD_CREATED = old.create_time()
    assert stub.create_time() == m.OLD_STUB_CREATED and old.ppid() == stub.pid
    runtime = Path(manifest['runtime_directory'])
    assert Path(old.exe()) == runtime / 'python/python.exe'
    assert Path(stub.exe()) == runtime / 'venv/Scripts/python.exe'
    assert old.cwd() == str(ROOT / 'apps/api')
    assert old.cmdline()[-3:] == ['-m','app.main','--no-reload']
    assert {c.pid for c in m.listeners(5100)} == {old.pid}
    env = old.environ()  # Preserve credentials only in memory.
    disk = dotenv_values(ROOT / '.env')
    changes = json.loads((OUT / 'configuration-change.json').read_text())
    for key in ('FF_V2_ATTACHMENT_MODEL_PREAUTH_V1', 'ATTACHMENT_MODEL_PREAUTH_RULES'):
        assert disk[key] == changes['after'][key]
        assert env.get(key, changes['before'][key]) == changes['before'][key]
        env[key] = disk[key]
    assert env['FF_V2_MANAGED_INSTRUCTION_SKILLS_V1'] == 'false'
    with sqlite3.connect((ROOT / 'data/app.db').as_uri() + '?mode=ro', uri=True) as db:
        revision = db.execute('select version_num from alembic_version').fetchone()[0]
        assert revision == '20261022_0059'
        assert db.execute("select count(*) from chat_sessions where active_correlation_id is not null and active_correlation_id<>''").fetchone()[0] == 0, 'active chat'
        assert {r[0] for r in db.execute("select distinct json_extract(payload,'$.status') from managed_skill_runs")} <= {'succeeded','failed','cancelled','timed_out'}
        for table, terminal in {
            'report_runs': {'succeeded','failed','cancelled'},
            'ingestion_jobs': {'ready','failed','pending_activation','needs_ocr'},
            'knowledge_base_change_jobs': {'succeeded','failed','cancelled'},
            'chat_attachment_jobs': {'ready','failed','cancelled','expired'},
            'report_jobs': {'ready','failed','cancelled'},
        }.items():
            assert {r[0] for r in db.execute(f'select distinct status from {table}')} <= terminal, table
        assert db.execute('select count(*) from report_schedule_revisions where is_current=1').fetchone()[0] == 0
        publication = db.execute("select activation_revision,json_extract(state_payload,'$.active_release_id') from model_access_workspaces").fetchall()
        assert publication == [(7,'888decec367c46ef820a71912c8ce94d')]
    assert not subprocess.check_output(['docker','ps','-q','--filter','label=enterprise-rag.office.run'],text=True).strip()
    deadline = time.monotonic() + 20
    while any(c.laddr.port == 5100 and c.status == psutil.CONN_ESTABLISHED for c in old.net_connections('tcp')):
        assert time.monotonic() < deadline, 'active API connection'
        time.sleep(.5)
    web = [{'pid':c.pid,'created':psutil.Process(c.pid).create_time()} for c in m.listeners(5173)]
    assert web and not (OUT / 'empty-pycache').exists()
    for key in ('PYTHONPATH','PYTHONHOME','PYTHONPYCACHEPREFIX'):
        env.pop(key,None)
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    command = [str(runtime / 'venv/Scripts/python.exe'),'-B','-X','pycache_prefix='+str(OUT / 'empty-pycache'),'-m','app.main','--no-reload']
    probe = "import json;from app.core.config import get_settings;s=get_settings();print(json.dumps({'preauth':s.flags.attachment_model_preauth_v1,'rules':[r.model_dump(mode='json') for r in s.attachment_model_preauth_rules],'port':s.api_port,'database':s.database_url}))"
    result = subprocess.run([command[0],'-B','-X','pycache_prefix='+str(OUT / 'probe-pycache'),'-c',probe],cwd=ROOT / 'apps/api',env=env,capture_output=True,text=True)
    assert result.returncode == 0, 'Settings validation failed'
    checked = json.loads(result.stdout)
    assert checked['preauth'] is True and checked['port'] == 5100
    assert checked['rules'] == json.loads(changes['after']['ATTACHMENT_MODEL_PREAUTH_RULES'])
    record = {'at':datetime.now(UTC).isoformat(),'gate':'prepared','old_pid':old.pid,'old_created':old.create_time(),
        'source_sha256':manifest['source_sha256'],'runtime_sha256':manifest['runtime_sha256'],
        'command':command,'web':web,'active_tasks':0,'active_api_connections':0,'office_containers':0,
        'database_revision':revision,'model_publication':publication,'settings_check':checked,
        'environment_values_serialized':False,'source_files_overwritten':0,'shared_restart_performed':False}
    m.write('prepared.json',record)
    return command, env, record

m.prepare = prepare
if __name__ == '__main__':
    if sys.argv[1:] == ['prepare']:
        print(json.dumps(prepare()[2]))
    elif sys.argv[1:] == ['cutover']:
        m.cutover()
    else:
        raise SystemExit('prepare | cutover')
