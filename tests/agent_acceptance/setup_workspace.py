"""Snapshot current source and existing approved test state without touching shared stores."""
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
from dotenv import dotenv_values, set_key

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'tests/agent_comprehensive_runtime'
WS = BASE / 'ws'
REPORT = ROOT / 'docs/reports/agent-comprehensive-20261102'

def copy_runtime_assets():
    shutil.copy2(ROOT/'apps/api/config/application.local.yaml',WS/'apps/api/config/application.local.yaml')
    manifests=ROOT/'docs/reports/agent-full-acceptance-20261026-run02/evidence'
    assets=[]
    for name in ('frozen-assets.json','analytics-runtime-assets.json','kb-frozen-index-descriptors.json'):
        payload=json.loads((manifests/name).read_text(encoding='utf-8'))
        assets.extend(payload['files'] if isinstance(payload,dict) else payload)
    for item in assets:
        relative=Path(item['path']);assert not relative.is_absolute() and '..' not in relative.parts
        source=ROOT/relative;target=WS/relative
        if not source.is_file():raise FileNotFoundError(relative)
        target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,target)
    print(json.dumps({'copied_runtime_assets':len(assets)}))

def main():
    assert not (WS/'data/app.db').exists(), 'Existing isolated state must not be overwritten'
    old = ROOT / 'tests/ca27/ws'
    names = subprocess.check_output(['git','ls-files','-z'],cwd=ROOT).decode().split('\0')
    names += subprocess.check_output(['git','ls-files','--others','--exclude-standard','-z','apps','packages','scripts'],cwd=ROOT).decode().split('\0')
    manifest=[]
    for name in sorted(set(names)):
        source=ROOT/name
        if not name or not source.is_file() or not (name.startswith(('apps/','packages/','scripts/','docs/api/','.agents/')) or '/' not in name):continue
        if name.startswith('apps/') and not (name.startswith(('apps/api/app/','apps/api/config/','apps/api/alembic/','apps/web/src/','apps/web/public/','apps/web/e2e/')) or len(Path(name).parts)==3):continue
        if any(p in {'.venv','node_modules','__pycache__','.dsh-resources','.venv-dsh','dist'} for p in source.parts):continue
        target=WS/name;target.parent.mkdir(parents=True,exist_ok=True)
        try:shutil.copyfile(source,target)
        except OSError as exc:raise RuntimeError('Snapshot failed: '+name) from exc
        manifest.append({'path':name,'sha256':hashlib.sha256(source.read_bytes()).hexdigest()})
    for child in (old/'data').iterdir():
        if child.is_dir():shutil.copytree(child,WS/'data'/child.name,ignore=shutil.ignore_patterns('__pycache__'))
        elif child.suffix not in ('.db','.sqlite') and not child.name.endswith(('-wal','-shm')):
            (WS/'data').mkdir(exist_ok=True);shutil.copy2(child,WS/'data'/child.name)
    database=WS/'data/app.db';database.parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect((old/'data/app.db').as_uri()+'?mode=ro',uri=True) as source:
        with sqlite3.connect(database) as target:source.backup(target)
    shutil.copy2(ROOT/'.env',WS/'.env')
    overrides={'DATABASE_URL':'sqlite:///'+database.as_posix(),'OBSERVABILITY_LOG_DIR':(WS/'logs/query_log').as_posix(),'RELEASE_MANIFEST_DIR':(WS/'data/releases').as_posix(),'MCP_UPLOAD_ROOT':(WS/'data/raw_documents').as_posix(),'OFFICE_ARTIFACT_ROOT':(WS/'data/office_artifacts').as_posix(),'CORS_ORIGINS':'http://127.0.0.1:5188,http://localhost:5188','API_PORT':'5118'}
    for key,value in dotenv_values(WS/'.env').items():
        if value and (old.as_posix() in value or str(old) in value):overrides[key]=value.replace(old.as_posix(),WS.as_posix()).replace(str(old),str(WS))
    for key,value in overrides.items():set_key(WS/'.env',key,value)
    copy_runtime_assets()
    REPORT.mkdir(parents=True,exist_ok=True)
    (REPORT/'source-baseline.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    (REPORT/'git-baseline.txt').write_bytes(subprocess.check_output(['git','status','--short'],cwd=ROOT))
    print(json.dumps({'source_files':len(manifest),'workspace':str(WS),'database_bytes':database.stat().st_size}))

if __name__=='__main__':main()
