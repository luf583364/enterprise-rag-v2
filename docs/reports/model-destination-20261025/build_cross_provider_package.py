"""Freeze current worktree plus a two-file source rollback; does not deploy."""
from pathlib import Path
import hashlib
import importlib.util
import json
import shutil
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location('bundle', ROOT / 'scripts/release/office_maintenance_bundle.py')
bundle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bundle)
out = ROOT / 'artifacts/r2-release/cross-provider-20261025'
baseline = ROOT / 'artifacts/r2-release/model-capabilities-20261025/target-v2'
old = json.loads((baseline / 'manifest.json').read_text(encoding='utf-8'))
image = old['profiles']['target']['office_agent_image']
held = {'FF_V2_MANAGED_INSTRUCTION_SKILLS_V1':'false','FF_V2_ATTACHMENT_MODEL_PREAUTH_V1':'false'}
rollback_files = ['apps/api/app/application/model_access_runtime.py','apps/api/app/application/network_policy_service.py']
record = {'held_disabled_flags':held,'rollback_files':rollback_files,'shared_operations':0,
          'baseline_source_sha256':old['source_sha256']}
for kind in ('target','rollback'):
    destination = out / kind
    manifest = bundle.build(destination, Path(old['runtime_directory']),
        label='cross-provider-selection-' + kind, resources=Path(old['resources_directory']),
        office_images=(image,), target_office_image=image, rollback_office_image=image)
    if kind == 'rollback':
        for name in rollback_files:
            assert bundle.digest(baseline / 'source' / name) == old['files'][name]
            shutil.copy2(baseline / 'source' / name, destination / 'source' / name)
            manifest['files'][name] = old['files'][name]
        manifest['source_sha256'] = hashlib.sha256(json.dumps(manifest['files'], sort_keys=True).encode()).hexdigest()
        manifest['source_is_complete_worktree_projection'] = False
        manifest['rollback_overlay'] = {'baseline_source_sha256':old['source_sha256'],
            'files':{name:old['files'][name] for name in rollback_files},
            'patch_note':'working-tree.patch records pre-overlay target; source manifest binds final rollback bytes'}
    for profile in manifest['profiles'].values():
        profile['overrides'] = held
        profile['profile_sha256'] = bundle.profile_identity(manifest, profile)
    (destination / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    record[kind + '_directory'] = str(destination)
    record[kind + '_source_sha256'] = manifest['source_sha256']
    record[kind + '_manifest_sha256'] = bundle.digest(destination / 'manifest.json')
    if kind == 'target':
        record['changed_since_shared_load'] = [p for p in sorted(set(old['files']) | set(manifest['files']))
            if old['files'].get(p) != manifest['files'].get(p)]
        record['ddl_changes'] = [p for p in record['changed_since_shared_load'] if p.startswith('apps/api/alembic/')]
        assert not record['ddl_changes']
(Path(__file__).parent / 'cross-provider-package.json').write_text(json.dumps(record,indent=2),encoding='utf-8')
print(json.dumps(record,indent=2))
