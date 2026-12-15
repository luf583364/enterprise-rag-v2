"""Repeat the explicit explanation-only control using its existing test session."""
from contextlib import closing
import json
import sys
from dsh_comparison_baseline import login, inspect_result, query
from client import REPORT


if __name__ == '__main__':
    evidence = REPORT / 'evidence'
    previous = json.loads((evidence / 'dsh-comparison-final-controls-no-execute.json').read_text(encoding='utf-8'))
    name = sys.argv[1] if len(sys.argv) > 1 else 'dsh-comparison-noexecute2'
    assert name.startswith('dsh-comparison-') and '/' not in name and '\\' not in name
    assert not (evidence / (name + '.json')).exists()
    with closing(login()) as client:
        current = next(row for row in client.get('/api/sessions').json()
                       if row['session_id'] == previous['input']['session_id'])
        wire = query(client, name, previous['input']['message'], current)
        inspect_result(client, name, wire, current)
