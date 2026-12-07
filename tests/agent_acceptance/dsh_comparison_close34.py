"""After failed normal rollback, restore draft only and read owner history/downloads."""
import hashlib
import json
from pathlib import Path
import sqlite3
import httpx
from dotenv import dotenv_values
from dsh_comparison_verifier_binding34aux import draft_write

R=Path(__file__).resolve().parents[2];B=R/'tests/dsh_comparison_runtime';E=R/'docs/reports/agent-comprehensive-20261102/evidence'
review=json.loads((E/'dsh-comparison-integrated34-aux-verifier-pro-review.json').read_text(encoding='utf8'))
env=dotenv_values(B/'ws/.env');creds=json.loads((R/'tests/ca27/credentials.json').read_text(encoding='utf8'))
proof={'normal_release_rollback_succeeded':False,'normal_rollback_failure':'MODEL_TEST_REQUIRED: Flash structured synthetic JSON invalid',
       'retry_performed_after_rollback_failure':False,'downloads':[],'histories':[],'business_requests':5,'business_limit':6}
opts={'base_url':'http://127.0.0.1:5128','trust_env':False,'timeout':30,'headers':{'Origin':'http://127.0.0.1:5198'}}
def checked(r):r.raise_for_status();return r.json()
with httpx.Client(**opts) as admin,httpx.Client(**opts) as employee:
 checked(admin.post('/api/auth/login',json={'username':env['SMOKE_USERNAME'],'password':env['SMOKE_PASSWORD']}))
 before=checked(admin.get('/api/model-access/v1/state'));assert before['active_release_id']=='ee0117a1d5844551a7aec37b25b109d4' and before['activation_revision']==36
 draft=checked(admin.get('/api/model-access/v1/draft'));expected=dict(review['proposed_write'],expected_revision=draft['revision'])
 assert draft_write(draft,draft['revision'])==expected
 restore=dict(review['before_write'],expected_revision=draft['revision'])
 restored=checked(admin.put('/api/model-access/v1/draft',json=restore))
 assert draft_write(restored,review['expected_draft_revision'])==review['before_write']
 after=checked(admin.get('/api/model-access/v1/state'));assert after==before
 roles=checked(admin.get('/api/admin/users/04819050-e0bc-45d5-9f07-5923dfe5ae4e/roles'));assert 'network.egress_grant.manage' not in roles['capabilities']
 proof.update(state=after,draft_revision=restored['revision'],draft_semantically_restored=True,temporary_capability_absent=True)
 checked(employee.post('/api/auth/login',json=creds))
 for sid in ['c15fff501e994238a581644587ac0cd3','f5e7bedf323142649697ae3b6760e138']:
  h=employee.get('/api/sessions/'+sid+'/messages');proof['histories'].append({'session_id':sid,'status':h.status_code})
  (E/('dsh-comparison-integrated34-final-history-'+sid+'.json')).write_text(json.dumps({'status':h.status_code,'body':h.json()},ensure_ascii=False,indent=2),encoding='utf8')
 for case in ['19-2','19-3','21-2','21-3','23-2','24-2','26-2','26-3','28-2','32-2','35-2']:
  state=json.loads((E/('dsh-comparison-integrated'+case+'-state.json')).read_text(encoding='utf8'))
  for a in state['files']:
   d=employee.get(a['url']);proof['downloads'].append({'case':case,'status':d.status_code,'hash_matches':d.status_code==200 and hashlib.sha256(d.content).hexdigest()==a['sha256']})
 old=json.loads((E/'dsh-comparison-integrated19-artifacts-before-rollback.json').read_text(encoding='utf8'))
 proof['old19_mtime_unchanged']=all(Path(x['path']).stat().st_mtime_ns==x['mtime_ns'] for x in old)
with sqlite3.connect((B/'ws/data/app.db').as_uri()+'?mode=ro',uri=True) as c:
 proof['grants']=[]
 for old in json.loads((E/'dsh-comparison-integrated34-window-renewal.json').read_text(encoding='utf8'))['grants']:
  row=c.execute('select grant_id,status,revision,revoked_at from egress_grants where grant_id=?',(old['grant_id'],)).fetchone();assert row[1]=='REVOKED'
  proof['grants'].append(dict(zip(['grant_id','status','revision','revoked_at'],row)))
proof['pending_runs']=[]
for p in (B/'ws/data/bounded-chat-runs').glob('*/state.json'):
 s=json.loads(p.read_text(encoding='utf8'))
 if s['status'] in ['accepted','running','recovering']:proof['pending_runs'].append(s['run_id'])
assert not proof['pending_runs']
(E/'dsh-comparison-integrated34-final-cleanup-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps({k:v for k,v in proof.items() if k not in ['downloads','histories','grants']}))
