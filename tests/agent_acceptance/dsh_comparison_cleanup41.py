"""Revoke only40 exact grants, immediately removing temporary management role."""
from pathlib import Path
from datetime import datetime, timezone
import json
import httpx
from dotenv import dotenv_values

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'tests/dsh_comparison_runtime'
E=ROOT/'docs/reports/agent-comprehensive-20261102/evidence'
OUT=E/'dsh-comparison-integrated41-permission-cleanup.json'
assert not OUT.exists()
USER='04819050-e0bc-45d5-9f07-5923dfe5ae4e'
ROLE='88e6e312-b694-4ec7-a302-3874cca98176'
UNTIL='2026-11-04T01:43:20Z'
assert datetime.now(timezone.utc)<datetime.fromisoformat(UNTIL.replace('Z','+00:00'))
REASON='Owner directed necessary cleanup after41 acceptance; revoke only41 exact original and synthetic grants, no business requests or expiry extension.'
env=dotenv_values(BASE/'ws/.env')
credentials=json.loads((ROOT/'tests/ca27/credentials.json').read_text(encoding='utf8'))
windows=[json.loads((E/(prefix+'-window-renewal.json')).read_text(encoding='utf8')) for prefix in ('dsh-comparison-integrated41','dsh-comparison-integrated41-maintenance-authorized')]
grants=[g for w in windows for g in w['grants']]
allowed_sources={'original:'+json.loads((E/(name+'-prepared.json')).read_text(encoding='utf8'))['attachment_ref'] for name in ('dsh-comparison-integrated41-1','dsh-comparison-integrated41-maintenance')}
proof={'reason':REASON,'revoked_grants':[]}
def save():OUT.write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf8')
def checked(r):r.raise_for_status();return r.json()
opts={'base_url':'http://127.0.0.1:5128','trust_env':False,'timeout':20,'headers':{'Origin':'http://127.0.0.1:5198'}}
with httpx.Client(**opts) as employee,httpx.Client(**opts) as admin:
    checked(employee.post('/api/auth/login',json=credentials))
    assert checked(employee.get('/api/auth/me'))['user_id']==USER
    checked(admin.post('/api/auth/login',json={'username':env['SMOKE_USERNAME'],'password':env['SMOKE_PASSWORD']}))
    proof['before']=checked(admin.get(f'/api/admin/users/{USER}/roles'))
    assert 'network.egress_grant.manage' not in proof['before']['capabilities']
    role=next(r for r in checked(admin.get('/api/admin/roles'))['items'] if r['id']==ROLE)
    caps=checked(admin.get(f'/api/admin/roles/{ROLE}/capabilities'))['capabilities']
    assert [x['key'] for x in caps]==['network.egress_grant.manage']
    proof['assignment']=checked(admin.post(f'/api/admin/users/{USER}/roles',json={'role_id':ROLE,'expected_role_version':role['version'],'valid_until':UNTIL,'reason':REASON}));save()
    try:
        for grant in grants:
            assert grant['purpose'] in ('answer','attachment_analysis') and grant['source_id'] in allowed_sources
            response=checked(employee.patch('/api/admin/network-policy/egress-grants/'+grant['grant_id'],json={'expected_revision':grant['revision'],'status':'REVOKED'}))
            assert response['status']=='REVOKED'
            proof['revoked_grants'].append(response);save()
    finally:
        proof['role_revocation']=checked(admin.request('DELETE',f'/api/admin/users/{USER}/roles/{ROLE}',json={'expected_role_version':role['version'],'reason':'Cleanup finished; remove temporary permission immediately'}));save()
    proof['after']=checked(admin.get(f'/api/admin/users/{USER}/roles'))
    assert 'network.egress_grant.manage' not in proof['after']['capabilities'];proof['temporary_capability_absent']=True;save()
print('All four41 exact grants REVOKED; temporary manager absent.')
