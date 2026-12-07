"""Check audit links and source drift; annotate only explicitly reviewed symbols."""
import hashlib
import json
from pathlib import Path
import re

root = Path.cwd()
out = root / 'docs/reports/architecture-audit-2026-11-12'
report = out / 'functions/frontend-state-stream.md'
text = report.read_text(encoding='utf-8')
baseline = json.loads((out / 'baseline.json').read_text(encoding='utf-8'))
hashes = {row['path']: row['sha256'] for row in baseline['source_hashes']}
cards = []
for match in re.finditer(r'^### (F-FE-\d+) . (.+)$', text, re.M):
    end = text.find('\n### ', match.end())
    body = text[match.end():end if end >= 0 else len(text)]
    links = re.findall(r'\]\((\.\./\.\./\.\./\.\./[^)]+)\)', body)
    cards.append({'id': match[1], 'symbols': match[2], 'sources': links,
                  'source_evidence': True, 'live_runtime_evidence': False})
assert len(cards) == 25
broken = [link for link in re.findall(r'\]\(([^)]+)\)', text)
          if not link.startswith('http') and not (report.parent / link.split('#')[0]).resolve().exists()]
assert not broken
inventory_path = out / 'evidence/frontend-inventory.json'
inventory = json.loads(inventory_path.read_text(encoding='utf-8'))
checked = []
for row in inventory['source_files']:
    digest = hashlib.sha256((root / row['file']).read_bytes()).hexdigest()
    checked.append({'file': row['file'], 'sha256': digest,
                    'baseline_match': digest == hashes.get(row['file'])})
result = {'baseline_id': baseline['baseline_id'], 'cards': cards,
          'card_count': len(cards), 'frontend_source_count': len(checked),
          'baseline_matches': sum(row['baseline_match'] for row in checked),
          'source_drift': [row for row in checked if not row['baseline_match']],
          'broken_local_links': broken,
          'coverage': {'leaf_routes_registered': 30, 'route_to_component_static_mapped': 30,
                       'page_files': 29, 'deep_primary_dialogue_entry': 1,
                       'template_event_bindings': 951, 'template_bindings_all_understood': False,
                       'live_business_requests': 0, 'pure_parser_cases': 4},
          'notes': ['Cards can group related forwarding and validation functions; 25 cards is not 25 unique symbols.',
                    'BusinessView uses analytics API, not useChatStore; type imports are not runtime calls.',
                    'Shared parser heartbeat mismatch reproduced in isolation; causal connection to a live user failure remains unverified.']}
(out / 'evidence/frontend-review-check.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({key: value for key, value in result.items() if key != 'cards'}, ensure_ascii=False))
