"""Create this comparison's private source and data snapshot once."""
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
from dotenv import dotenv_values, set_key

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'tests/dsh_comparison_runtime'
WS=BASE/'ws'
OLD=ROOT/'tests/agent_comprehensive_runtime/ws'

if __name__=='__main__':
    assert not (WS/'data/app.db').exists()
    WS.mkdir(parents=True,exist_ok=True)
    ignore=shutil.ignore_patterns('node_modules','.venv','__pycache__','.pytest_cache','tests','.dsh-resources','.venv-dsh')
    for name in ['apps/api/app','apps/api/config','apps/api/alembic','apps/web/src','apps/web/public','packages','scripts','docs/api']:
        shutil.copytree(ROOT/name,WS/name,ignore=ignore,dirs_exist_ok=True)
    for sub in ['apps/api','apps/web']:
        for p in (ROOT/sub).iterdir():
            if p.is_file():shutil.copy2(p,WS/sub/p.name)
    for p in (OLD/'data').iterdir():
        if p.is_dir() and p.name!='bounded-chat-runs':
            shutil.copytree(p,WS/'data'/p.name,ignore=ignore)
    with sqlite3.connect((OLD/'data/app.db').as_uri()+'?mode=ro',uri=True) as source:
        with sqlite3.connect(WS/'data/app.db') as target:source.backup(target)
    shutil.copy2(OLD/'.env',WS/'.env')
    for key,value in dotenv_values(WS/'.env').items():
        if value and (OLD.as_posix() in value or str(OLD) in value):
            set_key(WS/'.env',key,value.replace(OLD.as_posix(),WS.as_posix()).replace(str(OLD),str(WS)))
    for key,value in {'API_PORT':'5128','CORS_ORIGINS':'http://127.0.0.1:5198,http://localhost:5198',
                      'DATABASE_URL':'sqlite:///'+(WS/'data/app.db').as_posix()}.items():
        set_key(WS/'.env',key,value)
    manifest=[{'path':str(p.relative_to(WS)),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}
              for p in (WS/'apps/api/app').rglob('*.py')]
    (BASE/'source-manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    launcher=(ROOT/'tests/agent_acceptance/frontend.mjs').read_text(encoding='utf-8')
    launcher=launcher.replace('tests/agent_comprehensive_runtime','tests/dsh_comparison_runtime').replace('5188','5198').replace('5118','5128')
    (ROOT/'tests/agent_acceptance/dsh_comparison_frontend.mjs').write_text(launcher,encoding='utf-8')
    print('Created comparison snapshot:',len(manifest),'Python files')
