"""Apply only coordinator-approved deltas and isolated verified-section rollout."""
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
WS = ROOT / 'tests/dsh_comparison_runtime/ws'
files = [
    'apps/api/app/domain/agent_run/attachment_read.py',
    'apps/api/app/domain/agent_run/attachment_analysis_draft.py',
    'apps/api/app/application/orchestration/bounded_chat_agent.py',
    'apps/api/app/application/analysis/attachment_draft_strategy.py',
    'apps/api/app/application/analysis/analysis_output_adapter_v1.py',
    'apps/api/app/application/delivery/delivery_planner_v1.py',
    'apps/api/app/application/delivery/attachment_full_text_delivery.py',
    'apps/web/src/components/ExecutionTaskProgress.vue',
    'apps/web/src/components/MessageBubble.vue',
]
output = ROOT / 'docs/reports/agent-comprehensive-20261102/evidence/dsh-comparison-integrated3-source-manifest.json'
assert not output.exists()
records = []
for relative in files:
    source, target = ROOT / relative, WS / relative
    before = sha256(target.read_bytes()).hexdigest()
    shutil.copyfile(source, target)
    records.append({'path': relative, 'before_sha256': before,
                    'source_sha256': sha256(source.read_bytes()).hexdigest(),
                    'isolated_sha256': sha256(target.read_bytes()).hexdigest()})
key = 'FF_V2_VERIFIED_SECTION_SSE_V1'
env_path = WS / '.env'
before = dotenv_values(env_path)
assert before.get('FF_V2_EXECUTION_PROGRESS_SSE_V1') == 'true'
assert before.get('FF_V2_DELIVERY_VIEW_SSE_V1') == 'true'
comment = '# 本轮独立实例分段正文验收；依赖执行进度与交付视图 SSE，仅发送已授权核验事实；关闭并重启恢复完整交付。'
text = env_path.read_text(encoding='utf-8')
if re.search(r'^' + key + '=', text, re.M):
    text = re.sub(r'^' + key + '=.*$', key + '=true', text, flags=re.M)
else:
    text += '\n' + comment + '\n' + key + '=true\n'
env_path.write_text(text, encoding='utf-8')
shutil.copyfile(ROOT / '.env.example', WS / '.env.example')
assert dotenv_values(WS / '.env.example').get(key) == 'false'
for name, value in [('application.local.yaml', 'true'), ('application.example.yaml', 'false')]:
    path = WS / 'apps/api/config' / name
    lines = path.read_text(encoding='utf-8').splitlines()
    index = next(i for i, line in enumerate(lines) if line.strip().startswith('verified_section_sse_v1:'))
    lines[index] = '  verified_section_sse_v1: ' + value
    if index and lines[index - 1].lstrip().startswith('#'):
        lines[index - 1] = '  ' + comment
    else:
        lines.insert(index, '  ' + comment)
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
output.write_text(json.dumps({'sources': records, 'isolated_rollout': {
    'env': str(env_path), 'switch': key, 'before': before.get(key, 'absent/default false'),
    'after': 'true', 'local_mirror': True, 'example_defaults': False,
    'rollback': 'Set isolated switch/local mirror false and restart owned API only.',
    'shared_environment_changed': False,
}}, indent=2), encoding='utf-8')
print('Synced', len(records), 'files; isolated verified sections enabled, pending restart.')
