"""Copy only this task's candidate files into its isolated normal source tree."""
import hashlib
import json
from pathlib import Path
import shutil
from dotenv import set_key

ROOT=Path(__file__).resolve().parents[2]
WS=ROOT/'tests/agent_comprehensive_runtime/ws'
FILES=['apps/api/app/api/chat.py','apps/api/app/api/bounded_agent.py','apps/api/app/core/config.py',
       'apps/api/app/main.py','apps/api/app/application/model_access/chat_model_sources.py',
       'apps/api/app/application/orchestration/bounded_chat_agent.py','apps/api/app/application/orchestration/bounded_agent_online.py',
       'apps/api/app/infrastructure/llm/bounded_agent_model.py',
       'apps/api/app/infrastructure/llm/model_access_generator.py',
       'apps/api/app/infrastructure/storage/bounded_agent_runs.py',
       'apps/api/app/domain/agent_run/extracted_table.py','apps/api/pyproject.toml']
FILES.append('apps/api/app/schemas/bounded_agent.py')
FILES += ['apps/api/app/application/query_routing/goal_routing_service.py','apps/api/app/application/query_routing/route_plan_service.py',
          'apps/api/app/application/conversation/chat_service.py','apps/api/app/domain/context/attachment_query_strategy.py']
FILES += ['apps/api/app/domain/context/chat_request_binding.py','apps/api/app/application/conversation/server_memory_service.py']
FILES.append('apps/api/app/domain/context/attachment_analysis.py')
FILES.append('apps/api/app/application/analysis/knowledge_semantic_analysis.py')

if __name__=='__main__':
    import sys
    if '--refresh-runtime' in sys.argv:
        # Preserve concurrent source work while bringing its import dependencies together.
        for source in (ROOT/'apps/api/app').rglob('*.py'):
            relative=source.relative_to(ROOT)
            if 'tests' in relative.parts or '__pycache__' in relative.parts:continue
            target=WS/relative;target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source,target)
    manifest=[]
    for name in FILES:
        source=ROOT/name;target=WS/name;target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(source,target)
        manifest.append({'path':name,'sha256':hashlib.sha256(target.read_bytes()).hexdigest()})
    set_key(WS/'.env','FF_V2_BOUNDED_CHAT_AGENT_V1','true')
    config=WS/'apps/api/config/application.local.yaml'
    text=config.read_text(encoding='utf-8')
    if 'bounded_chat_agent_v1:' not in text:
        text=text.replace('feature_flags:\n','feature_flags:\n  # 本轮隔离候选；依赖原权限与模型控制，关闭回原聊天。\n  bounded_chat_agent_v1: true\n',1)
    config.write_text(text,encoding='utf-8')
    (ROOT/'docs/reports/agent-comprehensive-20261102/candidate-manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print('Copied',len(manifest),'candidate files; isolated flag enabled')
