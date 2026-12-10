"""Task-local formal client with negotiated verified sections and arrival timing."""
import json
import time
from uuid import uuid4
from client import save, session


def query(client, name, message, current=None, attachment_refs=None, *, delivery_stream_version='delivery-stream.v1'):
    current = current or session(client, name)
    payload = {
        'message': message, 'session_id': current['session_id'], 'history': [], 'stream': True,
        'client_correlation_id': str(uuid4()), 'expected_session_revision': current['message_revision'],
        'workspace_mode': 'auto', 'delivery_preference': 'answer',
        'network_contract_version': 'network-policy.v1', 'answer_method': 'cloud',
        'expected_network_binding_revision': current['network_binding']['revision'],
        'attachment_refs': attachment_refs or [], 'execution_progress_version': 'execution-task-progress.v2',
        'delivery_stream_version': delivery_stream_version, 'verified_section_stream_version': 'verified-section-stream.v1',
    }
    started = time.perf_counter()
    first, events, timings = None, [], []
    with client.stream('POST', '/api/chat', json=payload) as response:
        status = response.status_code
        if status != 200:
            response.read()
            events = [{'type': 'http_error', 'status': status, 'detail': response.text}]
        else:
            for line in response.iter_lines():
                if not line.startswith('data: '):
                    continue
                event = json.loads(line[6:])
                elapsed = time.perf_counter() - started
                events.append(event)
                timings.append(elapsed)
                if first is None and event['type'] in ('answer_delta', 'answer_view', 'table', 'verified_section'):
                    first = elapsed
    result = {'entry': 'POST /api/chat', 'type': 'real model/real API', 'input': payload,
              'seconds': time.perf_counter() - started, 'first_result_seconds': first,
              'first_result_note': 'First answer/table/view/verified section, excluding progress; inspect usefulness separately.',
              'status': status, 'events': events, 'event_timings_seconds': timings}
    save(name, result)
    print(json.dumps({'case': name, 'status': status, 'seconds': result['seconds'],
                     'event_types': list(dict.fromkeys(event['type'] for event in events)),
                     'errors': [event.get('code') for event in events if event['type'] == 'error']}, ensure_ascii=False), flush=True)
    return result
