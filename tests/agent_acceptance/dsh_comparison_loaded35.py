"""Load only the approved35 two-file correction; preserve current authorized scope."""
from pathlib import Path
import hashlib
import json
import shutil
import sqlite3
import sys
from datetime import datetime, timezone

R=Path(__file__).resolve().parents[2]
B=R/'tests/dsh_comparison_runtime';W=B/'ws'
E=R/'docs/reports/agent-comprehensive-20261102/evidence'
P='dsh-comparison-integrated35'
T={'apps/api/app/application/orchestration/bounded_chat_agent.py':'9e593852085e3c5722d62c2d86f009d9536a5ea3b69d7cc8d2ac4934fa6aa969',
   'apps/api/app/application/analysis/attachment_semantic_entailment_verifier.py':'908ac74da07b65a61fdcf718801fa9166b194ee871e9f663d14cd1378f6b0d8e'}
def read(p):return json.loads(p.read_text(encoding='utf8'))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(s,x):(E/(P+s)).write_text(json.dumps(x,indent=2),encoding='utf8')
def controls():
 with sqlite3.connect((W/'data/app.db').as_uri()+'?mode=ro',uri=True) as c:
  rev,draft,state=c.execute('select draft_revision,draft_payload,state_payload from model_access_workspaces').fetchone()
  state=json.loads(state);assert state['activation_revision']==36 and state['active_release_id']=='ee0117a1d5844551a7aec37b25b109d4'
  count=c.execute('select count(*) from user_role_assignments where user_id=? and role_id=?',('04819050-e0bc-45d5-9f07-5923dfe5ae4e','88e6e312-b694-4ec7-a302-3874cca98176')).fetchone()[0];assert count==0
  grants=[]
  for old in read(E/'dsh-comparison-integrated34-window-renewal.json')['grants']:
   gid,payload,status,revision=c.execute('select grant_id,payload,status,revision from egress_grants where grant_id=?',(old['grant_id'],)).fetchone();p=json.loads(payload)
   assert status=='ACTIVE' and p['expires_at']=='2026-11-03T06:43:30Z'
   grants.append({'grant_id':gid,'status':status,'revision':revision,'purpose':p['purpose'],'expires_at':p['expires_at']})
 return {'state':state,'draft_revision':rev,'draft_sha256':hashlib.sha256(draft.encode()).hexdigest(),'role_absent':True,'grants':grants,'env_sha256':sha(W/'.env')}
if sys.argv[1]=='prepare':
 assert not (E/(P+'-source-manifest.json')).exists()
 loaded=read(B/'loaded-modules.json')
 for m in loaded['modules'].values():assert sha(Path(m['path']))==m['sha256'],m['path']
 before=controls();files=[]
 for rel,h in T.items():
  assert sha(R/rel)==h
  backup=B/'code-rollback/integrated35'/rel;assert not backup.exists();backup.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(W/rel,backup)
  files.append({'path':rel,'before_sha256':sha(backup),'approved_sha256':h,'backup_path':str(backup)})
 save('-source-manifest.json',{'before':before,'prior_pid':loaded['pid'],'files':files})
 for rel in T:shutil.copy2(R/rel,W/rel)
 print('35 two files backed up and copied; control state unchanged')
else:
 import httpx
 loaded=read(B/'loaded-modules.json');prior=read(E/(P+'-source-manifest.json'));assert loaded['pid']!=prior['prior_pid']
 modules=[]
 for rel,h in T.items():
  name=rel.removeprefix('apps/api/').removesuffix('.py').replace('/','.');m=loaded['modules'][name]
  assert Path(m['path']).resolve()==(W/rel).resolve() and m['sha256']==sha(W/rel)==sha(R/rel)==h;modules.append(m)
 after=controls();assert after==prior['before']
 health=httpx.get('http://127.0.0.1:5128/health',trust_env=False,timeout=10);health.raise_for_status()
 save('-loaded-proof.json',{'checked_at':datetime.now(timezone.utc).isoformat(),'pid':loaded['pid'],'cwd':loaded['cwd'],'health':health.status_code,'modules':modules,'controls':after,'no_configuration_or_permission_change':True})
 print(json.dumps({'pid':loaded['pid'],'health':health.status_code,'active_revision':36,'role_absent':True,'four_grants_active':True}))
