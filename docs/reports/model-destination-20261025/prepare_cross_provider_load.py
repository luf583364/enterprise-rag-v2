"""Bind the existing normal-stop maintenance procedure to the new reviewed target."""
import importlib.util
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
REPORT = Path(__file__).resolve().parent
ROOT = REPORT.parents[2]
spec = importlib.util.spec_from_file_location('previous', REPORT / 'prepare_capability_load.py')
previous = importlib.util.module_from_spec(spec)
spec.loader.exec_module(previous)
previous.package = json.loads((REPORT / 'cross-provider-package.json').read_text())
previous.OUT = ROOT / 'artifacts/r2-release/cross-provider-20261025'
previous.maintenance.OUT = previous.OUT
previous.maintenance.TARGET = Path(previous.package['target_directory'])
loaded = json.loads((REPORT / 'capability-shared-loaded.json').read_text())
launch = json.loads((ROOT / 'artifacts/r2-release/model-capabilities-20261025/launch.json').read_text())
assert loaded['source_sha256'] == previous.package['baseline_source_sha256'] == launch['source_sha256']
previous.maintenance.OLD_PID = loaded['api_pid']
previous.maintenance.OLD_CREATED = loaded['api_created']
previous.maintenance.OLD_STUB = launch['launcher_pid']
previous.maintenance.OLD_STUB_CREATED = launch['launcher_created']
previous.maintenance.OLD_LOG = ROOT / 'artifacts/r2-release/model-capabilities-20261025/api.stderr.log'

def prepare():
    return previous.prepare(proof_prefix='cross-provider', output_name='cross-provider-prepared.json')

previous.maintenance.prepare = prepare
if __name__ == '__main__':
    if sys.argv[1:] == ['prepare']:
        _, _, record = prepare()
        print(json.dumps({key:record[key] for key in ('gate','source_sha256','old_pid','database_revision',
            'active_release_id','activation_revision','active_tasks','active_api_connections','office_containers','shared_restart_performed')}))
    elif sys.argv[1:] == ['cutover']:
        previous.maintenance.cutover()  # Requires target-specific owner maintenance approval.
    else:
        raise SystemExit('prepare | cutover')
