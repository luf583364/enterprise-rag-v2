"""Start only the owned 5128 snapshot and record actually imported modules."""
import hashlib
import importlib
import json
import os
from pathlib import Path
import sys
from dotenv import load_dotenv

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'tests/dsh_comparison_runtime'
WS=BASE/'ws'
os.chdir(WS)
load_dotenv(WS/'.env',override=True)
os.environ.update(LANGSMITH_TRACING='false',LANGCHAIN_TRACING_V2='false')
sys.path.insert(0,str(WS/'apps/api'))
sys.path.insert(0,str(ROOT/'tests/agent_comprehensive_runtime/python-packages'))
from app.core.config import get_settings
settings=get_settings()
assert settings.database_url=='sqlite:///'+(WS/'data/app.db').as_posix()
assert settings.office_artifact_root.is_relative_to(WS)
from transport_measurements import install
install(BASE)
from dsh_comparison_transport import install as observe
observe(BASE)
from app.main import app
probe_path=BASE/'required-module-probe.json'
import_probe=json.loads(probe_path.read_text(encoding='utf-8')) if probe_path.exists() else []
for module_name in import_probe:
    assert module_name.startswith('app.')
    importlib.import_module(module_name)
modules={name:{'path':str(Path(m.__file__).resolve()),'sha256':hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest()}
         for name,m in list(sys.modules.items()) if name.startswith('app.') and getattr(m,'__file__',None) and Path(m.__file__).is_file()}
assert all(Path(v['path']).is_relative_to(WS) for v in modules.values())
(BASE/'loaded-modules.json').write_text(json.dumps({'pid':os.getpid(),'cwd':str(Path.cwd()),'modules':modules,'explicit_import_probe':import_probe,
    'flags':{name:getattr(settings.flags,name) for name in ('verified_section_sse_v1','execution_progress_sse_v1','delivery_view_sse_v1','delivery_incremental_sse_v1','bounded_chat_agent_v1')}},indent=2),encoding='utf-8')
import uvicorn
uvicorn.run(app,host='127.0.0.1',port=5128,log_level='warning')
