"""Copy three approved files into the stopped snapshot; offline checks only."""
from datetime import datetime, timezone
import hashlib
import importlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

R = Path(__file__).resolve().parents[2]
B = R / 'tests/dsh_comparison_runtime'
W = B / 'ws'
E = R / 'docs/reports/agent-comprehensive-20261102/evidence'
APPROVED = {
    'apps/api/app/application/orchestration/bounded_chat_agent.py': '46c045aaa8d295b7c892ae6c742237fe565d62f0e84516180966775fe3d1072e',
    'apps/api/app/domain/model_access/tool_turn.py': '1983d4b9ce48254842c0db2d5728285d1dab8c668bc84621d912fcc50bd02ea6',
    'apps/api/app/infrastructure/llm/model_access_generator.py': '317b85b77dec3b11777cddafe45af97890e7bcc6f3315f6b35b5c5a52ce65801',
}
UNCHANGED = {
    'apps/api/app/application/model_access/chat_model_sources.py': '0b4a24af9fd5f52e20aa8edaa5ad8049035aa1abf5e6cccc076651adbad21340',
    'apps/api/app/domain/context/resolver.py': '83de40ed764029ad1844ee3eba11c69f2e4f51f13512aaf52cad072889185942',
    'apps/api/app/application/analysis/attachment_semantic_entailment_verifier.py': '908ac74da07b65a61fdcf718801fa9166b194ee871e9f663d14cd1378f6b0d8e',
    'apps/api/app/infrastructure/llm/bounded_agent_model.py': '7b03267fe37c5f21ef8b11d6fc9087f8f2bc508d88c897589dd13bcdbcef4c96',
    'apps/api/app/infrastructure/storage/bounded_agent_runs.py': 'cc3caf7705b4d0fded53731857345f59b8d37e3dabdbd58f2bd26182cdc15c16',
}
OUT = E / 'dsh-comparison-integrated40-stopped-proof.json'
assert not OUT.exists()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def stopped():
    command = "if (Get-Process -Id 41892 -ErrorAction SilentlyContinue) { exit 2 } else { Write-Output 'stopped' }"
    result = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', command],
                            capture_output=True, text=True, check=True)
    assert result.stdout.strip() == 'stopped'


def controls():
    with sqlite3.connect((W / 'data/app.db').as_uri() + '?mode=ro', uri=True) as c:
        rev, draft, activation, state = c.execute(
            'select draft_revision,draft_payload,activation_revision,state_payload from model_access_workspaces').fetchone()
        state = json.loads(state)
        assert rev == 62 and activation == 36
        assert state['active_release_id'] == 'ee0117a1d5844551a7aec37b25b109d4'
        assert not c.execute('select 1 from user_role_assignments where user_id=? and role_id=?',
            ('04819050-e0bc-45d5-9f07-5923dfe5ae4e', '88e6e312-b694-4ec7-a302-3874cca98176')).fetchone()
        grants = []
        for version in (34, 37, 39):
            for old in read(E / f'dsh-comparison-integrated{version}-window-renewal.json')['grants']:
                row = c.execute('select grant_id,status,revision,revoked_at from egress_grants where grant_id=?',
                                (old['grant_id'],)).fetchone()
                assert row[1] == 'REVOKED'
                grants.append(dict(zip(('grant_id', 'status', 'revision', 'revoked_at'), row)))
    return {'draft_revision': rev, 'draft_sha256': hashlib.sha256(draft.encode()).hexdigest(),
            'state': state, 'temporary_role_absent': True, 'grants': grants,
            'env_sha256': sha(W / '.env'), 'model_wire_sha256': sha(B / 'model-wire.jsonl')}


loaded = read(B / 'loaded-modules.json')
assert loaded['pid'] == 41892
stopped()
for item in loaded['modules'].values():
    assert sha(Path(item['path'])) == item['sha256'], item['path']
for relative, expected in APPROVED.items():
    assert sha(R / relative) == expected, relative
for relative, expected in UNCHANGED.items():
    assert sha(R / relative) == sha(W / relative) == expected, relative
before = controls()
entries = []
for relative, expected in APPROVED.items():
    backup = B / 'code-rollback/integrated40' / relative
    assert not backup.exists()
    backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(W / relative, backup)
    entries.append({'path': relative, 'before_sha256': sha(backup), 'approved_sha256': expected,
                    'backup_path': str(backup)})
manifest = {'status': 'stopped_snapshot_preparation_only', 'files': entries,
            'unchanged_root_and_snapshot': UNCHANGED,
            'prior_imported_snapshot_files_verified_unchanged': len(loaded['modules']),
            'rollback': 'Restore only the three backups to their identical relative snapshot paths; verify before_sha256. Keep API stopped. Do not change model configuration or grants.'}
(E / 'dsh-comparison-integrated40-source-manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
for relative in APPROVED:
    shutil.copy2(R / relative, W / relative)

sys.dont_write_bytecode = True
sys.path.insert(0, str(R / 'tests/agent_comprehensive_runtime/python-packages'))
sys.path.insert(0, str(W / 'apps/api'))
imports = []
for relative, expected in {**APPROVED, **UNCHANGED}.items():
    module_name = relative.removeprefix('apps/api/').removesuffix('.py').replace('/', '.')
    module = importlib.import_module(module_name)
    path = Path(module.__file__).resolve()
    assert path == (W / relative).resolve() and sha(path) == expected
    imports.append({'module': module_name, 'path': str(path), 'sha256': expected})
after = controls()
assert after == before
stopped()
proof = {'status': 'stopped_offline_import_only_not_runtime_loaded',
         'checked_at': datetime.now(timezone.utc).isoformat(), 'last_runtime_pid': 41892,
         'process_absent_before_and_after': True, 'offline_imports': imports,
         'controls_before': before, 'controls_after_identical': True,
         'network_calls': 0, 'business_requests': 0, 'probes': 0, 'publications': 0,
         'role_or_grant_changes': 0, 'service_started': False, 'web_and_shared_services': 'unchanged',
         'next_acceptance_authorized': False}
OUT.write_text(json.dumps(proof, indent=2), encoding='utf-8')
print(json.dumps({'proof': str(OUT), 'copied_files': len(APPROVED), 'api_stopped': True,
                  'controls_unchanged': True, 'next_acceptance_authorized': False}))
