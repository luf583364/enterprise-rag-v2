"""Isolated downloads-only adapter. Old stored task pins are not rewritten."""
from pathlib import Path
import json
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[5]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT / 'apps/api')]
from app.infrastructure.office_dsh_executor import DshOfficeRuntime, DshOfficeExecutor
from skills_v1_real_agent_probe import main

IMAGE = 'sha256:4a174128ca57b186f0e5d08a22c4d4776fdcfaeb0370e1a162262fdc985fde38'
runtime = DshOfficeRuntime(IMAGE)
manifest = runtime.manifest()
original_operations = DshOfficeRuntime.operations

def candidate_operations(self, version):
    return original_operations(runtime, SimpleNamespace(resource_hashes=manifest['resource_hashes']))

async def forbidden_agent(*args, **kwargs):
    raise RuntimeError('pdf_download_validation_must_not_execute_agent')

if '--downloads-only' not in sys.argv and '--trial-downloads-only' not in sys.argv:
    raise RuntimeError('downloads_only_required')
DshOfficeRuntime.operations = candidate_operations
DshOfficeExecutor.execute = forbidden_agent
try:
    exit_code = main()
    output = Path(sys.argv[sys.argv.index('--output') + 1])
    path = output / 'verification.json'
    if path.exists():
        report = json.loads(path.read_text(encoding='utf-8'))
        report['derived_candidate_override'] = {
            'image': IMAGE, 'resource_hashes': manifest['resource_hashes'],
            'scope': 'isolated_download_validation_only',
            'stored_task_pin_rewritten': False, 'shared_selector_changed': False,
        }
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    raise SystemExit(exit_code)
finally:
    DshOfficeRuntime.operations = original_operations
    runtime.cleanup_derivatives()
