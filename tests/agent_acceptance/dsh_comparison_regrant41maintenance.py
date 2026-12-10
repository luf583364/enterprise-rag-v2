"""Owner-approved original-file-onlyoriginal-window window; revoke manager immediately."""
from pathlib import Path
from hashlib import sha256
import json
import httpx
from dotenv import dotenv_values

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'tests/dsh_comparison_runtime'
E=ROOT/'docs/reports/agent-comprehensive-20261102/evidence'
OUT=E/'dsh-comparison-integrated41-maintenance-authorized-window-renewal.json'
assert not OUT.exists()
USER='04819050-e0bc-45d5-9f07-5923dfe5ae4e'
ROLE='88e6e312-b694-4ec7-a302-3874cca98176'
REF='att_cfacf213a34c40378de996308797d6c9'
SHA='001f139ae4d1e4521624e8ae26bd18577991afc057c5f5fc221563a19242a2cf'
UNTIL='2026-11-04T01:43:20Z'
REASON='Owner explicitly approved this replacement contract to DeepSeek for answer and attachment_analysis only, original cutoff2026-11-04T01:43:20Z, one independent request, no OCR recipient.'
env=dotenv_values(BASE/'ws/.env')
credentials=json.loads((ROOT/'tests/ca27/credentials.json').read_text())
prepared=json.loads((E/'dsh-comparison-integrated41-maintenance-prepared.json').read_text(encoding='utf8'))
assert sha256(Path(prepared['source']['path']).read_bytes()).hexdigest()==SHA
proof={'approval':REASON,'grants':[]}
def save():OUT.write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf8')
def checked(r):r.raise_for_status();return r.json()
opts={'base_url':'http://127.0.0.1:5128','trust_env':False,'timeout':20,'headers':{'Origin':'http://127.0.0.1:5198'}}
with httpx.Client(**opts) as employee,httpx.Client(**opts) as admin:
    checked(employee.post('/api/auth/login',json=credentials))
    assert checked(employee.get('/api/auth/me'))['user_id']==USER
    content=employee.get(f'/api/chat/attachments/{REF}/content',params={'session_id':prepared['session']['session_id']});content.raise_for_status()
    assert sha256(content.content).hexdigest()==SHA
    proof['source_sha256']=SHA
    checked(admin.post('/api/auth/login',json={'username':env['SMOKE_USERNAME'],'password':env['SMOKE_PASSWORD']}))
    proof['before']=checked(admin.get(f'/api/admin/users/{USER}/roles'))
    assert 'network.egress_grant.manage' not in proof['before']['capabilities']
    role=next(r for r in checked(admin.get('/api/admin/roles'))['items'] if r['id']==ROLE)
    capabilities=checked(admin.get(f'/api/admin/roles/{ROLE}/capabilities'))['capabilities']
    assert [c['key'] for c in capabilities]==['network.egress_grant.manage']
    proof['assignment']=checked(admin.post(f'/api/admin/users/{USER}/roles',json={'role_id':ROLE,'expected_role_version':role['version'],'valid_until':UNTIL,'reason':REASON}));save()
    try:
        source=checked(employee.get('/api/admin/network-policy/egress-grants/source',params={'source_kind':'attachment','source_id':'original:'+REF}))['source']
        assert source['content_hash']==SHA and source['source_id']=='original:'+REF
        old=json.loads((E/'dsh-comparison-integrated41-maintenance-window-renewal.json').read_text(encoding='utf8'))
        for grant in old['grants']:
            assert grant['purpose'] in ('answer','attachment_analysis')
            body={k:grant[k] for k in ['source_kind','source_id','source_version','content_hash','destination_id','destination_revision','purpose']}
            assert body['source_version']==source['version'] and body['destination_id']=='deepseek-official'
            body.update(reason=REASON,expires_at=UNTIL)
            proof['grants'].append(checked(employee.post('/api/admin/network-policy/egress-grants',json=body)));save()
    finally:
        proof['revocation']=checked(admin.request('DELETE',f'/api/admin/users/{USER}/roles/{ROLE}',json={'expected_role_version':role['version'],'reason':'Original-file37 grants created; revoke temporary manager immediately'}));save()
    proof['after']=checked(admin.get(f'/api/admin/users/{USER}/roles'))
    assert 'network.egress_grant.manage' not in proof['after']['capabilities']
    proof['temporary_capability_absent']=True;save()
    assert prepared['attachment_ref'] == REF
print('Two exact original-file grants until08:46:30UTC; manager revoked immediately.')
