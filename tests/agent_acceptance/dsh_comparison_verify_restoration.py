"""Read-only restoration, history and artifact evidence; never changes permissions."""
import sys,json,hashlib,httpx
from pathlib import Path
from dotenv import dotenv_values
from contextlib import closing
version=sys.argv[1];assert version.isdigit()
sys.argv=[sys.argv[0],'dsh-comparison-integrated'+version]
from dsh_comparison_baseline import login
from dsh_comparison_verifier_binding import draft_write
from client import ROOT
p=ROOT/'docs/reports/agent-comprehensive-20261102/evidence';prefix='dsh-comparison-integrated'+version
r=json.loads((p/(prefix+'-verifier-pro-review-rollback.json')).read_text(encoding='utf8'));expected=json.loads((p/(prefix+'-verifier-pro-review.json')).read_text(encoding='utf8'))['before_write'];role=json.loads((p/'dsh-comparison-integrated22-role.json').read_text(encoding='utf8'));env=dotenv_values(ROOT/'tests/dsh_comparison_runtime/ws/.env')
with httpx.Client(base_url='http://127.0.0.1:5128',trust_env=False,timeout=30,headers={'Origin':'http://127.0.0.1:5198'}) as c:
 c.post('/api/auth/login',json={'username':env['SMOKE_USERNAME'],'password':env['SMOKE_PASSWORD']}).raise_for_status()
 roles=c.get(role['rollback']['path'].rsplit('/',1)[0]);roles.raise_for_status()
 d=c.get('/api/model-access/v1/draft');d.raise_for_status()
 rel=c.get('/api/model-access/v1/releases/'+r['state']['active_release_id']);rel.raise_for_status()
 proof={'state':r['state'],'temporary_capability_absent':'network.egress_grant.manage' not in roles.json().get('capabilities',[]),'draft_restored':draft_write(d.json(),expected['expected_revision'])==expected,'release_restored':draft_write(rel.json(),expected['expected_revision'])==expected,'downloads':[]}
with closing(login()) as c:
 s=json.loads((p/'dsh-comparison-integrated22-1-session.json').read_text(encoding='utf8'));h=c.get('/api/sessions/'+s['session_id']+'/messages');proof['history_status']=h.status_code
 (p/(prefix+'-history-after-rollback.json')).write_text(json.dumps({'status':h.status_code,'body':h.json()},ensure_ascii=False,indent=2),encoding='utf8')
 names=['dsh-comparison-integrated19-2','dsh-comparison-integrated19-3','dsh-comparison-integrated21-2','dsh-comparison-integrated21-3','dsh-comparison-integrated23-2','dsh-comparison-integrated24-2','dsh-comparison-integrated26-2','dsh-comparison-integrated26-3']+[prefix+'-'+n for n in ['2','3'] if (p/(prefix+'-'+n+'-state.json')).exists()]
 if int(version)>=33:
  names+=['dsh-comparison-integrated28-2','dsh-comparison-integrated32-2']
 for n in dict.fromkeys(names):
  state=json.loads((p/(n+'-state.json')).read_text(encoding='utf8'))
  for a in state['files']:
   x=c.get(a['url']);proof['downloads'].append({'case':n,'status':x.status_code,'hash_matches':x.status_code==200 and hashlib.sha256(x.content).hexdigest()==a['sha256']})
 old=json.loads((p/'dsh-comparison-integrated19-artifacts-before-rollback.json').read_text(encoding='utf8'));proof['old19_mtime_unchanged']=all(Path(x['path']).stat().st_mtime_ns==x['mtime_ns'] for x in old)
(p/(prefix+'-rollback-proof.json')).write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(proof))
