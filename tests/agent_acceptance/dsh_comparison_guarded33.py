"""Only the approved33 R2/R3, with a separate authenticated cancellation watchdog."""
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

STOP = datetime.fromisoformat('2026-11-03T05:45:00+00:00').timestamp()
SESSION = 'c15fff501e994238a581644587ac0cd3'
ACTOR = '04819050-e0bc-45d5-9f07-5923dfe5ae4e'
name = sys.argv[1]
assert name in ('dsh-comparison-integrated33-1', 'dsh-comparison-integrated33-2', 'dsh-comparison-integrated33-3')
assert not (REPORT / 'evidence' / (name + '.json')).exists()
assert time.time() < STOP - 10, 'Insufficient time to start safely'
correlation = str(uuid4())
run_id = sha256(json.dumps([ACTOR, SESSION, correlation], ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
transport.uuid4 = lambda: correlation
done = Event()
record = {'session_id': SESSION, 'correlation_id': correlation, 'run_id': run_id,
          'hard_stop_utc': '2026-11-03T05:45:00Z', 'attempts': [], 'late_result_accepted': False}

with closing(login()) as client, closing(login()) as cancel_client:
    current = next(s for s in client.get('/api/sessions').json() if s['session_id'] == SESSION)
    # The run hash is the existing store's documented actor/session/correlation identity.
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
        result = transport.query(client, name, PROMPTS[int(name[-1])-1], current, ['att_9336fe5fda934037b92138d03fe8c1e2'] if name.endswith('-1') else [])
        finished = time.time()
        record['request_finished_utc'] = datetime.now(timezone.utc).isoformat()
        record['finished_before_stop'] = finished < STOP
        done.set()
        watcher.join()
        save(name + '-watchdog', record)
        assert finished < STOP and not record.get('stop_triggered_at'), 'Late result preserved but not accepted'
        inspect_result(client, name, result, current)
    finally:
        # A disconnected/failed SSE does not mean server work stopped: leave the
        # watchdog armed until its authenticated cancellation, unless query ended.
        watcher.join()
        save(name + '-watchdog', record)
