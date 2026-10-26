"""Prepare one destination-only reload; cutover remains a separately approved action."""
from datetime import UTC, datetime
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

from dotenv import dotenv_values

ROOT = Path('E:/TraeWorkStation/enterprise-rag-v2')
REPORT = Path(__file__).resolve().parent
OUT = ROOT / 'artifacts/r2-release/model-destination-20261025'
helper = ROOT / 'artifacts/r2-release/attachment-reload-20261025-01/reload.py'
spec = importlib.util.spec_from_file_location('existing_normal_reload', helper)
maintenance = importlib.util.module_from_spec(spec)
spec.loader.exec_module(maintenance)
identity = json.loads((REPORT / 'current-process.json').read_text())
maintenance.OUT = OUT
maintenance.TARGET = OUT / 'target-final'
maintenance.OLD_PID = identity['api_pid']
maintenance.OLD_CREATED = identity['api_create_time']
maintenance.OLD_STUB = identity['stub_pid']
maintenance.OLD_STUB_CREATED = identity['stub_create_time']
maintenance.OLD_LOG = Path(identity['old_log'])
base_prepare = maintenance.prepare


def prepare():
    package = json.loads((REPORT / 'package-verified.json').read_text())
    assert package['gate'] == 'passed' and not package['api_product_code_changes']
    maintenance.write('package-final-verified.json', package)
    command, environment, record = base_prepare()
    assert not record['web_and_doc_changes_outside_api_reload'], 'new edits after reviewed target; do not stop'
    change = json.loads((REPORT / 'config-change.json').read_text())
    current = dotenv_values(ROOT / '.env')['MODEL_ACCESS_DESTINATIONS']
    assert hashlib.sha256(current.encode()).hexdigest() == change['new_destinations_sha256'], 'destination drift'
    before = json.loads(environment['MODEL_ACCESS_DESTINATIONS'])
    assert before == identity['previous_destinations'], 'live destination drift'
    after = json.loads(current)
    assert after == before + [change['destination']], 'only the reviewed destination may change'
    environment['MODEL_ACCESS_DESTINATIONS'] = current
    # Settings-only import: no app lifespan, shared database recovery or model calls.
    code = "import json;from app.core.config import get_settings;s=get_settings();print(json.dumps({'destinations':[p.model_dump(exclude={'allowed_ip_ranges'}) for p in s.model_access_destinations],'database':s.database_url,'port':s.api_port}))"
    result = subprocess.run([command[0], '-B', '-X', 'pycache_prefix=' + str(OUT / 'config-probe-pycache'), '-c', code],
                            cwd=ROOT / 'apps/api', env=environment, capture_output=True, text=True)
    assert result.returncode == 0, 'isolated destination Settings check failed'
    settings = json.loads(result.stdout)
    assert settings['port'] == 5100 and settings['database'] == 'sqlite:///' + (ROOT / 'data/app.db').as_posix()
    assert [p['destination_id'] for p in settings['destinations']] == [p['destination_id'] for p in after]
    assert settings['destinations'][-1]['base_url'] == 'https://api.deepseek.com'
    record.update(destination_configuration_sha256=change['new_destinations_sha256'],
                  previous_destination_ids=[p['destination_id'] for p in before],
                  prepared_destination_ids=[p['destination_id'] for p in after],
                  only_environment_override='MODEL_ACCESS_DESTINATIONS',
                  isolated_settings_check=settings,
                  maintenance_helper_sha256=hashlib.sha256(helper.read_bytes()).hexdigest(),
                  shared_restart_performed=False)
    maintenance.write('prepared.json', record)
    (REPORT / 'reload-prepared.json').write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
    return command, environment, record


maintenance.prepare = prepare
if __name__ == '__main__':
    if sys.argv[1:] == ['prepare']:
        _, _, record = prepare()
        print(json.dumps({'gate': record['gate'], 'source_sha256': record['source_sha256'],
                          'destination_configuration_sha256': record['destination_configuration_sha256'],
                          'shared_restart_performed': False}))
    elif sys.argv[1:] == ['cutover']:
        # Invoke only after owner approval of this target and configuration change.
        maintenance.cutover()
    else:
        raise SystemExit('prepare | cutover')
