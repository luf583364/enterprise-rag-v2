"""Restore only34 unpublished draft after the authorized one probe retry failed."""
import json
from pathlib import Path
import httpx
from dotenv import dotenv_values
from dsh_comparison_verifier_binding34 import draft_write

ROOT = Path(__file__).resolve().parents[2]
E = ROOT / 'docs/reports/agent-comprehensive-20261102/evidence'
RECORD = 'dsh-comparison-integrated34-verifier-pro-review'
review = json.loads((E / (RECORD + '.json')).read_text(encoding='utf8'))
env = dotenv_values(ROOT / 'tests/dsh_comparison_runtime/ws/.env')
with httpx.Client(base_url='http://127.0.0.1:5128', trust_env=False, timeout=20,
                  headers={'Origin': 'http://127.0.0.1:5198'}) as c:
    c.post('/api/auth/login', json={'username': env['SMOKE_USERNAME'], 'password': env['SMOKE_PASSWORD']}).raise_for_status()
    def call(method, path, body=None):
        r = c.request(method, path, json=body)
        r.raise_for_status()
        return r.json()
    state = call('GET', '/api/model-access/v1/state')
    assert state == review['state_before'], 'Active state drift; stop'
    current = call('GET', '/api/model-access/v1/draft')
    expected = dict(review['proposed_write'], expected_revision=current['revision'])
    assert draft_write(current, current['revision']) == expected, 'Draft drift; stop'
    restore = dict(review['before_write'], expected_revision=current['revision'])
    restored = call('PUT', '/api/model-access/v1/draft', restore)
    assert draft_write(restored, review['expected_draft_revision']) == review['before_write']
    after = call('GET', '/api/model-access/v1/state')
    assert after == state
    roles = call('GET', '/api/admin/users/04819050-e0bc-45d5-9f07-5923dfe5ae4e/roles')
    assert 'network.egress_grant.manage' not in roles['capabilities']
    proof = {'state': after, 'draft_revision': restored['revision'], 'draft_semantically_restored': True,
             'temporary_capability_absent': True, 'business_requests': 0, 'publication_count': 0,
             'reason': 'Normal gate rejected twice; restore unpublished draft only. No extra probe or model request.'}
    (E / (RECORD + '-unpublished-restored.json')).write_text(json.dumps(proof, indent=2), encoding='utf8')
    print(json.dumps(proof))
