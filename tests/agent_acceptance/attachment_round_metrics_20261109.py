"""Summarize this authorized local experiment; absent provider usage stays unknown."""
from collections import Counter, defaultdict
from pathlib import Path
import hashlib
import json

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'tests/attachment_round_20261109'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def summarize(folder):
    client = read(folder / 'events.json')
    stored = read(BASE / 'ws/data/bounded-chat-runs' / client['run_id'] / 'state.json')
    state = stored.get('state', stored)
    journal = BASE / 'ws/data/bounded-chat-runs' / client['run_id'] / 'events.jsonl'
    events = [json.loads(line) for line in journal.read_text(encoding='utf-8').splitlines()]
    (folder / 'state.json').write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
    (folder / 'server-events.json').write_text(json.dumps(events, ensure_ascii=False, indent=2), encoding='utf-8')
    answer = ''.join(e['content'] for e in events if e['type']=='answer_delta')
    (folder / 'answer.md').write_text(answer, encoding='utf-8')
    wire = [json.loads(line) for line in (folder / 'model-wire.jsonl').read_text(encoding='utf-8').splitlines()]
    calls = state['total_model_measurements']
    assert len(calls) == len(wire), 'Provider and application attempt counts must agree'
    groups = defaultdict(list)
    configurations = []
    for call in calls:
        record = min(wire, key=lambda row: abs(row['started'] - call['started_at']))
        assert abs(record['started'] - call['started_at']) < 1
        req = record['request']
        revision = any(m.get('role')=='tool' and '"status": "revision_required"' in (m.get('content') or '')
                       for m in req['messages'])
        stage = ('revision' if revision else 'main') if call['role']=='main_loop' else (
            'verification' if call['purpose']=='attachment_analysis' else call['purpose'])
        groups[stage].append(call)
        config = {k:req.get(k) for k in ('model','temperature','max_tokens','thinking','reasoning_effort')}
        if config not in configurations: configurations.append(config)
    usage = {}
    for stage, items in {**groups, 'total':calls}.items():
        usage[stage] = {'calls':len(items), 'unknown_usage_calls':sum(not c.get('usage_available') for c in items)}
        for name in ('prompt_tokens','completion_tokens','total_tokens'):
            usage[stage][name] = sum(c[name] for c in items) if all(name in c for c in items) else None
    verified = [(t,e) for t,e in zip(client['timings'],client['events'],strict=True)
                if e['type']=='verified_section' and e['section'].get('finding')]
    views = [e['view_model'] for e in events if e['type']=='answer_view']
    network = state['network_context']
    result = {'sample':read(folder/'sample.json'), 'run_id':client['run_id'],
        'request_id':next(e['request_id'] for e in events if e['type']=='start'),
        'state_status':state['status'], 'error':state.get('error'),
        'delivery_status':state.get('execution_progress',{}).get('status'),
        'view_status':views[-1]['status'] if views else None,
        'first_verified_body_seconds':verified[0][0] if verified else None,
        'stream_seconds':client.get('seconds'),
        'client_events':len(client['events']), 'server_events':len(events),
        'complete_client_journal':client['events']==events,
        'client_done_received':any(e['type']=='done' for e in client['events']),
        'usage':usage, 'provider_settings':configurations,
        'bindings':{k:network[k] for k in ('answer_model_entry_id','model_access_release_id','release_id',
                                        'data_profile_version','source_binding_version')},
        'source_manifest_sha256':hashlib.sha256((folder/'source-manifest.json').read_bytes()).hexdigest(),
        'tool_calls':dict(Counter(c['name'] for c in state['tool_calls'])),
        'archived_observations_per_turn':[c.get('archived_tool_observations',0) for c in state['model_measurements']]}
    (folder/'metrics.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    return result


if __name__=='__main__':
    results = {}
    for label in ('before','after-1-route-lineage-failed','after-2-partial-tail-failed',
                  'after-3-delivery-cutoff-failed','after-4-partial-content','after'):
        folder=BASE/label
        if not (folder/'events.json').exists() or 'seconds' not in read(folder/'events.json'): continue
        results[label]=summarize(folder)
    before=results['before']
    for label,result in results.items():
        assert result['sample']==before['sample'], label
        assert result['bindings']==before['bindings'], label
        assert result['provider_settings']==before['provider_settings'], label
        assert read(BASE/label/'runtime.json')['flags']==read(BASE/'before/runtime.json')['flags'], label
    (BASE/'comparison.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:{f:v[f] for f in ('run_id','usage','first_verified_body_seconds','stream_seconds',
                                        'client_done_received','complete_client_journal','view_status')}
                      for k,v in results.items()},ensure_ascii=False,indent=2))
