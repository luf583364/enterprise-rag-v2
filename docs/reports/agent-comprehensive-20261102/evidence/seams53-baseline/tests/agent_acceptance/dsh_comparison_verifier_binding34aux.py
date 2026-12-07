"""Prepare a single-purpose isolated binding review; mutation requires explicit mode.

No catalog refresh or unrelated probes. Credentials stay in the existing store.
The apply/rollback modes must only be invoked after the owner's authorization.
"""
from copy import deepcopy
from datetime import UTC, datetime
import argparse
import json

import httpx
from dotenv import dotenv_values
from client import ROOT, save
from dsh_comparison_model import projection, pick

BASE = ROOT / 'tests/dsh_comparison_runtime'
API = '/api/model-access/v1'
RECORD = 'dsh-comparison-integrated34-aux-verifier-pro-review'
REVIEW = ROOT / 'docs/reports/agent-comprehensive-20261102/evidence' / (RECORD + '.json')
OLD_RELEASE = '6b5f2255a75b473eb4c12879793a80de'
FLASH = '1d0dc86f81a945d68b192061378e651e'
PRO = '7e30b3fba8364b5e8eee9f87d3858af4'


def draft_write(snapshot, revision):
    connections = []
    for connection in snapshot['connections']:
        models = []
        for model in snapshot['models']:
            if model['connection_id'] == connection['connection_id']:
                item = pick(model, ['model_entry_id', 'model_id', 'display_name', 'model_kind', 'capabilities',
                                    'reasoning_effort'])
                item['metadata_provenance'] = pick(model['metadata_provenance'], ['source', 'source_ref'])
                models.append(item)
        connections.append({'connection_id': connection['connection_id'],
            'input': pick(connection, ['display_name', 'provider_key', 'adapter_id', 'service_kind',
                                      'base_url', 'destination_id', 'destination_revision', 'logo_asset_id']),
            'credential': {'action': 'retain'}, 'models': models})
    return {'schema_version': 'model-access.v1', 'expected_revision': revision,
        'connections': connections,
        'purpose_bindings': [pick(binding, ['purpose_id', 'network_mode', 'model_entry_id',
                                            'timeout_seconds', 'max_output_tokens'])
                             for binding in snapshot['purpose_bindings']],
        'search_service': pick(snapshot['search_service'], ['connection_id', 'adapter_id', 'timeout_seconds',
            'max_results', 'max_page_bytes', 'max_total_bytes', 'max_pages']) if snapshot['search_service'] else None}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['prepare', 'apply-approved', 'resume-publication-approved', 'rollback-approved'], default='prepare', nargs='?')
    parser.add_argument('--approval-reference')
    parser.add_argument('--approved-required-probes', action='store_true')
    args = parser.parse_args()
    if args.mode != 'prepare' and not args.approval_reference:
        raise SystemExit('Explicit owner authorization reference required; no mutation attempted')
    env = dotenv_values(BASE / 'ws/.env')
    with httpx.Client(base_url='http://127.0.0.1:5128', timeout=120, trust_env=False,
                      headers={'Origin': 'http://127.0.0.1:5198'}) as client:
        client.post('/api/auth/login', json={'username': env['SMOKE_USERNAME'], 'password': env['SMOKE_PASSWORD']}).raise_for_status()

        def call(method, path, body=None):
            response = client.request(method, API + path, json=body)
            if not response.is_success:
                raise RuntimeError(f'{method} {path}: HTTP {response.status_code}; no response secrets printed')
            return response.json()

        state = call('GET', '/state')
        draft = call('GET', '/draft')
        if args.mode == 'prepare':
            if REVIEW.exists():
                raise RuntimeError('Review already exists; preserve it rather than overwrite')
            assert state['active_release_id'] == OLD_RELEASE
            release = call('GET', '/releases/' + OLD_RELEASE)
            before = draft_write(draft, draft['revision'])
            assert before == draft_write(release, draft['revision']), 'Existing draft differs from release; stop'
            after = deepcopy(before)
            targets = [b for b in after['purpose_bindings']
                       if b['network_mode'] == 'connected' and b['purpose_id'] in {'attachment_analysis','conversation_title','query_understanding','workspace_intent','analysis_planning'}]
            assert len(targets) == 5 and all(b['model_entry_id'] == FLASH for b in targets)
            for binding in targets:
                binding['model_entry_id'] = PRO
            models = {m['model_entry_id']: m for m in draft['models']}
            assert models[PRO]['model_id'] == 'deepseek-v4-pro'
            assert models[FLASH]['connection_id'] == models[PRO]['connection_id']
            connection = next(c for c in draft['connections'] if c['connection_id'] == models[PRO]['connection_id'])
            review = {'status': 'prepared_only_owner_authorization_pending', 'created_at': datetime.now(UTC).isoformat(),
                'state_before': state, 'draft_before_safe': projection(draft), 'before_write': before,
                'proposed_write': after, 'expected_draft_revision': draft['revision'],
                'diff': {'purpose_ids': ['attachment_analysis','conversation_title','query_understanding','workspace_intent','analysis_planning'], 'network_mode': 'connected',
                         'old_model_entry_id': FLASH, 'new_model_entry_id': PRO},
                'target': pick(models[PRO], ['model_entry_id', 'model_id', 'revision', 'connection_id', 'capabilities']),
                'connection': pick(connection, ['connection_id', 'revision', 'base_url', 'provider_key', 'adapter_id']),
                'validation_plan': 'Normal draft validate; only target attachment_analysis MODEL_TEST_REQUIRED may trigger one target probe. Any other issue stops without publication.',
                'rollback': {'target_release_id': OLD_RELEASE, 'expected_activation_revision': 'read current state and require the exact newly published release',
                             'draft_restore': 'before_write retained; use current expected_revision and normal PUT after explicit rollback authorization'},
                'executed_mutations': 0, 'probes': 0, 'model_requests': 0}
            save(RECORD, review)
            print(json.dumps({'review': str(REVIEW), 'draft_revision': draft['revision'], 'activation_revision': state['activation_revision'], 'mutations': 0}))
            return

        review = json.loads(REVIEW.read_text(encoding='utf-8'))
        if args.mode == 'rollback-approved':
            applied_path = REVIEW.with_name(RECORD + '-applied.json')
            applied = json.loads(applied_path.read_text(encoding='utf-8'))
            assert state['active_release_id'] == applied['state']['active_release_id'], 'Release drift; stop'
            expected_draft = deepcopy(review['proposed_write'])
            expected_draft['expected_revision'] = draft['revision']
            assert draft_write(draft, draft['revision']) == expected_draft, 'Draft drift; stop rollback'
            result = call('POST', '/rollback', {'schema_version': 'model-access.v1', 'target_release_id': OLD_RELEASE,
                'expected_activation_revision': state['activation_revision'], 'change_reason': args.approval_reference})
            restore = deepcopy(review['before_write'])
            restore['expected_revision'] = draft['revision']
            restored = call('PUT', '/draft', restore)
            save(RECORD + '-rollback', {'state': result['state'], 'release': projection(result['release']),
                                       'restored_draft': projection(restored)})
            print('Rolled back only isolated model release')
            return

        assert state == review['state_before'], 'Activation drift; stop'
        if args.mode == 'resume-publication-approved':
            expected = deepcopy(review['proposed_write']); expected['expected_revision'] = draft['revision']
            assert draft_write(draft, draft['revision']) == expected, 'Saved draft drift; stop'
            updated = draft
        else:
            assert draft_write(draft, draft['revision']) == review['before_write'], 'Draft drift; stop'
            updated = call('PUT', '/draft', review['proposed_write'])
        expected = deepcopy(review['proposed_write']); expected['expected_revision'] = updated['revision']
        assert draft_write(updated, updated['revision']) == expected, 'Unexpected post-save change; stop'
        save(RECORD + '-saved', {'draft': projection(updated), 'approval_reference': args.approval_reference})
        validation = call('POST', '/draft/validate', {'schema_version': 'model-access.v1', 'expected_revision': updated['revision']})
        save(RECORD + ('-validation-resumed' if args.mode == 'resume-publication-approved' else '-validation-before'), validation)
        probes = []
        while validation['issues']:
            target_index = next(i for i, b in enumerate(updated['purpose_bindings'])
                                if (b['purpose_id'], b['network_mode']) == ('attachment_analysis', 'connected'))
            assert all(i['code'] == 'MODEL_TEST_REQUIRED' for i in validation['issues']), 'Non-probe issue; stop'
            if not args.approved_required_probes:
                assert all(i['field_path'] == f'purpose_bindings.{target_index}' for i in validation['issues']), 'Other validation issue; no unrelated probe/publication'
            issue = validation['issues'][0]
            path = issue['field_path']
            if path == 'search_service':
                assert args.approved_required_probes
                connection = next(c for c in updated['connections'] if c['connection_id'] == updated['search_service']['connection_id'])
                body = {'schema_version': 'model-access.v1', 'connection_id': connection['connection_id'],
                        'connection_revision': connection['revision']}
            else:
                parts = path.split('.')
                assert len(parts) == 2 and parts[0] == 'purpose_bindings'
                binding = updated['purpose_bindings'][int(parts[1])]
                model = next(m for m in updated['models'] if m['model_entry_id'] == binding['model_entry_id'])
                connection = next(c for c in updated['connections'] if c['connection_id'] == model['connection_id'])
                body = {'schema_version': 'model-access.v1', 'connection_id': connection['connection_id'],
                    'connection_revision': connection['revision'], 'model_id': model['model_id'], 'purpose_id': binding['purpose_id']}
            assert not any(item['request'] == body for item in probes), 'Do not repeat a probe'
            previous_issue_count = len(validation['issues'])
            probe = call('POST', '/connection-tests', body)
            probes.append({'request': body, 'result': probe, 'previous_issue_count': previous_issue_count})
            save(RECORD + '-required-probes', probes)
            print(json.dumps({'probe': path, 'model': body.get('model_id'), 'status': probe['status']}), flush=True)
            assert probe['status'] == 'passed', 'Probe failed; stop'
            validation = call('POST', '/draft/validate', {'schema_version': 'model-access.v1', 'expected_revision': updated['revision']})
            probes[-1]['remaining_issue_count'] = len(validation['issues'])
            save(RECORD + '-required-probes', probes)
            assert len(validation['issues']) < previous_issue_count, 'No validation progress; stop without repeated probes'
        save(RECORD + '-validation-final', validation)
        assert validation['status'] == 'ready', 'Validation not ready; stop'
        current_draft = call('GET', '/draft')
        assert draft_write(current_draft, current_draft['revision']) == expected, 'Draft changed before publication'
        assert call('GET', '/state') == state, 'Activation changed before publication'
        result = call('POST', '/releases', {'schema_version': 'model-access.v1', 'expected_draft_revision': updated['revision'],
            'expected_activation_revision': state['activation_revision'], 'change_reason': args.approval_reference})
        save(RECORD + '-applied', {'state': result['state'], 'release': projection(result['release']),
                                 'approval_reference': args.approval_reference})
        print(json.dumps({'release_id': result['state']['active_release_id'], 'scope': 'isolated five approved structured purposes only'}))


if __name__ == '__main__':
    main()
