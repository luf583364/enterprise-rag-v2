"""Synchronize the approved integrated task manifest, preserving other work."""
import ast
from hashlib import sha256
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'tests/dsh_comparison_runtime'
old = ast.parse((Path(__file__).with_name('dsh_comparison_sync.py')).read_text(encoding='utf-8'))
files = next(node.value.func.value.value.splitlines() for node in old.body
             if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'FILES' for t in node.targets))
files += '''apps/api/app/api/bounded_agent.py
apps/api/app/application/orchestration/bounded_agent_progress.py
apps/api/app/application/orchestration/bounded_agent_online.py
apps/api/app/domain/agent_run/attachment_read.py
apps/api/app/domain/agent_run/task_progress_v2.py
apps/api/app/application/delivery/delivery_planner_v1.py
apps/api/app/infrastructure/llm/model_access_generator.py
apps/api/app/infrastructure/llm/bounded_agent_model.py
apps/api/app/domain/observability/model_calls.py
apps/api/app/domain/context/session_store.py
apps/api/app/application/conversation/session_message_service.py
apps/web/src/components/ExecutionTaskProgress.vue'''.splitlines()
files = list(dict.fromkeys(files))
output = ROOT / 'docs/reports/agent-comprehensive-20261102/evidence/dsh-comparison-integrated-source-manifest.json'
assert not output.exists(), 'Preserve previous run manifest.'
assert all((ROOT / name).is_file() for name in files)
records = []
for name in files:
    source, target = ROOT / name, BASE / 'ws' / name
    before = sha256(target.read_bytes()).hexdigest() if target.exists() else None
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    digest = sha256(target.read_bytes()).hexdigest()
    assert digest == sha256(source.read_bytes()).hexdigest()
    records.append({'path': name, 'before_sha256': before, 'source_sha256': digest, 'isolated_sha256': digest})
output.write_text(json.dumps(records, indent=2), encoding='utf-8')
print('Synchronized', len(records), 'approved task files')
