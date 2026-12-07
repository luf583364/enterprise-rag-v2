"""Only the approved39 original three turns, with a separate authenticated cancellation watchdog."""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from threading import Event, Thread
from uuid import uuid4
import json
import sys
import time

from dsh_comparison_baseline import login, inspect_result, PROMPTS, REPORT
import dsh_comparison_query as transport
from client import save

STOP = datetime.fromisoformat('2026-11-04T01:42:20+00:00').timestamp()
name = sys.argv[1]
PREPARED = json.loads((REPORT / 'evidence' / ((name if name.endswith(('-variant', '-maintenance')) else 'dsh-comparison-integrated41-1') + '-prepared.json')).read_text(encoding='utf8'))
SESSION = PREPARED['session']['session_id']
ACTOR = '04819050-e0bc-45d5-9f07-5923dfe5ae4e'
name = sys.argv[1]
assert name.endswith(('-1', '-2', '-3', '-variant', '-maintenance'))
assert name in ('dsh-comparison-integrated41-1', 'dsh-comparison-integrated41-2', 'dsh-comparison-integrated41-3', 'dsh-comparison-integrated41-variant', 'dsh-comparison-integrated41-maintenance')
assert not (REPORT / 'evidence' / (name + '.json')).exists()
ledger_path=REPORT/'evidence/dsh-comparison-integrated41-batch-ledger.json'
ledger=json.loads(ledger_path.read_text(encoding='utf8'))
assert ledger['business_started']<4
reservation=REPORT/'evidence'/(name+'-request-reservation.json')
with reservation.open('x',encoding='utf8') as f: json.dump({'name':name,'reserved_at':datetime.now(timezone.utc).isoformat()},f)
ledger['business_started']+=1
ledger['remaining_business_slots']=4-ledger['business_started']
ledger['business_requests'].append({'name':name,'status':'reserved'})
ledger['status']='business_running'
ledger_path.write_text(json.dumps(ledger,indent=2),encoding='utf8')
assert time.time() < STOP - 120, 'Past the final authorized request-start time'
correlation = str(uuid4())
run_id = sha256(json.dumps([ACTOR, SESSION, correlation], ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
transport.uuid4 = lambda: correlation
done = Event()
record = {'session_id': SESSION, 'correlation_id': correlation, 'run_id': run_id,
          'hard_stop_utc': '2026-11-04T01:42:20Z', 'attempts': [], 'late_result_accepted': False}

with closing(login()) as client, closing(login()) as cancel_client:
    current = next(s for s in client.get('/api/sessions').json() if s['session_id'] == SESSION)
    # The run hash is the existing store's documented actor/session/correlation identity.
    assert cancel_client.get('/api/auth/me').json()['user_id']==ACTOR
    assert current['network_binding']['answer_model_entry_id']=='7e30b3fba8364b5e8eee9f87d3858af4'
    assert cancel_client.get('/api/chat/agent-runs/' + run_id, timeout=5).status_code == 404
    save(name + '-watchdog', record)

    def cancel_at_stop():
        if done.wait(max(0, STOP-time.time())):
            return
        record['stop_triggered_at'] = datetime.now(timezone.utc).isoformat()
        for _ in range(3):
            try:
                state = cancel_client.get('/api/chat/agent-runs/' + run_id, timeout=5)
                state.raise_for_status()
                data = state.json()
                assert data['run_id'] == run_id and data['session_id'] == SESSION
                response = cancel_client.post('/api/chat/agent-runs/' + run_id + '/cancel', timeout=10)
                record['attempts'].append({'status': response.status_code, 'at': datetime.now(timezone.utc).isoformat()})
                if response.status_code == 200:
                    assert response.json()['status'] == 'cancelled'
                    record['cancelled'] = True
                    break
                if response.status_code == 409:
                    record['already_completed_race'] = True
                    break
                response.raise_for_status()
            except Exception as exc:
                record['attempts'].append({'error_type': type(exc).__name__})
        save(name + '-watchdog', record)

    watcher = Thread(target=cancel_at_stop, daemon=False)
    watcher.start()
    try:
        result = transport.query(client, name, (PREPARED['source']['prompt'] if name.endswith(('-variant', '-maintenance')) else PROMPTS[int(name[-1])-1]), current, [PREPARED['attachment_ref']] if name.endswith(('-1', '-variant', '-maintenance')) else [])
        finished = time.time()
        record['request_finished_utc'] = datetime.now(timezone.utc).isoformat()
        record['finished_before_stop'] = finished < STOP
        done.set()
        watcher.join()
        save(name + '-watchdog', record)
        assert finished < STOP and not record.get('stop_triggered_at'), 'Late result preserved but not accepted'
        inspect_result(client, name, result, current)
        ledger=json.loads(ledger_path.read_text(encoding='utf8'));ledger['business_requests'][-1].update(status='completed_transport',run_id=run_id);ledger['status']='awaiting_content_review';ledger_path.write_text(json.dumps(ledger,indent=2),encoding='utf8')
    finally:
        # A disconnected/failed SSE does not mean server work stopped: leave the
        # watchdog armed until its authenticated cancellation, unless query ended.
        watcher.join()
        save(name + '-watchdog', record)
