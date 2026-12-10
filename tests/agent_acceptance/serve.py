"""Launch only the isolated application's normal assembly."""
import os
import sys
from pathlib import Path
from dotenv import load_dotenv
ROOT=Path(__file__).resolve().parents[2]
WS=ROOT/'tests/agent_comprehensive_runtime/ws'
assert (WS/'data/app.db').is_file()
os.chdir(WS)
load_dotenv(WS/'.env',override=True)
os.environ.update(LANGSMITH_TRACING='false',LANGCHAIN_TRACING_V2='false')
sys.path.insert(0,str(WS/'apps/api'))
sys.path.insert(0,str(ROOT/'tests/agent_comprehensive_runtime/python-packages'))
from app.core.config import get_settings
settings=get_settings()
assert settings.database_url=='sqlite:///'+(WS/'data/app.db').as_posix()
assert settings.office_artifact_root.is_relative_to(WS)
from transport_measurements import install as measure
measure(ROOT/'tests/agent_comprehensive_runtime')
if '--fault' in sys.argv:
    from faults import install
    install(ROOT/'tests/agent_comprehensive_runtime',sys.argv[sys.argv.index('--fault')+1])
if '--knowledge-diagnostics' in sys.argv:
    from knowledge_diagnostics import install
    install(ROOT/'tests/agent_comprehensive_runtime')
import uvicorn
from app.main import app
from sync_candidate import FILES
import hashlib,json
snapshot={'pid':os.getpid(),'port':5118,'database':str(WS/'data/app.db'),
          'flag':settings.flags.bounded_chat_agent_v1,'fault_injection':'--fault' in sys.argv,
          'knowledge_diagnostics':'--knowledge-diagnostics' in sys.argv,
          'source_sha256':{name:hashlib.sha256((WS/name).read_bytes()).hexdigest() for name in FILES}}
(ROOT/'docs/reports/agent-comprehensive-20261102/runtime-startup.json').write_text(json.dumps(snapshot,indent=2),encoding='utf-8')
uvicorn.run(app,host='127.0.0.1',port=5118,log_level='warning')
