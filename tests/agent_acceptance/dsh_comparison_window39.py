"""One approved same-byte original in a clean employee session; no chat request."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import httpx
from dotenv import dotenv_values
from client import upload

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'tests/dsh_comparison_runtime'
E = ROOT / 'docs/reports/agent-comprehensive-20261102/evidence'
OUT = E / 'dsh-comparison-integrated39-window-renewal.json'
assert not OUT.exists()
UNTIL = '2026-11-03T08:46:30Z'
assert datetime.now(timezone.utc) < datetime.fromisoformat(UNTIL.replace('Z', '+00:00'))
USER = '04819050-e0bc-45d5-9f07-5923dfe5ae4e'
ROLE = '88e6e312-b694-4ec7-a302-3874cca98176'
PRO = '7e30b3fba8364b5e8eee9f87d3858af4'
SHA = 'c1b0fa0d50eb30675836b9af975db38a190ad032553da4a034e8f5979f3ff90b'
REASON = 'Owner approved integrated39 original-only clean-session three requests, until2026-11-03T08:46:30Z; answer and attachment_analysis only.'
env = dotenv_values(BASE / 'ws/.env')
credentials = json.loads((ROOT / 'tests/ca27/credentials.json').read_text(encoding='utf8'))
original = json.loads((E / 'dsh-comparison-integrated29-1-prepared.json').read_text(encoding='utf8'))
path = Path(original['source']['path'])
assert sha256(path.read_bytes()).hexdigest() == SHA
proof = {'approval': REASON, 'grants': [], 'documents': []}

def save():
    OUT.write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding='utf8')

def checked(response):
    response.raise_for_status()
    return response.json()

opts = {'base_url': 'http://127.0.0.1:5128', 'trust_env': False, 'timeout': 30,
        'headers': {'Origin': 'http://127.0.0.1:5198'}}
with httpx.Client(**opts) as employee, httpx.Client(**opts) as admin:
    checked(employee.get('/health'))
    checked(employee.post('/api/auth/login', json=credentials))
    assert checked(employee.get('/api/auth/me'))['user_id'] == USER
    available = checked(employee.get('/api/model-access/v1/availability'))
    session = checked(employee.post('/api/sessions', json={'session_type': 'dialogue', 'title': 'DSH integrated39 original fresh acceptance',
        'network_preference': {'contract_version': 'network-policy.v1', 'answer_method': 'cloud',
                              'expected_availability_revision': available['availability_revision'], 'answer_model_entry_id': PRO}}))
    assert session['network_binding']['answer_model_entry_id'] == PRO
    ref = upload(employee, 'dsh-comparison-integrated39-1', path, session)
    content = employee.get(f'/api/chat/attachments/{ref}/content', params={'session_id': session['session_id']})
    content.raise_for_status()
    assert sha256(content.content).hexdigest() == SHA
    prepared = {'session': session, 'attachment_ref': ref, 'source': {'path': str(path), 'sha256': SHA}}
    (E / 'dsh-comparison-integrated39-1-prepared.json').write_text(json.dumps(prepared, ensure_ascii=False, indent=2), encoding='utf8')
    proof['documents'].append({'session_id': session['session_id'], 'attachment_ref': ref, 'sha256': SHA})
    save()
    checked(admin.post('/api/auth/login', json={'username': env['SMOKE_USERNAME'], 'password': env['SMOKE_PASSWORD']}))
    proof['before'] = checked(admin.get(f'/api/admin/users/{USER}/roles'))
    assert 'network.egress_grant.manage' not in proof['before']['capabilities']
    role = next(r for r in checked(admin.get('/api/admin/roles'))['items'] if r['id'] == ROLE)
    caps = checked(admin.get(f'/api/admin/roles/{ROLE}/capabilities'))['capabilities']
    assert [x['key'] for x in caps] == ['network.egress_grant.manage']
    proof['assignment'] = checked(admin.post(f'/api/admin/users/{USER}/roles', json={
        'role_id': ROLE, 'expected_role_version': role['version'], 'valid_until': UNTIL, 'reason': REASON}))
    save()
    try:
        dest = next(d for d in checked(employee.get('/api/admin/network-policy/egress-grants/recipients'))['items']
                    if d['destination_id'] == 'deepseek-official')
        actual = checked(employee.get('/api/admin/network-policy/egress-grants/source', params={
            'source_kind': 'attachment', 'source_id': 'original:' + ref}))['source']
        assert actual['content_hash'] == SHA and actual['source_id'] == 'original:' + ref
        for purpose in ['answer', 'attachment_analysis']:
            body = {'source_kind': 'attachment', 'source_id': actual['source_id'], 'source_version': actual['version'],
                    'content_hash': actual['content_hash'], 'destination_id': dest['destination_id'],
                    'destination_revision': dest['destination_revision'], 'purpose': purpose, 'reason': REASON, 'expires_at': UNTIL}
            proof['grants'].append(checked(employee.post('/api/admin/network-policy/egress-grants', json=body)))
            save()
    finally:
        proof['revocation'] = checked(admin.request('DELETE', f'/api/admin/users/{USER}/roles/{ROLE}', json={
            'expected_role_version': role['version'], 'reason': 'Exact39 grants prepared; remove manager immediately'}))
        save()
    proof['after'] = checked(admin.get(f'/api/admin/users/{USER}/roles'))
    assert 'network.egress_grant.manage' not in proof['after']['capabilities']
    proof['temporary_capability_absent'] = True
    save()
print(json.dumps({'documents': proof['documents'], 'grants': len(proof['grants']), 'expires_at': UNTIL, 'manager_absent': True}))
