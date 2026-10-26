"""One-request diagnostic; execution awaits explicit approval after auto-review denial.

Delegates all current ASGI policy checks. Do not run as a workaround for denial.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from hashlib import sha256
import json
import logging
import os
import sqlite3
from pathlib import Path
import sys
from threading import Lock
import time
from uuid import uuid4

import httpx
from dotenv import dotenv_values, load_dotenv

ROOT = Path(__file__).resolve().parents[3]
kind = sys.argv[1] if len(sys.argv) == 2 else 'xlsx'
assert kind in {'xlsx', 'docx'}
OUT = ROOT / 'logs' / ('attachment-capture-' + datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ'))
OUT.mkdir(exist_ok=False)
loaded_dir = ROOT / 'artifacts/r2-release/attachment-workflow-20261026-09'
loaded = json.loads((loaded_dir / 'loaded.json').read_text())
# Normal repository configuration; preserve only the documented nonsecret shared override.
# Uvicorn normally loads this for EnvSecretProvider; in-process ASGI has no launcher.
load_dotenv(ROOT / '.env', override=False)
os.environ['FF_V2_MANAGED_INSTRUCTION_SKILLS_V1'] = 'false'
os.chdir(ROOT / 'apps/api')
sys.path.insert(0, str(ROOT / 'apps/api'))

def save(name, value):
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding='utf8')

def announce(**value):
    print(json.dumps(value), flush=True)

from app.main import create_app
from app.application.attachment_semantic_analysis_strategy import AttachmentSemanticAnalysisStrategy
from app.application.claim_verifier_v2 import ClaimVerifierV2
from app.infrastructure.llm.model_access_generator import PublishedModelGenerator

app = create_app(start_background_workers=False)
assert not app.dependency_overrides
logging.getLogger().handlers.clear()
logging.getLogger().addHandler(logging.FileHandler(OUT / 'runtime.log', encoding='utf8'))
manifest = json.loads((loaded_dir / 'target/manifest.json').read_text())
assert isinstance(manifest['files'], dict)
assert all(isinstance(path, str) and isinstance(digest, str)
    for path, digest in manifest['files'].items())
tracked = [
    'apps/api/app/application/attachment_semantic_analysis_strategy.py',
    'apps/api/app/application/attachment_semantic_entailment_verifier.py',
    'apps/api/app/application/attachment_full_text_analysis.py',
    'apps/api/app/infrastructure/llm/model_access_generator.py',
    'apps/api/app/api/network_policy.py',
]
assert all(sha256((ROOT / p).read_bytes()).hexdigest() == manifest['files'][p] for p in tracked)
save('version.json', {'loaded_source_sha256': loaded['source_sha256'], 'loaded_record_pid': loaded['api_pid'],
    'files': {p: {'loaded': manifest['files'].get(p), 'disk': sha256((ROOT / p).read_bytes()).hexdigest()} for p in tracked},
    'asgi_dependency_overrides': 0, 'lifespan_entered': False, 'bound_ports': 0,
    'config_source': 'normal .env configuration; documented InstructionSkills=false process override',
    'comparison': 'fresh diagnostic on sourcee3d2; requires the additional two-request owner authorization; not a prior-response replay',
    'kind': kind})
lock = Lock()
sequence = 0
original_complete = PublishedModelGenerator.complete

def observed_complete(self, request):
    global sequence
    with lock:
        sequence += 1
        number = sequence
    prefix = f'call-{number:03d}'
    save(prefix + '-input.json', {'operation': request.operation, 'prompt': request.prompt,
        'timeout_ms': request.timeout_ms, 'max_output_tokens': request.max_output_tokens,
        'provider': self.provider_id, 'model': self.provider_version})
    started = time.monotonic()
    outcome = 'completed'
    try:
        result = original_complete(self, request)
        save(prefix + '-output.json', {'response': result})
        return result
    except BaseException as exc:
        outcome = type(exc).__name__
        raise
    finally:
        save(prefix + '-metadata.json', {'operation': request.operation, 'outcome': outcome,
            'elapsed_seconds': time.monotonic() - started})

original_propose = AttachmentSemanticAnalysisStrategy.propose_document
def observed_propose(self, analysis_input):
    save('analysis-input.json', analysis_input.model_dump(mode='json'))
    result = original_propose(self, analysis_input)
    save('proposal.json', result.model_dump(mode='json'))
    return result

original_verify = ClaimVerifierV2.verify
def observed_verify(self, *args, **kwargs):
    result = original_verify(self, *args, **kwargs)
    save('verification.json', result.model_dump(mode='json'))
    return result

PublishedModelGenerator.complete = observed_complete
AttachmentSemanticAnalysisStrategy.propose_document = observed_propose
ClaimVerifierV2.verify = observed_verify
announce(phase='imported_disk_code', evidence=str(OUT))

async def main():
    prior_run, expected_ref, expected_sha, prior_request = {
        'xlsx': ('workflow-xlsx-05', 'att_2558d519455b48c5997228648ee2d2b9',
            'ec02452d9dce0685b7dc6a6de745d64df866fc0c9f62ec5729cc416a5ca63780',
            'c54ca972-ba16-4529-b22f-fc6cb8fd0a88'),
        'docx': ('workflow-docx-07', 'att_56cc056b94f043b9b59f1f1155c52049',
            'ec085998b11fcf903f44687aacf5f7670308e70fe34ef455f8dcd5956f396ee3',
            '9d06c723-4a69-4c82-a8cd-f4a8bc1e18c4'),
    }[kind]
    previous = json.loads((ROOT / 'docs/reports/attachment-preauth-20261025' / prior_run / 'result.json').read_text(encoding='utf8'))
    payload = dict(previous['chat'][-1]['payload'])
    session = payload['session_id']
    assert payload['attachment_refs'] == [expected_ref]
    secrets = dotenv_values(ROOT / '.env')
    rules = json.loads(secrets['ATTACHMENT_MODEL_PREAUTH_RULES'])
    matching = [r for r in rules if r['destination_id'] == 'glm-current' and r['destination_revision'] == 1
        and r['approval_ref'] == 'owner-shared-acceptance-20261025' and 'attachment_analysis' in r['purposes']]
    assert len(matching) == 1
    with sqlite3.connect((ROOT / 'data/app.db').as_uri() + '?mode=ro', uri=True) as db:
        source = db.execute('select source_session_id,content_sha256,state from chat_attachment_catalog where attachment_ref=?',
            (payload['attachment_refs'][0],)).fetchone()
        assert source == (session, expected_sha, 'ready')
        prior = db.execute('select count(*) from network_policy_audit where request_id=? and operation=? and outcome=?',
            (prior_request,'attachment_policy','egress_allowed')).fetchone()[0]
        assert prior > 0
    save('authorization-evidence.json', {'source_ref':payload['attachment_refs'][0], 'source_sha256':source[1],
        'prior_request':prior_request, 'prior_allowed_policy_events':prior,
        'existing_rule':matching[0], 'new_destinations':0, 'policy_changes':0,
        'process_environment_read':False, 'credential_storage':False})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
        base_url='http://127.0.0.1:5100', headers={'Origin':'http://127.0.0.1:5173'}, timeout=300) as client:
        login = await client.post('/api/auth/login', json={'username':secrets['SMOKE_USERNAME'], 'password':secrets['SMOKE_PASSWORD']})
        assert login.status_code == 200, f'login_status_{login.status_code}'
        try:
            state = await client.get(f'/api/sessions/{session}/memory-capability')
            assert state.status_code == 200
            state = state.json()
            assert state['turn_state'] == 'ready'
            sessions = await client.get('/api/sessions')
            assert sessions.status_code == 200
            entry = next(s for s in sessions.json() if s['session_id'] == session)
            binding = entry['network_binding']
            payload.update(attachment_analysis_refresh=True,
                client_correlation_id='attachment-diagnostic-' + uuid4().hex,
                expected_session_revision=state['session_revision'],
                expected_network_binding_revision=binding['revision'])
            save('request.json', payload)
            announce(phase='one_request_start', evidence=str(OUT))
            response = await client.post('/api/chat', json=payload)
            save('response.json', {'status':response.status_code, 'body':response.text})
            events = [json.loads(line[6:]) for line in response.text.splitlines()
                if line.startswith('data: ') and line[6:].strip() != '[DONE]']
            save('events.json', events)
            save('summary.json', {'status':response.status_code, 'model_calls':sequence,
                'event_types':[e.get('type') for e in events], 'one_chat_request':True,
                'production_code_modified':False, 'no_background_lifespan':True})
            announce(phase='finished', status=response.status_code, model_calls=sequence, evidence=str(OUT))
        finally:
            # Revoke only this diagnostic login; never revoke another user's sessions.
            try:
                logout = await client.post('/api/auth/logout', json={})
                save('logout.json', {'status':logout.status_code,
                    'session_revocation_confirmed':logout.status_code == 200})
                if logout.status_code != 200:
                    announce(phase='logout_unconfirmed', status=logout.status_code)
            except BaseException as exc:
                save('logout.json', {'session_revocation_confirmed':False,
                    'exception_type':type(exc).__name__})
                announce(phase='logout_unconfirmed', error_type=type(exc).__name__)
            client.cookies.clear()

try:
    asyncio.run(main())
except BaseException as exc:
    save('failure.json', {'type':type(exc).__name__})
    announce(phase='failed', error_type=type(exc).__name__, evidence=str(OUT))
    raise SystemExit(1)
finally:
    PublishedModelGenerator.complete = original_complete
    AttachmentSemanticAnalysisStrategy.propose_document = original_propose
    ClaimVerifierV2.verify = original_verify
