"""Collect server state and files for an already completed browser request."""
from contextlib import closing
import json
import sys
from dsh_comparison_baseline import login, inspect_result
from client import REPORT


if __name__ == '__main__':
    name = sys.argv[1]
    assert name.startswith('dsh-comparison-') and '/' not in name and '\\' not in name
    wire = json.loads((REPORT / 'evidence' / (name + '.json')).read_text(encoding='utf-8'))
    with closing(login()) as client:
        current = next(item for item in client.get('/api/sessions').json()
                       if item['session_id'] == wire['input']['session_id'])
        inspect_result(client, name, wire, current)
