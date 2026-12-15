"""Aggregate captured real requests without reading credentials or reasoning text."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / 'docs/reports/agent-comprehensive-20261102/evidence'


def summarize(name, rows):
    wire = json.loads((EVIDENCE / (name + '.json')).read_text(encoding='utf-8'))
    state = json.loads((EVIDENCE / (name + '-state.json')).read_text(encoding='utf-8'))
    ids = {event['request_id'] for event in wire['events'] if 'request_id' in event}
    calls = [row for row in rows if row.get('run_id') == state['run_id']
             or row.get('request_id') in ids]
    (EVIDENCE / (name + '-model-wire.json')).write_text(
        json.dumps(calls, ensure_ascii=False, indent=2), encoding='utf-8')
    usage = [row.get('response', {}).get('usage') or {} for row in calls]
    reasoning = [(row.get('completion_tokens_details') or {}).get('reasoning_tokens') for row in usage]
    return {
        'case': name, 'run_id': state['run_id'], 'status': state['status'],
        'request_seconds': wire['seconds'],
        'timing_note': wire.get('timing_note', 'Client request wall time.'),
        'first_answer_event_seconds': wire.get('first_result_seconds'),
        'first_answer_note': wire.get('first_result_note', 'First answer_delta/view/table; inspect content for usefulness. Progress excluded.'),
        'agent_model_calls': state['model_calls'], 'all_captured_model_calls': len(calls),
        'calls_without_run_context': sum(row.get('run_id') is None for row in calls),
        'history_selection_calls': sum(not row['request'].get('tools')
            and row['request'].get('max_tokens') == 128
            and 'needs_history' in str(row['request'].get('messages', [])) for row in calls),
        'tool_enabled_model_calls': sum(bool(row['request'].get('tools')) for row in calls),
        'non_tool_model_calls': sum(not row['request'].get('tools') for row in calls),
        'prompt_tokens': sum(row.get('prompt_tokens', 0) for row in usage),
        'completion_tokens': sum(row.get('completion_tokens', 0) for row in usage),
        'reasoning_token_count': sum(reasoning) if reasoning and all(type(n) is int for n in reasoning) else None,
        'reasoning_usage_records_available': sum(type(n) is int for n in reasoning),
        'total_tokens': sum(row.get('total_tokens', 0) for row in usage),
        'usage_records_available': len([row for row in usage if row]),
        'currency_cost': None, 'currency_cost_note': 'Provider response contains no monetary cost.',
        'tools': [{'name': call['name'], 'outcome': call['outcome']} for call in state['tool_calls']],
        'files': len(state['files']),
        'errors': [event.get('code') for event in wire['events'] if event['type'] == 'error'],
    }


if __name__ == '__main__':
    names = sys.argv[1:]
    assert names and all(name.startswith('dsh-comparison-') and '/' not in name and '\\' not in name for name in names)
    rows = [json.loads(line) for line in (ROOT / 'tests/dsh_comparison_runtime/model-wire.jsonl').read_text(encoding='utf-8').splitlines()]
    for name in names:
        result = summarize(name, rows)
        (EVIDENCE / (name + '-costs.json')).write_text(json.dumps(result, indent=2), encoding='utf-8')
        print(json.dumps(result))
