"""Closed, authorized isolated binding transactions through normal HTTP APIs."""
from copy import deepcopy
from datetime import datetime, timezone
import argparse
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'tests/dsh_comparison_runtime'
WS = BASE / 'ws'
E = ROOT / 'docs/reports/agent-comprehensive-20261102/evidence'
API = '/api/model-access/v1'
PLANS = {
    'seams54': {
        'target': '9a4d2ddaab834be9843d6d4f0d95a5a8',
        'approval': 'call_b8d73d8d5e12441d8f8128ad4cd79f28',
        'model': 'glm-5.1', 'revision': 2, 'destination': 'glm-current',
        'baseline_release': 'a6c3b91516c44d258437fccce5e314cd', 'activation': 38,
        'allowed': {'deepseek-official', 'glm-current', 'so-public-web'},
    },
    'seams55': {
        'target': 'ad8b8cf09139469682098285a3f823bc',
        'approval': 'call_168e1d03ecf5488fbc530e4638da1f15',
        'model': 'kimi-k2.6', 'revision': 3, 'destination': 'moonshot-cn-official',
        'baseline_release': '8410e5176261474cae9be3848069ca46', 'activation': 40,
        'allowed': {'deepseek-official', 'glm-current', 'moonshot-cn-official', 'so-public-web'},
    },
}


def select_batch(batch):
    global BATCH, PLAN, WINDOW, BACKUP, TARGET, APPROVAL, ALLOWED
    PLAN = PLANS[batch]
    BATCH = batch
    WINDOW = E / f'{batch}-authorized-window.json'
    BACKUP = BASE / f'{batch}-draft-backup.json'
    TARGET, APPROVAL, ALLOWED = PLAN['target'], PLAN['approval'], PLAN['allowed']


select_batch('seams54')
sys.path.insert(0, str(ROOT / 'tests/agent_comprehensive_runtime/python-packages'))
sys.path.insert(0, str(WS / 'apps/api'))
from app.application.model_access.model_access_service import _probe_purpose
from dsh_comparison_verifier_binding34aux import draft_write


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def editable_hash(value):
    value = {k: v for k, v in value.items() if k != 'expected_revision'}
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def binding_projection(state, bindings):
    fields = ('purpose_id', 'network_mode', 'timeout_seconds', 'max_output_tokens', 'model_id', 'reasoning_effort')
    return {'active_release_id': state['active_release_id'], 'activation_revision': state['activation_revision'],
        'bindings': [{k: b[k] for k in fields} for b in bindings
                     if b['purpose_id'] in {'answer', 'attachment_analysis'} and b['network_mode'] == 'connected']}


def authority(cleanup=False):
    w = read(WINDOW)
    assert w['authorized'] and APPROVAL in w['approval_reference']
    assert w['status'] == 'authorized_new_window' and w['approved_verifier_model_entry_id'] == TARGET
    assert w['approved_destinations']['original'] == {'answer': 'deepseek-official', 'attachment_analysis': PLAN['destination']}
    assert w['approved_destinations']['synthetic'] == {'attachment_analysis': PLAN['destination']}
    assert datetime.fromisoformat(w['approved_at']) <= datetime.now(timezone.utc) < datetime.fromisoformat(
        w['expires_at'] if cleanup else w['last_new_task_at'])
    assert w['probe_limit'] == 12 and 0 <= w['probe_operations'] <= 12
    return w


def reserve_probes(count, *, cleanup=False):
    w = authority(cleanup)
    assert 0 < count <= 6 and w['probe_operations'] + count <= w['probe_limit']
    w['probe_operations'] += count
    write(WINDOW, w)


def proposed(snapshot, revision):
    value = draft_write(snapshot, revision)
    matches = [b for b in value['purpose_bindings']
               if b['purpose_id'] == 'attachment_analysis' and b['network_mode'] == 'connected']
    assert len(matches) == 1
    model = next(m for m in snapshot['models'] if m['model_entry_id'] == TARGET)
    connection = next(c for c in snapshot['connections'] if c['connection_id'] == model['connection_id'])
    assert model['model_id'] == PLAN['model'] and model['revision'] == PLAN['revision'] and model.get('reasoning_effort') is None
    assert model['capabilities']['structured_output'] is True
    assert connection['destination_id'] == PLAN['destination']
    assert matches[0]['timeout_seconds'] == 60
    assert matches[0]['model_entry_id'] != TARGET
    matches[0]['model_entry_id'] = TARGET
    return value


def probes(snapshot):
    models = {m['model_entry_id']: m for m in snapshot['models']}
    connections = {c['connection_id']: c for c in snapshot['connections']}
    result = {}
    for b in snapshot['purpose_bindings']:
        m = models[b['model_entry_id']]
        c = connections[m['connection_id']]
        assert c['destination_id'] in ALLOWED
        key = (c['connection_id'], m['model_id'], _probe_purpose(b['purpose_id']))
        result.setdefault(key, {'schema_version': 'model-access.v1', 'connection_id': c['connection_id'],
            'connection_revision': c['revision'], 'model_id': m['model_id'], 'purpose_id': b['purpose_id']})
    if snapshot.get('search_service'):
        c = connections[snapshot['search_service']['connection_id']]
        assert c['destination_id'] in ALLOWED
        result[(c['connection_id'], None, None)] = {'schema_version': 'model-access.v1',
            'connection_id': c['connection_id'], 'connection_revision': c['revision']}
    assert len(result) <= 6
    return result


def audit_started():
    with sqlite3.connect((WS / 'data/app.db').as_uri() + '?mode=ro', uri=True) as db:
        return {r[0] for r in db.execute("SELECT audit_id FROM model_access_audit WHERE operation='connection_test' AND outcome='started'")}


def main(mode):
    if mode == 'check':
        with sqlite3.connect((WS / 'data/app.db').as_uri() + '?mode=ro', uri=True) as db:
            state = json.loads(db.execute('SELECT state_payload FROM model_access_workspaces').fetchone()[0])
            snapshot = json.loads(db.execute('SELECT payload FROM model_access_releases WHERE release_id=?',
                (state['active_release_id'],)).fetchone()[0])
        original = draft_write(snapshot, 0)
        after = proposed(snapshot, 0)
        differences = [(b, a) for b, a in zip(original['purpose_bindings'], after['purpose_bindings'], strict=True) if b != a]
        assert len(differences) == 1 and differences[0][0]['purpose_id'] == 'attachment_analysis'
        assert original['connections'] == after['connections'] and original['search_service'] == after['search_service']
        assert state['active_release_id'] == PLAN['baseline_release'] and state['activation_revision'] == PLAN['activation']
        print(json.dumps({'mode': 'offline_check', 'batch': BATCH, 'binding_changes': 1,
            'publish_probe_ceiling': len(probes({**snapshot, 'purpose_bindings': after['purpose_bindings']})),
            'rollback_probe_ceiling': len(probes(snapshot)), 'http_calls': 0}))
        return
    import httpx
    from dotenv import dotenv_values
    authority(mode == 'rollback')
    out = E / (f'{BATCH}-publication.json' if mode == 'publish' else f'{BATCH}-rollback.json')
    assert not out.exists(), 'Preserve existing attempt; no implicit retry'
    proof = {'status': 'started', 'published': False, 'rolled_back': False, 'draft_restored': False,
             'probes': [], 'http_failures': []}
    if BATCH == 'seams55':
        proof['protocol_difference'] = {
            'model': 'kimi-k2.6', 'reasoning_effort': None,
            'effective_thinking': {'type': 'disabled'}, 'temperature': 'omitted_by_existing_moonshot_protocol',
            'comparison_is_pure_single_factor': False,
            'reason': 'Existing Kimi protocol omits temperature as well as changing provider/model; no protocol or published capacity changes.',
        }
    write(out, proof)
    env = dotenv_values(WS / '.env')
    with httpx.Client(base_url='http://127.0.0.1:5128', timeout=120, trust_env=False,
                      headers={'Origin': 'http://127.0.0.1:5198'}) as client:
        client.post('/api/auth/login', json={'username': env['SMOKE_USERNAME'], 'password': env['SMOKE_PASSWORD']}).raise_for_status()

        def call(method, path, body=None, *, timeout=None):
            response = client.request(method, API + path, json=body, **({'timeout': timeout} if timeout else {}))
            if not response.is_success:
                try:
                    detail = response.json().get('detail', {})
                    code = detail.get('code') if isinstance(detail, dict) else None
                except ValueError:
                    code = None
                entry = {'method': method, 'path': path, 'http_status': response.status_code,
                    'code': code if isinstance(code, str) and re.fullmatch('[A-Z][A-Z0-9_]+', code) else None}
                proof['http_failures'].append(entry); write(out, proof)
                raise RuntimeError(f'{method} {path}: HTTP {response.status_code}')
            return response.json()

        state, draft = call('GET', '/state'), call('GET', '/draft')
        if mode == 'publish':
            assert not BACKUP.exists()
            assert state['active_release_id'] == PLAN['baseline_release'] and state['activation_revision'] == PLAN['activation']
            original = draft_write(draft, draft['revision'])
            write(BACKUP, {'original_write': original, 'before_state': state,
                'editable_sha256': editable_hash(original), 'draft_revision': draft['revision']})
            release = call('GET', '/releases/' + state['active_release_id'])
            desired = proposed(release, draft['revision'])
            proof.update(before_state=state, before_draft_revision=draft['revision'],
                original_draft_editable_sha256=editable_hash(original), rollback_probe_ceiling=len(probes(release)))
        else:
            publication = read(E / f'{BATCH}-publication.json')
            saved = read(BACKUP)
            assert publication['published'] and state == publication['state']
            original = saved['original_write']
            assert editable_hash(draft_write(draft, draft['revision'])) == saved['editable_sha256'], 'Unpublished draft drift'
            release = call('GET', '/releases/' + saved['before_state']['active_release_id'])
            desired = draft_write(draft, draft['revision'])
        write(out, proof)
        updated = None
        try:
            if mode == 'publish':
                authority()
                updated = call('PUT', '/draft', desired)
                expected = {**desired, 'expected_revision': updated['revision']}
                assert draft_write(updated, updated['revision']) == expected
                plan = probes(updated)
                validation = call('POST', '/draft/validate', {'schema_version': 'model-access.v1', 'expected_revision': updated['revision']})
                attempted = set()
                while validation['issues']:
                    proof['validation'] = validation; write(out, proof)
                    assert all(i['code'] == 'MODEL_TEST_REQUIRED' for i in validation['issues']), 'Non-probe validation failure'
                    field = validation['issues'][0]['field_path']
                    if field == 'search_service':
                        key = (updated['search_service']['connection_id'], None, None)
                    else:
                        parts = field.split('.'); assert len(parts) == 2 and parts[0] == 'purpose_bindings'
                        binding = updated['purpose_bindings'][int(parts[1])]
                        model = next(m for m in updated['models'] if m['model_entry_id'] == binding['model_entry_id'])
                        key = (model['connection_id'], model['model_id'], _probe_purpose(binding['purpose_id']))
                    assert key not in attempted and key in plan and len(attempted) < 6
                    attempted.add(key); reserve_probes(1)
                    entry = {'request': plan[key], 'status': 'attempt_started'}
                    proof['probes'].append(entry); write(out, proof)
                    result = call('POST', '/connection-tests', plan[key])
                    entry.update(status=result['status'], result={k: result.get(k) for k in
                        ['test_id', 'status', 'model_id', 'purpose_id', 'latency_ms', 'error_code', 'checked_at', 'expires_at']})
                    write(out, proof)
                    assert result['status'] == 'passed', 'Probe failed; no retry'
                    previous = len(validation['issues'])
                    validation = call('POST', '/draft/validate', {'schema_version': 'model-access.v1', 'expected_revision': updated['revision']})
                    assert len(validation['issues']) < previous, 'No gate progress'
                assert validation['status'] == 'ready' and call('GET', '/state') == state
                assert draft_write(call('GET', '/draft'), updated['revision']) == expected
                authority()
                result = call('POST', '/releases', {'schema_version': 'model-access.v1',
                    'expected_draft_revision': updated['revision'], 'expected_activation_revision': state['activation_revision'],
                    'change_reason': authority()['approval_reference']})
                proof.update(published=True, status='published_single_attachment_binding', state=result['state'], validation=validation)
                write(out, proof)
                assert draft_write(result['release'], updated['revision']) == expected
                model_map = {m['model_entry_id']: m for m in result['release']['models']}
                bindings = [{**b, 'model_id': model_map[b['model_entry_id']]['model_id'],
                    'reasoning_effort': model_map[b['model_entry_id']].get('reasoning_effort')}
                    for b in result['release']['purpose_bindings']]
                write(E / f'{BATCH}-active-bindings-full.json', {'active_release_id': result['state']['active_release_id'],
                    'activation_revision': result['state']['activation_revision'], 'state': result['state'], 'bindings': bindings})
                write(E / f'{BATCH}-active-bindings.json', binding_projection(result['state'], bindings))
            else:
                plan = probes(release)
                reserve_probes(len(plan), cleanup=True)
                before_audit = audit_started()
                proof['probe_operations_reserved'] = len(plan); write(out, proof)
                try:
                    remaining = (datetime.fromisoformat(authority(True)['expires_at']) - datetime.now(timezone.utc)).total_seconds()
                    result = call('POST', '/rollback', {'schema_version': 'model-access.v1',
                        'target_release_id': saved['before_state']['active_release_id'],
                        'expected_activation_revision': state['activation_revision'],
                        'change_reason': authority(True)['approval_reference']}, timeout=max(1, min(remaining, 420)))
                    assert editable_hash(draft_write(result['release'], 0)) == editable_hash(draft_write(release, 0))
                    proof.update(rolled_back=True, status='rolled_back', state=result['state'])
                finally:
                    proof['actual_probe_operations'] = len(audit_started() - before_audit)
                    assert proof['actual_probe_operations'] <= len(plan)
        except BaseException as exc:
            proof['status'] = 'gate_failed_pending' if mode == 'rollback' or proof['published'] else 'publication_gate_failed'
            proof['error_class'] = type(exc).__name__; write(out, proof)
            raise
        finally:
            current = call('GET', '/draft')
            if updated is not None:
                assert draft_write(current, current['revision']) == {**desired, 'expected_revision': current['revision']}, 'Draft drift: do not overwrite'
                authority(True)
                current = call('PUT', '/draft', {**original, 'expected_revision': current['revision']})
            assert editable_hash(draft_write(current, current['revision'])) == editable_hash(original)
            proof.update(draft_restored=True, restored_draft_revision=current['revision'],
                restored_draft_editable_sha256=editable_hash(draft_write(current, current['revision'])),
                ended_at=datetime.now(timezone.utc).isoformat())
            write(out, proof)
    print(json.dumps({k: proof[k] for k in ['status', 'published', 'rolled_back', 'draft_restored']}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['check', 'publish', 'rollback'], nargs='?', default='check')
    parser.add_argument('--batch', choices=tuple(PLANS), default='seams54')
    args = parser.parse_args()
    select_batch(args.batch)
    main(args.mode)
