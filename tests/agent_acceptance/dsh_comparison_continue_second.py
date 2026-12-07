"""Continue exactly the authorized second turn in an existing baseline session."""
from contextlib import closing
import json
import sys

from dsh_comparison_baseline import PREFIX, PROMPTS, REPORT, inspect_result, login
from client import save
from dsh_comparison_query import query


def main():
    evidence = REPORT / 'evidence'
    source_prefix = sys.argv[sys.argv.index('--reuse-first-prefix') + 1] if '--reuse-first-prefix' in sys.argv else PREFIX
    assert source_prefix.startswith('dsh-comparison-') and '/' not in source_prefix and chr(92) not in source_prefix
    assert (evidence / (source_prefix + '-1.json')).is_file()
    assert not (evidence / (PREFIX + '-2.json')).exists(), 'Do not repeat a captured turn'
    session_path = evidence / (source_prefix + '-session.json')
    if not session_path.exists():
        session_path = evidence / (source_prefix + '-1-session.json')
    selected = json.loads(session_path.read_text(encoding='utf-8'))
    if source_prefix != PREFIX:
        save(PREFIX + '-reused-first-turn', {'source_prefix': source_prefix, 'session_id': selected['session_id'], 'new_first_turn_requested': False})
    with closing(login()) as client:
        current = next(row for row in client.get('/api/sessions').json()
                       if row['session_id'] == selected['session_id'])
        name = PREFIX + '-2'
        wire = query(client, name, PROMPTS[1], current, [])
        inspect_result(client, name, wire, current)
        save(PREFIX + '-session-after-r2', next(row for row in client.get('/api/sessions').json()
                                             if row['session_id'] == selected['session_id']))


if __name__ == '__main__':
    main()
