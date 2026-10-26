"""Authorized attachment repair reload, reusing the proven normal-stop procedure."""
from pathlib import Path
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, UTC
import psutil
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[3]
label, prior_label, action = sys.argv[1:]
assert label.startswith('attachment-workflow-') and all(c.isalnum() or c == '-' for c in label)
OUT = ROOT / 'artifacts/r2-release' / label
PRIOR = ROOT / 'artifacts/r2-release' / prior_label
spec = importlib.util.spec_from_file_location('maintenance', ROOT / 'artifacts/r2-release/attachment-reload-20261025-01/reload.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
m.OUT, m.TARGET = OUT, OUT / 'target'
old = json.loads((PRIOR / 'loaded.json').read_text())
launch = json.loads((PRIOR / 'launch.json').read_text())
m.OLD_PID, m.OLD_CREATED = old['api_pid'], old['api_created']
m.OLD_STUB, m.OLD_STUB_CREATED = old['parent_pid'], launch['launcher_created']
m.OLD_LOG = PRIOR / 'api.stderr.log'
PENDING_FLAGS = (
    'FF_V2_MANAGED_INSTRUCTION_SKILLS_V1',
    'FF_V2_OFFICE_TRIAL_ACCEPTANCE_V1',
    'FF_V2_OFFICE_NATURAL_LANGUAGE_PLAN_V1',
)

def check_runtime_source(manifest):
    actual = {p: m.bundle.digest(ROOT / p) for p in m.bundle.source_paths(ROOT)}
    changed = sorted(p for p in set(actual) | set(manifest['files'])
        if actual.get(p) != manifest['files'].get(p))
    # Tests and these CLI probes are not imported or executed by the API.
    assert all(p.startswith(('apps/web/', 'docs/', 'apps/api/app/tests/', 'tests/'))
        or p in {'scripts/skills_v1_real_agent_probe.py', 'scripts/verify_trial_table_upload.mjs'}
        for p in changed), 'runtime source drift; API remains running'
    return changed

m.check_source = check_runtime_source

def prepare():
    manifest = json.loads((m.TARGET / 'manifest.json').read_text())
    non_api_drift = m.check_source(manifest)  # The shared helper still rejects every API/source drift.
    api, stub = psutil.Process(m.OLD_PID), psutil.Process(m.OLD_STUB)
    assert api.create_time() == m.OLD_CREATED and stub.create_time() == m.OLD_STUB_CREATED
    runtime = Path(manifest['runtime_directory'])
    assert api.ppid() == stub.pid and Path(api.exe()) == runtime / 'python/python.exe'
    assert Path(stub.exe()) == runtime / 'venv/Scripts/python.exe'
    assert api.cwd() == str(ROOT / 'apps/api') and api.cmdline()[-3:] == ['-m','app.main','--no-reload']
    assert {c.pid for c in m.listeners(5100)} == {api.pid}
    assert not [c for c in api.net_connections('tcp') if c.laddr.port == 5100 and c.status == psutil.CONN_ESTABLISHED], 'active HTTP'
    env = api.environ()  # Secrets remain in memory; no configuration change.
    disk = dotenv_values(ROOT / '.env')
    for key, value in manifest['configuration_whitelist'].items():
        assert disk[key] == value, f'disk flag drift: {key}'
        expected = 'false' if key in PENDING_FLAGS else value
        # Newly introduced flags were absent from the old binary and remain off.
        assert env.get(key, 'false' if key in PENDING_FLAGS else None) == expected, f'process flag drift: {key}'
    added_false_keys = [key for key in PENDING_FLAGS if key not in env]
    env.update({key: 'false' for key in PENDING_FLAGS})
    assert env['ATTACHMENT_MODEL_PREAUTH_RULES'] == disk['ATTACHMENT_MODEL_PREAUTH_RULES']
    with sqlite3.connect((ROOT / 'data/app.db').as_uri() + '?mode=ro', uri=True) as db:
        assert db.execute('select version_num from alembic_version').fetchall() == [('20261022_0059',)]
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
    web = [{'pid': c.pid, 'created': psutil.Process(c.pid).create_time()} for c in m.listeners(5173)]
    assert web and not (OUT / 'empty-pycache').exists()
    for key in ('PYTHONPATH','PYTHONHOME','PYTHONPYCACHEPREFIX'):
        env.pop(key, None)
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    command = [str(runtime / 'venv/Scripts/python.exe'),'-B','-X','pycache_prefix='+str(OUT / 'empty-pycache'),'-m','app.main','--no-reload']
    probe_code = (
        "import json; from app.core.config import get_settings; s=get_settings(); "
        "assert not s.flags.managed_instruction_skills_v1; "
        "assert not s.flags.office_trial_acceptance_v1; "
        "assert not s.flags.office_natural_language_plan_v1; "
        "assert s.flags.attachment_model_preauth_v1; "
        "assert s.api_port==5100 and s.api_host=='127.0.0.1'; "
        "print(json.dumps({'pending_features_disabled':True,'attachment_preauth_enabled':True}))"
    )
    probe = subprocess.run([command[0], '-B', '-X', 'pycache_prefix='+str(OUT / 'probe-pycache'), '-c', probe_code],
        cwd=ROOT / 'apps/api', env=env, capture_output=True, text=True)
    assert probe.returncode == 0, 'pre-start flag/config verification failed; API remains running'
    probe_result = json.loads(probe.stdout)
    record = {'at':datetime.now(UTC).isoformat(),'gate':'prepared','old_pid':api.pid,'old_created':api.create_time(),
        'source_sha256':manifest['source_sha256'],'runtime_sha256':manifest['runtime_sha256'],
        'command':command,'web':web,'active_tasks':0,'active_api_connections':0,'office_containers':0,
        'model_publication':publication,'configuration_changed':False,'environment_values_serialized':False,
        'retained_process_override':{key: 'false' for key in PENDING_FLAGS},
        'new_explicit_false_process_keys':added_false_keys,
        'root_configuration_changed':False,
        'pre_start_flag_verification':probe_result,
        'web_and_doc_changes_outside_api_reload':non_api_drift,
        'source_files_overwritten':0}
    m.write('prepared.json', record)
    return command, env, record

m.prepare = prepare
if action == 'freeze':
    prior_manifest = json.loads((ROOT / 'artifacts/r2-release/cross-provider-20261025/target/manifest.json').read_text())
    result = m.bundle.build(m.TARGET, Path(prior_manifest['runtime_directory']), label=label,
        resources=Path(prior_manifest['resources_directory']),
        office_images=tuple(prior_manifest['office_image_references']),
        target_office_image=prior_manifest['profiles']['target']['office_agent_image'],
        rollback_office_image=prior_manifest['profiles']['rollback']['office_agent_image'])
    assert not result['source_drift_during_copy']
    print(json.dumps({'source_sha256':result['source_sha256'],'files':len(result['files'])}))
elif action == 'prepare':
    print(json.dumps(prepare()[2]))
elif action == 'cutover':
    m.cutover()
elif action == 'verify':
    import urllib.request
    current = json.loads((OUT / 'launch.json').read_text())
    api_ids = {c.pid for c in m.listeners(5100)}
    assert len(api_ids) == 1
    api = psutil.Process(api_ids.pop())
    assert api.ppid() == current['launcher_pid']
    active_environment = api.environ()
    assert all(active_environment.get(key) == 'false' for key in PENDING_FLAGS)
    non_api_drift = m.check_source(json.loads((m.TARGET / 'manifest.json').read_text()))
    with urllib.request.urlopen('http://127.0.0.1:5100/health', timeout=10) as response:
        health = json.load(response)
    with urllib.request.urlopen('http://127.0.0.1:5100/readyz', timeout=10) as response:
        ready = json.load(response)
    assert health['status'] == 'ok' and ready['status'] == 'ready'
    record = {'shared_restart_performed': True, 'api_pid': api.pid, 'api_created': api.create_time(),
        'parent_pid': api.ppid(), 'source_sha256': current['source_sha256'], 'health':health,'ready':ready,
        'configuration_changed':False, 'root_configuration_changed':False,
        'retained_process_override':{key: 'false' for key in PENDING_FLAGS},
        'web_and_doc_changes_outside_api_reload':non_api_drift,
        'model_publication':current['model_publication']}
    m.write('loaded.json', record)
    print(json.dumps(record))
else:
    raise SystemExit('freeze | prepare | cutover | verify')
