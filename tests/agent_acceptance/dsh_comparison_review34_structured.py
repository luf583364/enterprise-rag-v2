"""Read-only local proposal; never calls APIs or changes draft/permissions."""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[2]
WS = ROOT / 'tests/dsh_comparison_runtime/ws'
sys.path.insert(0, str(WS / 'apps/api'))
from app.domain.model_access.catalog import STRUCTURED_PURPOSES, PURPOSE_KINDS
from dsh_comparison_verifier_binding34 import draft_write

with sqlite3.connect((WS / 'data/app.db').as_uri() + '?mode=ro', uri=True) as c:
    revision, raw, state_raw = c.execute('select draft_revision,draft_payload,state_payload from model_access_workspaces').fetchone()
snapshot = json.loads(raw)
state = json.loads(state_raw)
assert revision == 60 and state['activation_revision'] == 35
assert state['active_release_id'] == '6b5f2255a75b473eb4c12879793a80de'
before = draft_write(snapshot, revision)
FLASH = '1d0dc86f81a945d68b192061378e651e'
PRO = '7e30b3fba8364b5e8eee9f87d3858af4'
already_approved = {'attachment_analysis'}
requested = {'conversation_title', 'query_understanding', 'workspace_intent'}
actual = {b['purpose_id'] for b in snapshot['purpose_bindings'] if b['network_mode'] == 'connected'
          and b['model_entry_id'] == FLASH and b['purpose_id'] in STRUCTURED_PURPOSES}
assert actual == requested | already_approved | {'analysis_planning'}
models = {m['model_entry_id']: m for m in snapshot['models']}
assert models[PRO]['model_id'] == 'deepseek-v4-pro'
assert models[PRO]['connection_id'] == models[FLASH]['connection_id']

def proposal(purposes):
    after = deepcopy(before)
    changes = []
    for b in after['purpose_bindings']:
        if b['network_mode'] == 'connected' and b['purpose_id'] in purposes:
            assert b['model_entry_id'] == FLASH
            changes.append({'purpose_id': b['purpose_id'], 'network_mode': b['network_mode'],
                            'before': FLASH, 'after': PRO, 'timeout_seconds': b['timeout_seconds'],
                            'max_output_tokens': b['max_output_tokens']})
            b['model_entry_id'] = PRO
    groups = {}
    for b in after['purpose_bindings']:
        m = models[b['model_entry_id']]
        purpose = 'query_understanding' if b['purpose_id'] in STRUCTURED_PURPOSES else (
            'answer' if PURPOSE_KINDS.get(b['purpose_id'], 'chat') == 'chat' else b['purpose_id'])
        groups.setdefault((m['connection_id'], m['model_id'], purpose), []).append(b['purpose_id'])
    if after['search_service']:
        groups[(after['search_service']['connection_id'], None, None)] = ['search_service']
    return {'before_after_diff': changes, 'after_write_for_review_only': after,
            'normal_required_test_groups': [{'connection_id': k[0], 'model_id': k[1], 'normalized_purpose': k[2],
                                            'covers': v} for k, v in groups.items()]}

result = {'status': 'review_only_not_authorized_or_applied', 'created_at': datetime.now(timezone.utc).isoformat(),
          'state_before': state, 'draft_revision': revision, 'before_write': before,
          'pro_target': {k: models[PRO][k] for k in ['model_entry_id', 'model_id', 'revision', 'connection_id', 'capabilities']},
          'requested_three_plus_preapproved_attachment': proposal(requested | already_approved),
          'necessary_minimum_candidate_requires_extra_approval': proposal(actual),
          'additional_unapproved_purpose': 'analysis_planning',
          'explanation': 'Requested three changes still leave analysis_planning using the same failed Flash structured probe. Four additional bindings plus already-approved attachment_analysis remove that group without changing other bindings.',
          'source_permission_purposes': ['answer', 'attachment_analysis'],
          'source_scope_change': False, 'budgets_change': False, 'connection_or_model_metadata_change': False,
          'mutations': 0, 'probes': 0, 'business_requests': 0,
          'rollback': {'target_release_id': state['active_release_id'], 'original_activation_revision': 35,
                       'draft_semantics': 'Restore before_write using actual current expected_revision; preserve original revision60 as evidence, do not rewind revision.',
                       'risk': 'Normal rollback retests the target snapshot; original Flash structured group remains required and may fail again. Do not bypass or assume restoration success.'},
          'alternative': 'Current active release can remain unchanged, but attachment_analysis would remain Flash, not the requested Pro condition. No approved unchanged-binding route yields Pro verification while bypassing the failed all-draft publication gate.',
          'limits': 'No publication guarantee; normal validate and fresh passed receipts remain required. Valid receipt reuse depends on actual15-minute expiry at execution time.'}
output = ROOT / 'docs/reports/agent-comprehensive-20261102/evidence/dsh-comparison-integrated34-structured-binding-proposal.json'
assert not output.exists()
output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')
print(json.dumps({'file': str(output), 'extra_required_purpose': 'analysis_planning',
                  'candidate_test_groups': len(result['necessary_minimum_candidate_requires_extra_approval']['normal_required_test_groups']), 'mutations': 0}))
