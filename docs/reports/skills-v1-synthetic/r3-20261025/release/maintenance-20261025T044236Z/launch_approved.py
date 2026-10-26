"""Launch only the owner-approved immutable target from its checked original path."""
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import psutil

ROOT = Path('E:/TraeWorkStation/enterprise-rag-v2')
OUT = Path(__file__).resolve().parent
TARGET = ROOT / 'artifacts/r2-release/target-20261025-r3-v3'
PRIVATE = ROOT / 'artifacts/r2-release/maintenance-20261025T044236Z'
sys.path.insert(0, str(ROOT / 'scripts/release'))
import office_maintenance_bundle as bundle


def prepare():
    manifest = json.loads((TARGET / 'manifest.json').read_text())
    assert bundle.digest(TARGET / 'manifest.json') == 'aa2f2c2c80d9bf0f81d95f554a0969374ff71e86401e93aff70c799804dccb0f'
    assert {p: bundle.digest(ROOT / p) for p in bundle.source_paths(ROOT)} == manifest['files'], 'source drift'
    from dotenv import dotenv_values
    flags = {k: v for k, v in dotenv_values(ROOT / '.env').items() if k.startswith('FF_V2_') and v is not None}
    assert flags == manifest['configuration_whitelist'], 'flag drift'
    projection = bundle.configuration_projection(ROOT / 'apps/api/config/application.local.yaml')
    assert hashlib.sha256(json.dumps(projection, sort_keys=True).encode()).hexdigest() == manifest['application_configuration_sha256']
    assert json.loads((OUT / 'preflight-packages.json').read_text())['gate'] == 'passed'
    assert json.loads((OUT / 'preflight-local-resources.json').read_text())['gate'] == 'passed'
    environment = os.environ.copy()
    # The app reads the approved original .env; do not inherit isolated-test overrides.
    removed = []
    for name in ('PYTHONPATH', 'PYTHONHOME', 'PYTHONPYCACHEPREFIX', 'DATABASE_URL', 'APP_ENV',
                 'PERSISTENCE_BACKEND', 'V2_CONFIG_FILE', 'OFFICE_AGENT_IMAGE'):
        if name in environment:
            removed.append(name)
            environment.pop(name)
    environment.update(manifest['configuration_whitelist'])
    environment.update(V2_CONFIG_FILE=str(ROOT / 'apps/api/config/application.local.yaml'),
                       PYTHONDONTWRITEBYTECODE='1', API_HOST='127.0.0.1', API_PORT='5100',
                       OFFICE_AGENT_IMAGE=manifest['profiles']['target']['office_agent_image'])
    python = str(Path(manifest['runtime_directory']) / 'venv/Scripts/python.exe')
    prefix = PRIVATE / 'empty-pycache'
    command = [python, '-B', '-X', 'pycache_prefix=' + str(prefix), '-m', 'app.main', '--no-reload']
    record = {'prepared_at': datetime.now(UTC).isoformat(), 'source_sha256': manifest['source_sha256'],
              'manifest_sha256': bundle.digest(TARGET / 'manifest.json'),
              'profile_sha256': manifest['profiles']['target']['profile_sha256'],
              'runtime_sha256': manifest['runtime_sha256'], 'resources_sha256': manifest['resources_sha256'],
              'command': command, 'cwd': str(ROOT / 'apps/api'), 'cache_prefix': str(prefix),
              'office_image': environment['OFFICE_AGENT_IMAGE'], 'removed_override_names': removed,
              'environment_secrets': 'read from original controlled references; never serialized',
              'source_files_overwritten': 0}
    return command, environment, record


if __name__ == '__main__':
    assert sys.argv[1:] in [['prepare'], ['start']]
    command, environment, record = prepare()
    if sys.argv[1] == 'prepare':
        # Settings parsing only: no Container, lifespan, database writes, tools or models.
        check = "import json;from app.core.config import get_settings;s=get_settings();print(json.dumps({'database_url':s.database_url,'persistence_backend':s.persistence_backend,'office_artifact_root':str(s.office_artifact_root),'api_host':s.api_host,'api_port':s.api_port,'office_agent_image':s.office_agent_image,'app_env':s.app_env}))"
        result = subprocess.run([command[0], '-B', '-c', check], cwd=record['cwd'], env=environment,
                                capture_output=True, text=True, check=True)
        settings = json.loads(result.stdout)
        assert settings['database_url'] == 'sqlite:///' + (ROOT / 'data/app.db').as_posix()
        assert settings['persistence_backend'] == 'sqlite'
        assert Path(settings['office_artifact_root']).resolve() == ROOT / 'data/office_artifacts'
        assert settings['api_host'] == '127.0.0.1' and settings['api_port'] == 5100
        assert settings['office_agent_image'] == record['office_image']
        record.update(settings=settings, gate='prepared', shared_start=False)
        (OUT / 'launch-prepared.json').write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
    else:
        stop = json.loads((OUT / 'stop-reverified.json').read_text())
        assert stop['gate'] == 'passed', 'old shutdown not proven'
        assert stop['extra_signals'] == 0 and stop['old_api_and_stub_and_shell_exited']
        assert not any(c.laddr and c.laddr.port == 5100 and c.status == psutil.CONN_LISTEN
                       for c in psutil.net_connections(kind='tcp')), '5100 occupied'
        assert not (OUT / 'launch-result.json').exists(), 'no duplicate launch'
        PRIVATE.mkdir(exist_ok=False)
        Path(record['cache_prefix']).mkdir(exist_ok=False)
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = 0
        with (PRIVATE / 'api.stdout.log').open('xb') as stdout, (PRIVATE / 'api.stderr.log').open('xb') as stderr:
            process = subprocess.Popen(command, cwd=record['cwd'], env=environment, stdin=subprocess.DEVNULL,
                                       stdout=stdout, stderr=stderr, creationflags=subprocess.CREATE_NEW_CONSOLE,
                                       startupinfo=startup, close_fds=True)
        record.update(started_at=datetime.now(UTC).isoformat(), launcher_pid=process.pid,
                      launcher_create_time=psutil.Process(process.pid).create_time(),
                      private_stdout=str(PRIVATE / 'api.stdout.log'), private_stderr=str(PRIVATE / 'api.stderr.log'),
                      gate='launched_readiness_pending')
        (OUT / 'launch-result.json').write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(record))
