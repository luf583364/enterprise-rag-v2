"""Read-only release/config proof; login/logout only the maintenance account's session."""
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess

import httpx
import psutil
from dotenv import dotenv_values

ROOT = Path('E:/TraeWorkStation/enterprise-rag-v2')
REPORT = Path(__file__).resolve().parent
OUT = ROOT / 'artifacts/r2-release/model-destination-20261025'
record = {'at': datetime.now(UTC).isoformat(), 'checks': [], 'model_calls': 0,
          'model_config_writes': 0, 'credentials_exported': False}
try:
    package = json.loads((REPORT / 'package-verified.json').read_text())
    launch = json.loads((OUT / 'launch.json').read_text())
    assert launch['source_sha256'] == package['source_sha256']
    listeners = [c for c in psutil.net_connections('tcp')
                 if c.laddr and c.laddr.port == 5100 and c.status == psutil.CONN_LISTEN]
    assert len({c.pid for c in listeners}) == 1
    process = psutil.Process(listeners[0].pid)
    assert process.ppid() == launch['launcher_pid'] and process.cmdline() == [process.exe(), *launch['command'][1:]]
    assert process.cwd() == launch['cwd']
    destinations = process.environ()['MODEL_ACCESS_DESTINATIONS']
    assert hashlib.sha256(destinations.encode()).hexdigest() == launch['destination_configuration_sha256']
    record.update(api_pid=process.pid, api_created=process.create_time(), command=process.cmdline(),
                  source_sha256=package['source_sha256'],
                  destination_configuration_sha256=launch['destination_configuration_sha256'],
                  process_destination_ids=[p['destination_id'] for p in json.loads(destinations)])
    current_web = {c.pid for c in psutil.net_connections('tcp')
                   if c.laddr and c.laddr.port == 5173 and c.status == psutil.CONN_LISTEN}
    assert current_web == {p['pid'] for p in launch['web']}
    assert all(psutil.Process(p['pid']).create_time() == p['created'] for p in launch['web'])
    record['frontend_unchanged'] = True
    values = dotenv_values(ROOT / '.env')
    with httpx.Client(base_url='http://127.0.0.1:5100', timeout=30, trust_env=False,
                      headers={'Origin': 'http://127.0.0.1:5173'}) as client:
        def request(method, path, **kwargs):
            response = client.request(method, path, **kwargs)
            record['checks'].append({'method': method, 'path': path, 'status': response.status_code})
            assert response.status_code == 200, 'unexpected status at ' + path
            return response
        for path in ['/health', '/readyz']:
            request('GET', path)
        logged_in = False
        try:
            request('POST', '/api/auth/login', json={'username': values['SMOKE_USERNAME'], 'password': values['SMOKE_PASSWORD']})
            logged_in = True
            items = request('GET', '/api/model-access/v1/destinations').json()
            assert [p['destination_id'] for p in items] == record['process_destination_ids']
            deepseek = [p for p in items if p['destination_id'] == 'deepseek-official']
            assert len(deepseek) == 1 and deepseek[0]['destination_revision'] == 1
            assert deepseek[0]['base_url'] == 'https://api.deepseek.com'
            record.update(destination_ids=[p['destination_id'] for p in items], deepseek=deepseek)
            providers = request('GET', '/api/model-access/v1/providers').json()
            record['provider'] = next(p for p in providers if p['provider_key'] == 'deepseek')
            state = request('GET', '/api/model-access/v1/state').json()
            assert state['active_release_id'] == 'b208a92474084ae497554a70959c4958'
            record['active_release_id'] = state['active_release_id']
        finally:
            if logged_in:
                request('POST', '/api/auth/logout', json={})
    with sqlite3.connect((ROOT / 'data/app.db').as_uri() + '?mode=ro', uri=True) as db:
        assert db.execute('select version_num from alembic_version').fetchall() == [('20261022_0059',)]
        assert db.execute('select activation_revision from model_access_workspaces').fetchall() == [(6,)]
        assert db.execute("select count(*) from chat_sessions where active_correlation_id is not null and active_correlation_id<>''").fetchone()[0] == 0
        assert db.execute('select count(*) from managed_skill_runs').fetchone()[0] == 0
        assert db.execute('select count(*) from report_runs').fetchone()[0] == 0
    assert not subprocess.check_output(['docker', 'ps', '-q', '--filter', 'label=enterprise-rag.office.run'], text=True).strip()
    record.update(database_revision='20261022_0059', activation_revision=6, active_chat_tasks=0,
                  office_runs=0, report_runs=0, office_containers=0, gate='passed')
except Exception as error:
    record.update(gate='failed', failure_type=type(error).__name__, failure=str(error))
    raise
finally:
    record['http_requests'] = len(record['checks'])
    (REPORT / 'shared-loaded.json').write_text(json.dumps(record, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps({key: record.get(key) for key in ['gate', 'api_pid', 'destination_ids', 'active_release_id', 'http_requests']}))
