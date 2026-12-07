"""Explicit-window acceptance over the existing employee client; no default authority."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
from threading import Event, Thread
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'tests/dsh_comparison_runtime'
EVIDENCE = ROOT / 'docs/reports/agent-comprehensive-20261102/evidence'
ACTOR = '04819050-e0bc-45d5-9f07-5923dfe5ae4e'
ROLE = '88e6e312-b694-4ec7-a302-3874cca98176'
PRO = '7e30b3fba8364b5e8eee9f87d3858af4'
AUTHORIZED_WINDOWS = {
    'dsh-comparison-integrated42': ('2026-11-04T01:54:40Z', '2026-11-04T02:23:40Z', '2026-11-04T02:24:40Z'),
    'dsh-comparison-integrated43': ('2026-11-04T02:50:16Z', '2026-11-04T03:29:16Z', '2026-11-04T03:30:16Z'),
    'dsh-comparison-integrated44': ('2026-11-04T03:39:02Z', '2026-11-04T04:38:02Z', '2026-11-04T04:39:02Z'),
    'dsh-comparison-integrated45': ('2026-11-04T04:27:51Z', '2026-11-04T04:56:51Z', '2026-11-04T04:57:51Z'),
    'dsh-comparison-integrated46': ('2026-11-04T05:31:03Z', '2026-11-04T06:00:03Z', '2026-11-04T06:01:03Z'),
}
FIRST_ANSWER_GATE_PREFIX = 'dsh-comparison-integrated44'
FILE_FLOW_PREFIXES = {'dsh-comparison-integrated45', 'dsh-comparison-integrated46'}
FILE_FLOW_TEXT_PROMPT = (
    '基于刚才筛选后的表格，写一段可以直接发给学习者的执行提醒。'
    '保留表中的训练动作、具体做法和完成标准，区分原文明示做法和补充建议。'
    '不要增加表中没有的人、日期或要求。只给正文，不另出文件。'
)
SOURCES = {
    'original': 'c1b0fa0d50eb30675836b9af975db38a190ad032553da4a034e8f5979f3ff90b',
    'maintenance': '001f139ae4d1e4521624e8ae26bd18577991afc057c5f5fc221563a19242a2cf',
}


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, value, *, exclusive=False):
    with path.open('x' if exclusive else 'w', encoding='utf-8') as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)


@contextmanager
def ledger_lock(prefix):
    path = EVIDENCE/(prefix+'-ledger.lock')
    path.open('x').close()
    try:
        yield
    finally:
        path.unlink()


def config(path, *, live):
    value = read(path)
    if value.get('authorized') is not True or not value.get('approval_record'):
        raise ValueError('No explicit authority for this acceptance window')
    assert re.fullmatch(r'dsh-comparison-[a-z0-9-]+', value['prefix'])
    assert value['actor_id'] == ACTOR and value['model_entry_id'] == PRO
    if value['prefix'] == FIRST_ANSWER_GATE_PREFIX or value['prefix'] in FILE_FLOW_PREFIXES:
        assert value['business_limit'] == 5 and value['per_request_seconds'] is None
        assert value.get('verification_budget') == 'published'
    else:
        assert value['business_limit'] == 4
        assert value['per_request_seconds'] == 300 or (
            value['prefix'] == 'dsh-comparison-integrated43'
            and value['per_request_seconds'] is None
            and value.get('verification_budget') == 'published'
        )
    assert value['destination_id'] == 'deepseek-official'
    assert set(value['sources']) == set(SOURCES)
    for key, digest in SOURCES.items():
        source = value['sources'][key]
        assert source['sha256'] == digest
        if live:
            assert sha256(Path(source['path']).read_bytes()).hexdigest() == digest
    approved, stop, expires = [datetime.fromisoformat(value[key].replace('Z', '+00:00'))
                               for key in ('approved_at_utc', 'hard_stop_utc', 'expires_at_utc')]
    expected_window = AUTHORIZED_WINDOWS[value['prefix']]
    assert (approved, stop, expires) == tuple(datetime.fromisoformat(x.replace('Z', '+00:00')) for x in expected_window)
    assert all(point.tzinfo is not None for point in (approved, stop, expires))
    assert approved < stop < expires
    if live:
        assert approved.timestamp() <= time.time() < stop.timestamp() - 120
        loaded = read(EVIDENCE/(value['prefix']+'-loaded-proof.json'))
        assert type(value['owned_api_pid']) is int and loaded['pid'] == value['owned_api_pid']
        assert Path(loaded['cwd']).resolve() == (BASE/'ws').resolve()
    return value


def checked(response):
    response.raise_for_status()
    return response.json()


@contextmanager
def management(cfg, employee, proof, proof_path):
    import httpx
    from dotenv import dotenv_values
    env = dotenv_values(BASE/'ws/.env')
    with httpx.Client(base_url='http://127.0.0.1:5128', trust_env=False, timeout=30,
                      headers={'Origin': 'http://127.0.0.1:5198'}) as admin:
        checked(admin.post('/api/auth/login', json={'username': env['SMOKE_USERNAME'], 'password': env['SMOKE_PASSWORD']}))
        assert checked(employee.get('/api/auth/me'))['user_id'] == ACTOR
        before = checked(admin.get(f'/api/admin/users/{ACTOR}/roles'))
        assert 'network.egress_grant.manage' not in before['capabilities']
        role = next(x for x in checked(admin.get('/api/admin/roles'))['items'] if x['id'] == ROLE)
        caps = checked(admin.get(f'/api/admin/roles/{ROLE}/capabilities'))['capabilities']
        assert [x['key'] for x in caps] == ['network.egress_grant.manage']
        proof['assignment'] = checked(admin.post(f'/api/admin/users/{ACTOR}/roles', json={
            'role_id': ROLE, 'expected_role_version': role['version'],
            'valid_until': cfg['expires_at_utc'], 'reason': cfg['approval_record']}))
        proof['manager_absent'] = False
        write(proof_path, proof)
        try:
            yield
        finally:
            proof['role_revocation'] = checked(admin.request('DELETE', f'/api/admin/users/{ACTOR}/roles/{ROLE}', json={
                'expected_role_version': role['version'], 'reason': 'Remove temporary acceptance management immediately'}))
            proof['manager_absent'] = 'network.egress_grant.manage' not in checked(admin.get(f'/api/admin/users/{ACTOR}/roles'))['capabilities']
            assert proof['manager_absent']
            write(proof_path, proof)


def upload_document(employee, upload, prefix, key, source):
    available = checked(employee.get('/api/model-access/v1/availability'))
    session = checked(employee.post('/api/sessions', json={'session_type': 'dialogue', 'title': prefix+' '+key,
        'network_preference': {'contract_version': 'network-policy.v1', 'answer_method': 'cloud',
            'expected_availability_revision': available['availability_revision'], 'answer_model_entry_id': PRO}}))
    assert session['network_binding']['answer_model_entry_id'] == PRO and session['message_revision'] == 0
    ref = upload(employee, prefix+'-'+key, Path(source['path']), session)
    data = employee.get('/api/chat/attachments/'+ref+'/content', params={'session_id': session['session_id']})
    data.raise_for_status()
    assert sha256(data.content).hexdigest() == source['sha256']
    return {'session': session, 'attachment_ref': ref, 'source': source}


def grant_documents(cfg, employee, proof, proof_path, keys):
    with management(cfg, employee, proof, proof_path):
        destinations = checked(employee.get('/api/admin/network-policy/egress-grants/recipients'))['items']
        by_purpose = cfg.get('purpose_destinations', {
            purpose: cfg['destination_id'] for purpose in ('answer', 'attachment_analysis')})
        assert set(by_purpose) == {'answer', 'attachment_analysis'}
        recipients = {purpose: next(x for x in destinations if x['destination_id'] == target)
                      for purpose, target in by_purpose.items()}
        for key in keys:
            document = proof['documents'][key]
            ref = document['attachment_ref']
            source = checked(employee.get('/api/admin/network-policy/egress-grants/source',
                params={'source_kind': 'attachment', 'source_id': 'original:'+ref}))['source']
            assert source['source_id'] == 'original:'+ref and source['content_hash'] == document['source']['sha256']
            for purpose in ('answer', 'attachment_analysis'):
                dest = recipients[purpose]
                proof['grants'].append(checked(employee.post('/api/admin/network-policy/egress-grants', json={
                    'source_kind': 'attachment', 'source_id': source['source_id'], 'source_version': source['version'],
                    'content_hash': source['content_hash'], 'destination_id': dest['destination_id'],
                    'destination_revision': dest['destination_revision'], 'purpose': purpose,
                    'reason': cfg['approval_record'], 'expires_at': cfg['expires_at_utc']})))
                write(proof_path, proof)


def window(cfg, login, upload):
    prefix = cfg['prefix']
    ledger_path = EVIDENCE/(prefix+'-batch-ledger.json')
    proof_path = EVIDENCE/(prefix+'-window.json')
    assert not ledger_path.exists() and not proof_path.exists()
    proof = {'approval_record': cfg['approval_record'], 'grants': [], 'documents': {}}
    write(ledger_path, {'business_started': 0, 'business_limit': cfg['business_limit'], 'requests': []}, exclusive=True)
    write(proof_path, proof, exclusive=True)
    with closing(login()) as employee:
        for key, source in cfg['sources'].items():
            proof['documents'][key] = upload_document(employee, upload, prefix, key, source)
            write(proof_path, proof)
        grant_documents(cfg, employee, proof, proof_path, cfg['sources'])


def prepare_recheck(cfg, login, upload):
    prefix = cfg['prefix']
    assert prefix == FIRST_ANSWER_GATE_PREFIX
    proof_path = EVIDENCE/(prefix+'-window.json')
    with ledger_lock(prefix):
        ledger = read(EVIDENCE/(prefix+'-batch-ledger.json'))
        assert ledger['business_limit'] == cfg['business_limit'] and ledger['business_started'] == 1
        first, = ledger['requests']
        assert first['case'] == '1' and first['content_accepted'] is False
        review_path = EVIDENCE/(prefix+'-1-independent-review.json')
        review = read(review_path)
        assert review['case'] == prefix+'-1' and review['assessment'] == 'FAIL_FULL_CONTENT_ACCEPTANCE'
        assert review['run_id'] == first['run_id'] and review['source_sha256'] == SOURCES['original']
        proof = read(proof_path)
        assert 'recheck' not in proof and set(proof['documents']) == {'original', 'maintenance'}
        assert proof.get('manager_absent') and len(proof['grants']) == 4
        state = read(BASE/'ws/data/bounded-chat-runs'/first['run_id']/'state.json')
        assert state['status'] in ('completed', 'failed', 'cancelled') and state['actor_id'] == ACTOR
        assert state['session_id'] == proof['documents']['original']['session']['session_id']
        assert state['correlation_id'] == first['correlation_id']
        old_path = EVIDENCE/(prefix+'-1-loaded-proof.json')
        old = read(old_path); new = read(EVIDENCE/(prefix+'-loaded-proof.json'))
        assert old['pid'] != new['pid'] == cfg['owned_api_pid']
        assert Path(old['cwd']).resolve() == Path(new['cwd']).resolve() == (BASE/'ws').resolve()
        old_modules = {x['module']: x['sha256'] for x in old['modules']}
        new_modules = {x['module']: x for x in new['modules']}
        changes = {}
        for module in ('app.application.analysis.attachment_semantic_entailment_verifier', 'app.application.orchestration.bounded_chat_agent'):
            expected_path = (BASE/'ws/apps/api'/Path(*module.split('.')).with_suffix('.py')).resolve()
            entry = new_modules[module]; after = entry['sha256']
            assert Path(entry['path']).resolve() == expected_path and sha256(expected_path.read_bytes()).hexdigest() == after
            assert old_modules[module] != after
            changes[module] = {'before_sha256': old_modules[module], 'after_sha256': after}
        proof['recheck'] = {'prepared': False, 'old_pid': old['pid'], 'new_pid': new['pid'],
                            'first_review': review_path.name, 'old_loaded_proof': old_path.name, 'changes': changes}
        write(proof_path, proof)
        with closing(login()) as employee:
            key = 'original-recheck'
            document = upload_document(employee, upload, prefix, key, cfg['sources']['original'])
            assert all(document['session']['session_id'] != other['session']['session_id']
                       and document['attachment_ref'] != other['attachment_ref'] for other in proof['documents'].values())
            proof['documents'][key] = document; write(proof_path, proof)
            grant_documents(cfg, employee, proof, proof_path, (key,))
        ref = 'original:'+document['attachment_ref']
        grants = [x for x in proof['grants'] if x['source_id'] == ref]
        assert len(grants) == 2 and {x['purpose'] for x in grants} == {'answer', 'attachment_analysis'}
        assert all(x['status'] == 'ACTIVE' and x['content_hash'] == SOURCES['original'] and x['destination_id'] == cfg['destination_id']
                   and datetime.fromisoformat(x['expires_at']) == datetime.fromisoformat(cfg['expires_at_utc']) for x in grants)
        proof['recheck']['prepared'] = True
        write(proof_path, proof)


def request(cfg, case, login, inspect_result, transport, prompts):
    prefix = cfg['prefix']; name = prefix+'-'+case
    ledger_path = EVIDENCE/(prefix+'-batch-ledger.json')
    with ledger_lock(prefix):
        ledger = read(ledger_path)
        proof = read(EVIDENCE/(prefix+'-window.json'))
        recheck = proof.get('recheck')
        first_case = '1-recheck' if recheck is not None else '1'
        if case == '1-recheck' or recheck is not None:
            assert prefix == FIRST_ANSWER_GATE_PREFIX and recheck is not None and recheck['prepared']
            assert recheck['new_pid'] == cfg['owned_api_pid']
        if case == '4':
            assert cfg.get('acceptance_batch') in {'seams53','seams54','seams55'} or prefix in FILE_FLOW_PREFIXES or prefix in {'dsh-comparison-seams50','dsh-comparison-seams51','dsh-comparison-seams52','dsh-comparison-seams52-recheck'}, 'Fourth turn requires the separate file-flow window'
        required = {'2': {first_case}, '3': {'2'}, '4': {'3'}}.get(case, set())
        if prefix == FIRST_ANSWER_GATE_PREFIX and case not in ('1', '1-recheck'):
            required.add(first_case)
        accepted = {x['case'] for x in ledger['requests'] if x.get('content_accepted') is True}
        assert required <= accepted, 'Dependency not independently accepted'
        assert ledger['business_limit'] == cfg['business_limit']
        assert ledger['business_started'] < cfg['business_limit'] and not any(x['case'] == case for x in ledger['requests'])
        assert not (EVIDENCE/(name+'.json')).exists()
        document_key = 'maintenance' if case == 'maintenance' else 'original-recheck' if recheck else 'original'
        document = proof['documents'][document_key]
        session_id = document['session']['session_id']; correlation = str(uuid4())
        run_id = sha256(json.dumps([ACTOR, session_id, correlation], separators=(',', ':')).encode()).hexdigest()
        reservation = {'case': case, 'run_id': run_id, 'correlation_id': correlation, 'content_accepted': False}
        if cfg.get('diagnostic_only'):
            assert cfg.get('cannot_release') is True
            reservation.update(diagnostic_only=True,cannot_release=True)
        write(EVIDENCE/(name+'-reservation.json'), reservation, exclusive=True)
        ledger['business_started'] += 1; ledger['requests'].append(reservation); write(ledger_path, ledger)
    done = Event(); stop = datetime.fromisoformat(cfg['hard_stop_utc'].replace('Z', '+00:00')).timestamp()
    guard = {'run_id': run_id, 'session_id': session_id, 'hard_stop_utc': cfg['hard_stop_utc'], 'attempts': []}
    with closing(login()) as employee, closing(login()) as cancel_client:
        current = next(x for x in checked(employee.get('/api/sessions')) if x['session_id'] == session_id)
        assert checked(cancel_client.get('/api/auth/me'))['user_id'] == ACTOR
        if cfg.get('acceptance_batch') in {'seams53','seams54','seams55'} or prefix in {'dsh-comparison-seams50','dsh-comparison-seams51','dsh-comparison-seams52','dsh-comparison-seams52-recheck'}:
            assert current['network_binding']['answer_model_entry_id'] in (None, cfg['model_entry_id'])
        else:
            assert current['network_binding']['answer_model_entry_id'] == PRO
        if case == '1-recheck':
            assert current['message_revision'] == 0, 'Recheck requires a fresh conversation'
        assert cancel_client.get('/api/chat/agent-runs/'+run_id).status_code == 404
        def cancel_at_stop():
            if done.wait(max(0, stop-time.time())):
                return
            for _ in range(3):
                try:
                    state = checked(cancel_client.get('/api/chat/agent-runs/'+run_id, timeout=5))
                    assert state['run_id'] == run_id and state['session_id'] == session_id
                    response = cancel_client.post('/api/chat/agent-runs/'+run_id+'/cancel', timeout=10)
                    guard['attempts'].append({'status': response.status_code})
                    if response.status_code in (200, 409):
                        break
                except Exception as error:
                    guard['attempts'].append({'error_type': type(error).__name__})
            write(EVIDENCE/(name+'-watchdog.json'), guard)
        watcher = Thread(target=cancel_at_stop, daemon=False); watcher.start()
        transport.uuid4 = lambda: correlation
        try:
            if cfg['per_request_seconds'] is None:
                import httpx
                # Only the approved egress stop bounds the streaming client now.
                employee.timeout = httpx.Timeout(max(1, stop-time.time()+20), connect=5)
            message = (document['source']['prompt'] if case == 'maintenance' else
                       FILE_FLOW_TEXT_PROMPT if case == '4' else prompts[0 if case == '1-recheck' else int(case)-1])
            stream_options = {'delivery_stream_version': cfg['delivery_stream_version']} if 'delivery_stream_version' in cfg else {}
            result = transport.query(employee, name, message, current,
                [document['attachment_ref']] if case in ('1', '1-recheck', 'maintenance') else [], **stream_options)
            done.set(); watcher.join()
            guard['finished_before_stop'] = time.time() < stop; write(EVIDENCE/(name+'-watchdog.json'), guard)
            assert guard['finished_before_stop'], 'Late result preserved, not accepted'
            inspect_result(employee, name, result, current)
        finally:
            done.set()
            watcher.join()


def cleanup(cfg, login):
    prefix = cfg['prefix']; original = read(EVIDENCE/(prefix+'-window.json'))
    proof = {'revoked_grants': []}; target = EVIDENCE/(prefix+'-cleanup.json')
    assert not target.exists()
    sources = {'original:'+x['attachment_ref'] for x in original['documents'].values()}
    with closing(login()) as employee, management(cfg, employee, proof, target):
        for grant in original['grants']:
            assert grant['source_id'] in sources and grant['purpose'] in ('answer', 'attachment_analysis')
            value = checked(employee.patch('/api/admin/network-policy/egress-grants/'+grant['grant_id'],
                json={'expected_revision': grant['revision'], 'status': 'REVOKED'}, timeout=10))
            assert value['status'] == 'REVOKED'
            proof['revoked_grants'].append(value); write(target, proof)


def stop(cfg):
    proof = read(EVIDENCE/(cfg['prefix']+'-cleanup.json'))
    original = read(EVIDENCE/(cfg['prefix']+'-window.json'))
    assert proof.get('manager_absent')
    assert {x['grant_id'] for x in proof['revoked_grants']} == {x['grant_id'] for x in original['grants']}
    ledger = read(EVIDENCE/(cfg['prefix']+'-batch-ledger.json'))
    for item in ledger['requests']:
        state = read(BASE/'ws/data/bounded-chat-runs'/item['run_id']/'state.json')
        assert state['status'] not in ('accepted', 'running', 'recovering'), 'Cancel the owned pending run before stopping'
    loaded = read(EVIDENCE/(cfg['prefix']+'-loaded-proof.json')); pid = cfg['owned_api_pid']
    assert type(pid) is int and loaded['pid'] == pid and Path(loaded['cwd']).resolve() == (BASE/'ws').resolve()
    script = str(ROOT/'tests/agent_acceptance/dsh_comparison_serve.py').replace("'", "''")
    command = (f"$p=Get-CimInstance Win32_Process -Filter 'ProcessId = {pid}'; "
        f"if(-not $p -or $p.CommandLine -notlike '*{script}*'){{throw 'Process ownership mismatch'}}; "
        f"if((Get-NetTCPConnection -LocalPort 5128 -State Listen).OwningProcess -ne {pid}){{throw 'Port ownership mismatch'}}; "
        f"Stop-Process -Id {pid} -ErrorAction Stop")
    subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', command], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prefix'); parser.add_argument('command', choices=('check', 'window', 'prepare-recheck', 'request', 'cleanup', 'stop'))
    parser.add_argument('--config', type=Path, required=True); parser.add_argument('--case', choices=('1', '1-recheck', '2', '3', '4', 'maintenance'))
    args = parser.parse_args(); cfg = config(args.config, live=args.command in ('window', 'prepare-recheck', 'request'))
    assert args.prefix == cfg['prefix']
    if args.command == 'check':
        print('Explicit configuration valid; no HTTP performed'); return
    # This existing module uses argv[1] only as a diagnostic prefix; no HTTP at import.
    sys.argv = [sys.argv[0], cfg['prefix']]
    from dsh_comparison_baseline import login, inspect_result, PROMPTS
    from client import upload
    import dsh_comparison_query as transport
    if args.command == 'window': window(cfg, login, upload)
    elif args.command == 'prepare-recheck': prepare_recheck(cfg, login, upload)
    elif args.command == 'request':
        assert args.case; request(cfg, args.case, login, inspect_result, transport, PROMPTS)
    elif args.command == 'cleanup': cleanup(cfg, login)
    else: stop(cfg)


if __name__ == '__main__':
    main()
