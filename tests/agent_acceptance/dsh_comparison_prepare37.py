"""Prepare one stopped snapshot update. No HTTP, startup, model or config writes."""
from datetime import datetime, timezone
import hashlib
import importlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

R=Path(__file__).resolve().parents[2]
B=R/'tests/dsh_comparison_runtime';W=B/'ws'
E=R/'docs/reports/agent-comprehensive-20261102/evidence'
REL='apps/api/app/domain/context/resolver.py'
EXPECTED='83de40ed764029ad1844ee3eba11c69f2e4f51f13512aaf52cad072889185942'
OUT=E/'dsh-comparison-integrated37-stopped-proof.json'
assert not OUT.exists()
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):return json.loads(p.read_text(encoding='utf8'))
loaded=read(B/'loaded-modules.json')
assert loaded['pid']==40892
command="if (Get-Process -Id 40892 -ErrorAction SilentlyContinue) { exit 2 } else { Write-Output 'stopped' }"
status=subprocess.run(['powershell','-NoProfile','-NonInteractive','-Command',command],capture_output=True,text=True,check=True)
assert status.stdout.strip()=='stopped'
for m in loaded['modules'].values():assert sha(Path(m['path']))==m['sha256'],m['path']
assert sha(R/REL)==EXPECTED
unchanged={'apps/api/app/application/orchestration/bounded_chat_agent.py':'c764d163f8848c6e95f1881106f682ad14411c041e9a641a65d5e0d8e7fd77b8',
           'apps/api/app/application/analysis/attachment_semantic_entailment_verifier.py':'908ac74da07b65a61fdcf718801fa9166b194ee871e9f663d14cd1378f6b0d8e'}
for rel,h in unchanged.items():assert sha(R/rel)==sha(W/rel)==h

def controls():
 with sqlite3.connect((W/'data/app.db').as_uri()+'?mode=ro',uri=True) as c:
  rev,draft,activation,state=c.execute('select draft_revision,draft_payload,activation_revision,state_payload from model_access_workspaces').fetchone()
  state=json.loads(state);assert rev==62 and activation==36 and state['active_release_id']=='ee0117a1d5844551a7aec37b25b109d4'
  role=c.execute('select count(*) from user_role_assignments where user_id=? and role_id=?',('04819050-e0bc-45d5-9f07-5923dfe5ae4e','88e6e312-b694-4ec7-a302-3874cca98176')).fetchone()[0];assert role==0
  grants=[]
  for old in read(E/'dsh-comparison-integrated34-window-renewal.json')['grants']:
   row=c.execute('select grant_id,status,revision,revoked_at from egress_grants where grant_id=?',(old['grant_id'],)).fetchone();assert row[1]=='REVOKED';grants.append(dict(zip(['grant_id','status','revision','revoked_at'],row)))
 return {'draft_revision':rev,'draft_sha256':hashlib.sha256(draft.encode()).hexdigest(),'state':state,
         'temporary_role_absent':True,'grants':grants,'env_sha256':sha(W/'.env'),'model_wire_sha256':sha(B/'model-wire.jsonl')}

before=controls()
backup=B/'code-rollback/integrated37'/REL
assert not backup.exists();backup.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(W/REL,backup)
manifest={'status':'stopped_snapshot_preparation_only','path':REL,'before_sha256':sha(backup),'approved_sha256':EXPECTED,
          'backup_path':str(backup),'unchanged_root_and_snapshot':unchanged,
          'prior_imported_snapshot_files_verified_unchanged':len(loaded['modules']),
          'rollback':'Restore only this backup to the same relative snapshot path; verify before_sha256. Keep API stopped unless separately authorized. No model/config/permission rollback is performed by copying code.'}
(E/'dsh-comparison-integrated37-source-manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
shutil.copy2(R/REL,W/REL)
sys.dont_write_bytecode=True
sys.path.insert(0,str(R/'tests/agent_comprehensive_runtime/python-packages'))
sys.path.insert(0,str(W/'apps/api'))
module=importlib.import_module('app.domain.context.resolver')
assert Path(module.__file__).resolve()==(W/REL).resolve()
assert sha(Path(module.__file__))==EXPECTED
after=controls();assert after==before
status=subprocess.run(['powershell','-NoProfile','-NonInteractive','-Command',command],capture_output=True,text=True,check=True)
assert status.stdout.strip()=='stopped'
proof={'status':'stopped_offline_import_only_not_runtime_loaded','checked_at':datetime.now(timezone.utc).isoformat(),
       'last_runtime_pid':40892,'process_absent_before_and_after':True,'offline_import_path':module.__file__,
       'offline_import_sha256':EXPECTED,'controls_before':before,'controls_after_identical':True,
       'network_calls':0,'business_requests':0,'probes':0,'publications':0,'role_or_grant_changes':0,
       'service_started':False,'web_and_shared_services':'unchanged',
       'next_business_plan':'Only after explicit new authorization: original file R2/R3 at most once each, reuse35 accepted R1 with explicit target; no new synthetic case. Existing3main/300second limits and new fixed window required.'}
OUT.write_text(json.dumps(proof,indent=2),encoding='utf8')
print(json.dumps({'path':str(OUT),'offline_import_sha256':EXPECTED,'api_stopped':True,'controls_unchanged':True}))
