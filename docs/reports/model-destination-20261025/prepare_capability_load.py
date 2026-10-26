"""Prepare the reviewed model-catalog reload; cutover requires a separate owner approval."""
from datetime import UTC, datetime
import hashlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

import psutil
from dotenv import dotenv_values

ROOT = Path('E:/TraeWorkStation/enterprise-rag-v2')
REPORT = Path(__file__).resolve().parent
OUT = ROOT / 'artifacts/r2-release/model-capabilities-20261025'
spec = importlib.util.spec_from_file_location('normal_reload', ROOT / 'artifacts/r2-release/attachment-reload-20261025-01/reload.py')
maintenance = importlib.util.module_from_spec(spec)
spec.loader.exec_module(maintenance)
package = json.loads((REPORT / 'capability-defaults-load-package.json').read_text())
prior = json.loads((ROOT / 'artifacts/r2-release/model-destination-20261025/launch.json').read_text())
loaded = json.loads((REPORT / 'shared-loaded.json').read_text())
maintenance.OUT = OUT
maintenance.TARGET = Path(package['target_directory'])
maintenance.OLD_PID = loaded['api_pid']
maintenance.OLD_CREATED = loaded['api_created']
maintenance.OLD_STUB = prior['launcher_pid']
maintenance.OLD_STUB_CREATED = prior['launcher_created']
maintenance.OLD_LOG = ROOT / 'artifacts/r2-release/model-destination-20261025/api.stderr.log'


def check_source(manifest):
    current = {p: maintenance.bundle.digest(ROOT / p) for p in maintenance.bundle.source_paths(ROOT)}
    assert current == manifest['files'], 'new source edits since frozen target; do not stop or overwrite'
    return []


def prepare(*, proof_prefix='capability-load', output_name='capability-load-prepared.json'):
    manifest_path = maintenance.TARGET / 'manifest.json'
    assert maintenance.bundle.digest(manifest_path) == package['target_manifest_sha256']
    manifest = json.loads(manifest_path.read_text())
    check_source(manifest)
    for name in ('target', 'rollback'):
        proof = json.loads((REPORT / f'{proof_prefix}-{name}-rehearsal.json').read_text())
        assert proof['status'] == 'startup_history_shutdown_passed'
        assert proof['source_sha256'] == package[f'{name}_source_sha256']
        assert proof['package_manifest_sha256'] == package[f'{name}_manifest_sha256']
    old = psutil.Process(maintenance.OLD_PID)
    stub = psutil.Process(maintenance.OLD_STUB)
    assert old.create_time() == maintenance.OLD_CREATED and old.ppid() == stub.pid
    assert stub.create_time() == maintenance.OLD_STUB_CREATED
    assert old.cwd() == str(ROOT / 'apps/api') and old.cmdline()[-3:] == ['-m', 'app.main', '--no-reload']
    assert {c.pid for c in maintenance.listeners(5100)} == {old.pid}
    environment = old.environ()  # Credentials remain in memory; no environment export.
    runtime = Path(manifest['runtime_directory'])
    assert Path(old.exe()) == runtime / 'python/python.exe'
    assert Path(stub.exe()) == runtime / 'venv/Scripts/python.exe'
    flags = {k: v for k, v in dotenv_values(ROOT / '.env').items() if k.startswith('FF_V2_') and v is not None}
    assert flags == manifest['configuration_whitelist'], 'flag intent drift'
    overrides = manifest['profiles']['target']['overrides']
    assert overrides == package['held_disabled_flags']
    assert all(environment.get(k) == v for k, v in flags.items() if k not in overrides), 'existing active flags changed'
    environment.update(overrides)
    projection = maintenance.bundle.configuration_projection(ROOT / 'apps/api/config/application.local.yaml')
    assert hashlib.sha256(json.dumps(projection, sort_keys=True).encode()).hexdigest() == manifest['application_configuration_sha256']
    assert environment['OFFICE_AGENT_IMAGE'] == manifest['profiles']['target']['office_agent_image']
    database = ROOT / 'data/app.db'
    with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as db:
        revision = db.execute('select version_num from alembic_version').fetchone()[0]
        assert revision == '20261022_0059', 'recheck database compatibility before maintenance'
        active_chat = db.execute("select count(*) from chat_sessions where active_correlation_id is not null and active_correlation_id<>''").fetchone()[0]
        office_states = {r[0] for r in db.execute("select distinct json_extract(payload,'$.status') from managed_skill_runs")}
        assert office_states <= {'succeeded', 'failed', 'cancelled', 'timed_out'}, 'active office task; wait'
        allowed = {'report_runs': {'succeeded', 'failed', 'cancelled'},
                   'ingestion_jobs': {'ready', 'failed', 'pending_activation', 'needs_ocr'},
                   'knowledge_base_change_jobs': {'succeeded', 'failed', 'cancelled'},
                   'chat_attachment_jobs': {'ready', 'failed', 'cancelled', 'expired'},
                   'report_jobs': {'ready', 'failed', 'cancelled'}}
        assert active_chat == 0, 'active chat; wait, do not cancel'
        for table, terminal in allowed.items():
            assert {r[0] for r in db.execute(f'select distinct status from {table}')} <= terminal, f'active {table}; wait'
        assert db.execute('select count(*) from report_schedule_revisions where is_current=1').fetchone()[0] == 0, 'active schedule; separate scope required'
        # Store only publication identity, never state_payload or draft/connection content.
        state = db.execute("select activation_revision,json_extract(state_payload,'$.active_release_id') from model_access_workspaces").fetchall()
        assert len(state) == 1
    assert not subprocess.check_output(['docker', 'ps', '-q', '--filter', 'label=enterprise-rag.office.run'], text=True).strip()
    idle_deadline = time.monotonic() + 20
    while any(c.laddr.port == 5100 and c.status == psutil.CONN_ESTABLISHED for c in old.net_connections('tcp')):
        assert time.monotonic() < idle_deadline, 'shared HTTP/SSE connections remain; do not stop'
        time.sleep(.5)
    web = [{'pid': c.pid, 'created': psutil.Process(c.pid).create_time()} for c in maintenance.listeners(5173)]
    assert web
    prefix = OUT / 'empty-pycache'
    assert not prefix.exists(), 'fresh cache prefix required'
    for name in ('PYTHONPATH', 'PYTHONHOME', 'PYTHONPYCACHEPREFIX'):
        environment.pop(name, None)
    environment['PYTHONDONTWRITEBYTECODE'] = '1'
    command = [str(runtime / 'venv/Scripts/python.exe'), '-B', '-X', 'pycache_prefix=' + str(prefix), '-m', 'app.main', '--no-reload']
    code = "import json;from app.core.config import get_settings;from app.domain.model_access.catalog import builtin_catalog;s=get_settings();print(json.dumps({'port':s.api_port,'host':s.api_host,'database':s.database_url,'instruction':s.flags.managed_instruction_skills_v1,'preauth':s.flags.attachment_model_preauth_v1,'catalog':builtin_catalog('deepseek')['catalog_version']}))"
    checked = subprocess.run([command[0], '-B', '-X', 'pycache_prefix=' + str(OUT / 'settings-check-pycache'), '-c', code], cwd=ROOT / 'apps/api', env=environment, capture_output=True, text=True)
    assert checked.returncode == 0, 'settings-only isolated import failed'
    settings = json.loads(checked.stdout)
    assert settings['port'] == 5100 and settings['host'] == '127.0.0.1'
    assert settings['database'] == 'sqlite:///' + database.as_posix()
    assert settings['instruction'] is False and settings['preauth'] is False
    assert settings['catalog'] == 'model-catalog.2026-10-25.v1'
    check_source(manifest)
    record = {'checked_at': datetime.now(UTC).isoformat(), 'gate': 'prepared',
        'source_sha256': manifest['source_sha256'], 'runtime_sha256': manifest['runtime_sha256'],
        'old_pid': old.pid, 'old_created': old.create_time(), 'command': command,
        'cwd': str(ROOT / 'apps/api'), 'web': web, 'active_tasks': 0, 'active_api_connections': 0,
        'office_containers': 0, 'database_revision': revision, 'activation_revision': state[0][0],
        'active_release_id': state[0][1], 'held_disabled_flags': overrides, 'settings_check': settings,
        'environment_values_serialized': False, 'source_files_overwritten': 0,
        'shared_restart_performed': False, 'web_and_doc_changes_outside_api_reload': []}
    maintenance.write('prepared.json', record)
    (REPORT / output_name).write_text(json.dumps(record, indent=2), encoding='utf-8')
    return command, environment, record


maintenance.prepare = prepare
maintenance.check_source = check_source
if __name__ == '__main__':
    if sys.argv[1:] == ['prepare']:
        _, _, record = prepare()
        print(json.dumps({'gate': record['gate'], 'source_sha256': record['source_sha256'], 'shared_restart_performed': False}))
    elif sys.argv[1:] == ['cutover']:
        # This command is prepared, not authorized by the user's display bug report.
        maintenance.cutover()
    else:
        raise SystemExit('prepare | cutover')
