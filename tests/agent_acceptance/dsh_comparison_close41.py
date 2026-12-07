"""Read-only final40 control/history/download proof; no config or permission writes."""
from pathlib import Path
import hashlib,json,sqlite3
import httpx

R=Path(__file__).resolve().parents[2];B=R/'tests/dsh_comparison_runtime';E=R/'docs/reports/agent-comprehensive-20261102/evidence'
ledger=json.loads((E/'dsh-comparison-integrated41-batch-ledger.json').read_text(encoding='utf-8'))
proof={'business_requests':ledger['business_started'],'business_limit':4,'r3_executed':(E/'dsh-comparison-integrated41-3.json').exists(),'probes':0,'publications':0,'downloads':[]}
with sqlite3.connect((B/'ws/data/app.db').as_uri()+'?mode=ro',uri=True) as c:
 rev,draft,state=c.execute('select draft_revision,draft_payload,state_payload from model_access_workspaces').fetchone()
 state=json.loads(state);assert rev==62 and state['activation_revision']==36 and state['active_release_id']=='ee0117a1d5844551a7aec37b25b109d4'
 assert not c.execute('select 1 from user_role_assignments where user_id=? and role_id=?',('04819050-e0bc-45d5-9f07-5923dfe5ae4e','88e6e312-b694-4ec7-a302-3874cca98176')).fetchone()
 grants=[]
 for version in ['34','37','39','40','41','41-variant','41-maintenance','41-maintenance-authorized']:
  for old in json.loads((E/f'dsh-comparison-integrated{version}-window-renewal.json').read_text(encoding='utf8'))['grants']:
   row=c.execute('select grant_id,status,revision,revoked_at from egress_grants where grant_id=?',(old['grant_id'],)).fetchone();assert row[1]=='REVOKED';grants.append(dict(zip(['grant_id','status','revision','revoked_at'],row)))
 proof.update(state=state,draft_revision=rev,draft_sha256=hashlib.sha256(draft.encode()).hexdigest(),temporary_role_absent=True,old_and_current_grants=grants)
with httpx.Client(base_url='http://127.0.0.1:5128',trust_env=False,timeout=20,headers={'Origin':'http://127.0.0.1:5198'}) as c:
 c.post('/api/auth/login',json=json.loads((R/'tests/ca27/credentials.json').read_text(encoding='utf8'))).raise_for_status()
 current=json.loads((E/'dsh-comparison-integrated41-1-prepared.json').read_text(encoding='utf8'));h=c.get('/api/sessions/'+current['session']['session_id']+'/messages');proof['history_status']=h.status_code
 (E/'dsh-comparison-integrated41-final-history.json').write_text(json.dumps({'status':h.status_code,'body':h.json()},ensure_ascii=False,indent=2),encoding='utf8')
 for case in ['19-2','19-3','21-2','21-3','23-2','24-2','26-2','26-3','28-2','32-2','35-2']:
  st=json.loads((E/f'dsh-comparison-integrated{case}-state.json').read_text(encoding='utf8'))
  for a in st['files']:
   d=c.get(a['url']);proof['downloads'].append({'case':case,'status':d.status_code,'hash_matches':d.status_code==200 and hashlib.sha256(d.content).hexdigest()==a['sha256']})
old=json.loads((E/'dsh-comparison-integrated19-artifacts-before-rollback.json').read_text(encoding='utf8'));proof['old19_mtime_unchanged']=all(Path(x['path']).stat().st_mtime_ns==x['mtime_ns'] for x in old)
proof['pending_runs']=[]
for p in (B/'ws/data/bounded-chat-runs').glob('*/state.json'):
 s=json.loads(p.read_text(encoding='utf8'))
 if s['status'] in ['accepted','running','recovering']:proof['pending_runs'].append(s['run_id'])
assert not proof['pending_runs']
(E/'dsh-comparison-integrated41-final-cleanup-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps({'state':state,'draft_revision':rev,'grants_revoked':len(grants),'manager_absent':True,'history':h.status_code,'downloads':len(proof['downloads']),'all_hashes_match':all(x['hash_matches'] for x in proof['downloads'])}))
