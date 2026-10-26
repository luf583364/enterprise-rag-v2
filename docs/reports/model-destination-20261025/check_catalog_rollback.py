"""Synthetic stored-catalog compatibility for a frozen model-only rollback."""
import base64
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
root = Path('E:/TraeWorkStation/enterprise-rag-v2')
report = Path(__file__).resolve().parent
package = json.loads((report / 'capability-defaults-load-package.json').read_text())
candidate = Path(sys.argv[1]).resolve()
assert candidate.parent == root / 'artifacts/r2-release/model-capabilities-20261025'
sys.path.insert(0, str(candidate / 'source/apps/api'))
from pydantic import ValidationError
from app.domain.model_access.contracts import CatalogSnapshotV1

data = json.loads((report / 'capability-load-target-rehearsal.json').read_text())['catalog']
try:
    catalog = CatalogSnapshotV1.model_validate(data)
except ValidationError as error:
    assert candidate.name == 'rollback-v2'
    assert all(item['type'] == 'extra_forbidden' for item in error.errors())
    print(json.dumps({'candidate': candidate.name, 'result': 'confirmed_old_contract_rejects_new_cache', 'fields': [list(item['loc']) for item in error.errors()]}))
else:
    assert candidate == Path(package['rollback_directory'])
    from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
    from app.infrastructure.persistence.sqlite_model_access_store import ModelAccessScope, SQLiteModelAccessStore
    from app.infrastructure.model_access_secrets import ModelAccessCipher

    database = candidate.parent / 'catalog-rollback-roundtrip.db'
    assert not database.exists(), 'fresh synthetic database required'
    engine = make_engine('sqlite:///' + database.as_posix())
    init_db(engine)
    store = SQLiteModelAccessStore(make_session_factory(engine), ModelAccessCipher(base64.b64encode(b's' * 32).decode(), 'synthetic'))
    scope = ModelAccessScope('synthetic', 'synthetic')
    store.save_catalog(scope, 'deepseek', 'synthetic-connection:1', data,
                       actor_id='synthetic', request_id='synthetic-cache', trace_id='synthetic-cache')
    loaded = CatalogSnapshotV1.model_validate(store.get_catalog(scope, 'deepseek', 'synthetic-connection:1'))
    assert loaded == catalog
    assert loaded.entries[1].model_kind == 'chat' and loaded.entries[1].metadata.vision is False
    engine.dispose()
    result = {'gate': 'passed', 'rollback_source_sha256': package['rollback_source_sha256'],
              'new_cached_fields_preserved': ['model_kind', 'metadata_source_ref'],
              'sqlite_roundtrip': True, 'provider_calls': 0, 'shared_writes': 0}
    (report / 'capability-load-rollback-cache.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(result))
