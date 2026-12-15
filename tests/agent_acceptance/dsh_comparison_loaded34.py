"""Local-only34 load evidence. No HTTP except owned health; no model/config writes."""
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'tests/dsh_comparison_runtime'
WS = BASE / 'ws'
E = ROOT / 'docs/reports/agent-comprehensive-20261102/evidence'
PREFIX = 'dsh-comparison-integrated34'
TARGETS = {
    'apps/api/app/application/orchestration/bounded_chat_agent.py': 'e21c618dfcda985bebe1ecac69a8f8e06c5f0d653468d379dbd71e425eb95f10',
    'apps/api/app/application/analysis/attachment_semantic_entailment_verifier.py': 'b13ae486b027562f4c54fadf9580a3bd92c9fd06e153fc6b99ba735ef925fed1',
}
UNCHANGED = {
    'apps/api/app/application/analysis/attachment_draft_review.py': '08d715bb36133f083bc0949a84f79c071da71c354dd95465711ba3c9d9be710b',
    'apps/api/app/domain/agent_run/attachment_analysis_draft.py': '6b3bd6a90de74677f6b96fd9a31a02c36dc6babf191ec658842cdf7cb5fb3939',
}

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read(path):
    return json.loads(path.read_text(encoding='utf-8'))

def save(suffix, value):
    (E / (PREFIX + suffix)).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')

def control_state():
    with sqlite3.connect((WS / 'data/app.db').as_uri() + '?mode=ro', uri=True) as c:
        rows = c.execute('select workspace_id,data_profile_id,draft_revision,draft_payload,activation_revision,state_payload from model_access_workspaces').fetchall()
        states = [{'workspace_id': r[0], 'data_profile_id': r[1], 'draft_revision': r[2],
                   'draft_sha256': hashlib.sha256(r[3].encode()).hexdigest(),
                   'activation_revision': r[4], 'state': json.loads(r[5])} for r in rows]
        role_count = c.execute('select count(*) from user_role_assignments where user_id=? and role_id=?',
                              ('04819050-e0bc-45d5-9f07-5923dfe5ae4e', '88e6e312-b694-4ec7-a302-3874cca98176')).fetchone()[0]
        grants = []
        for gid, payload, status, rev in c.execute('select grant_id,payload,status,revision from egress_grants where grant_id in (?,?)',
                    ('072d9b7b788444c5ae82e57b43711eab', 'e250c3656746448fa9101ed0a83f9ded')):
            p = json.loads(payload)
            grants.append({'grant_id': gid, 'purpose': p.get('purpose'), 'status': status, 'revision': rev, 'expires_at': p.get('expires_at')})
    assert states[0]['state']['active_release_id'] == '6b5f2255a75b473eb4c12879793a80de'
    assert states[0]['activation_revision'] == 35
    assert role_count == 0 and len(grants) == 2 and all(x['status'] == 'REVOKED' for x in grants)
    return {'model_workspaces': states, 'temporary_role_absent': role_count == 0, 'grants': sorted(grants, key=lambda x: x['grant_id']),
            'env_sha256': sha(WS / '.env'), 'model_wire_sha256': sha(BASE / 'model-wire.jsonl')}

if sys.argv[1] == 'prepare':
    assert not (E / (PREFIX + '-source-manifest.json')).exists()
    loaded = read(BASE / 'loaded-modules.json')
    for m in loaded['modules'].values():
        assert sha(Path(m['path'])) == m['sha256'], m['path']
    for rel, expected in TARGETS.items():
        assert sha(ROOT / rel) == expected, rel
    for rel, expected in UNCHANGED.items():
        assert sha(ROOT / rel) == sha(WS / rel) == expected, rel
    before = control_state()
    files = []
    for rel, expected in TARGETS.items():
        backup = BASE / 'code-rollback/integrated34' / rel
        assert not backup.exists()
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(WS / rel, backup)
        files.append({'path': rel, 'before_sha256': sha(backup), 'approved_sha256': expected, 'backup_path': str(backup)})
    save('-source-manifest.json', {'status': 'prepared_loaded_only', 'prior_pid': loaded['pid'], 'files': files,
                                 'unchanged': UNCHANGED, 'before': before, 'other_imported_snapshot_modules_unchanged': len(loaded['modules']) - 2})
    for rel in TARGETS:
        shutil.copy2(ROOT / rel, WS / rel)
    print('Two files backed up and synchronized; no control-plane or model operations.')
elif sys.argv[1] == 'proof':
    import httpx
    prior = read(E / (PREFIX + '-source-manifest.json'))
    loaded = read(BASE / 'loaded-modules.json')
    assert loaded['pid'] != prior['prior_pid']
    actual = []
    for rel, expected in {**TARGETS, **UNCHANGED}.items():
        name = rel.removeprefix('apps/api/').removesuffix('.py').replace('/', '.')
        m = loaded['modules'][name]
        assert Path(m['path']).resolve() == (WS / rel).resolve()
        assert m['sha256'] == sha(WS / rel) == sha(ROOT / rel) == expected
        actual.append({'module': name, **m})
    after = control_state()
    assert after == prior['before']
    health = httpx.get('http://127.0.0.1:5128/health', trust_env=False, timeout=15)
    health.raise_for_status()
    proof = {'status': 'loaded_only_no_business_authorization', 'checked_at': datetime.now(timezone.utc).isoformat(),
             'pid': loaded['pid'], 'cwd': loaded['cwd'], 'health': health.status_code, 'modules': actual,
             'control_state': after, 'control_state_unchanged': True, 'flags': loaded['flags'],
             'business_requests': 0, 'probes': 0, 'publications': 0, 'permission_changes': 0,
             'web_and_shared_services': 'not restarted or modified'}
    save('-loaded-proof.json', proof)
    print(json.dumps({'pid': loaded['pid'], 'health': health.status_code, 'control_state_unchanged': True, 'model_calls': 0}))
