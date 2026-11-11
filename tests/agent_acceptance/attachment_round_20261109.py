"""Isolated, ordinary-chat comparison; only the synthetic fixture may leave localhost."""
from pathlib import Path
import hashlib
from functools import wraps
import json
import os
import shutil
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'tests/attachment_round_20261109'
WS = BASE / 'ws'


def prepare():
    from dotenv import dotenv_values
    BASE.mkdir(exist_ok=True)
    assert not (WS / '.env').exists(), 'Do not replace an existing comparison'
    ignore = shutil.ignore_patterns('__pycache__', 'tests', '.pytest_cache')
    for name in ('apps/api/app', 'apps/api/config', 'apps/api/alembic', 'packages', 'docs/api'):
        shutil.copytree(ROOT / name, WS / name, ignore=ignore)
    shutil.copy2(ROOT / 'apps/api/alembic.ini', WS / 'apps/api/alembic.ini')
    shutil.copy2(ROOT / '.env', WS / '.env')
    env = dotenv_values(ROOT / '.env')
    source = Path(env.get('DATABASE_URL', 'sqlite:///' + (ROOT / 'data/app.db').as_posix()).removeprefix('sqlite:///')).resolve()
    (WS / 'data').mkdir()
    with sqlite3.connect(source.as_uri() + '?mode=ro', uri=True) as reader:
        with sqlite3.connect(WS / 'data/app.db') as writer:
            reader.backup(writer)
    print('Prepared isolated source/state copy')


def serve(label):
    from dotenv import load_dotenv
    os.chdir(WS)
    load_dotenv(WS / '.env', override=True)
    os.environ.update(DATABASE_URL='sqlite:///' + (WS / 'data/app.db').as_posix(),
        OFFICE_ARTIFACT_ROOT=(WS / 'data/office_artifacts').as_posix(),
        OBSERVABILITY_LOG_DIR=(BASE / label / 'observability').as_posix(),
        CORS_ORIGINS='http://localhost:5173,http://127.0.0.1:5173',
        LANGCHAIN_TRACING_V2='false', LANGSMITH_TRACING='false')
    sys.path.insert(0, str(WS / 'apps/api'))
    output = BASE / label
    output.mkdir(exist_ok=True)
    from dsh_comparison_transport import install
    install(output)
    from app.main import create_app
    from app.core.config import get_settings
    from app.application.analysis.attachment_full_text_analysis import AttachmentFullTextAnalysisCoordinator
    original_analyze = AttachmentFullTextAnalysisCoordinator.analyze

    @wraps(original_analyze)
    def capture_analysis(self, request, *args, **kwargs):
        result = original_analyze(self, request, *args, **kwargs)
        if result.artifact is not None:
            path = output / (result.artifact.analysis_artifact_id + '.json')
            path.write_text(json.dumps({'request': request.model_dump(mode='json'),
                'artifact': result.artifact.model_dump(mode='json')}, ensure_ascii=False, indent=2), encoding='utf-8')
        return result

    AttachmentFullTextAnalysisCoordinator.analyze = capture_analysis
    import uvicorn
    app = create_app(start_background_workers=False)
    manifest = {str(p.relative_to(WS)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (WS / 'apps/api/app').rglob('*.py')}
    (output / 'source-manifest.json').write_text(json.dumps(manifest, indent=2))
    settings = get_settings()
    (output / 'runtime.json').write_text(json.dumps({'pid': os.getpid(), 'cwd': str(WS),
        'flags': settings.flags.model_dump(), 'source_manifest_sha256': hashlib.sha256(
            (output / 'source-manifest.json').read_bytes()).hexdigest()}, indent=2))

    @app.middleware('http')
    async def record_loaded(request, call_next):
        response = await call_next(request)
        loaded = {name: {'file': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
                  for name, module in tuple(sys.modules.items())
                  if name.startswith('app.') and (filename := getattr(module, '__file__', None))
                  and (path := Path(filename)).suffix == '.py'}
        assert all(WS in Path(value['file']).parents for value in loaded.values())
        (output / 'loaded-modules.json').write_text(json.dumps(loaded, indent=2))
        return response

    uvicorn.run(app, host='127.0.0.1', port=5139, lifespan='off', access_log=False)


if __name__ == '__main__':
    if sys.argv[1] == 'prepare':
        prepare()
    else:
        assert sys.argv[1] in {'before', 'after'}
        serve(sys.argv[1])
