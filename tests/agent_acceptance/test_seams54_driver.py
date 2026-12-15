"""Offline only: batch selection, publication identity and purpose-scoped grants."""
from contextlib import nullcontext
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

import seams53 as driver
import dsh_comparison_acceptance as shared
from coverage48_authorized import approved_verifier_binding
from semantic_focus46_execute import load_repair_suite, load_suite


@pytest.mark.parametrize('batch', ['seams53', 'seams54'])
def test_check_selects_batch_without_loading_authority_or_dispatch(batch):
    with patch.object(driver, 'BATCH', 'seams53'), patch.object(driver.sys, 'argv',
            ['seams53.py', '--batch', batch, 'check']), patch.object(driver, 'authority') as authority:
        driver.main()
        assert driver.BATCH == batch
        authority.assert_not_called()


def test_seams54_business_does_not_inherit_failed_case_diagnostic_permission():
    with patch.object(driver, 'BATCH', 'seams54'), patch.object(driver, 'read',
            return_value={'all_frozen_expectations_met': False}):
        with pytest.raises(AssertionError):
            driver.results_gate({}, {})


def test_seams54_affected_subset_uses_shared_pool_without_changing_frozen_cases():
    fixed, coverage, _ = load_suite(False)
    heldout, _, _ = load_suite(True)
    known = set(fixed) | set(heldout) | {c['id'] for c in coverage['cases']}
    selected = next(iter(fixed))
    manifest = {'acceptance_batch': 'seams54', 'case_ids': [selected], 'supplier_call_limit': 2,
        'candidate_version': 'candidate', 'changed_source_paths': ['affected.py'],
        'first_deviation_evidence_sha256': {'failure.json': 'frozen-hash'},
        'impact_by_case': {key: 'affected' if key == selected else 'unaffected' for key in known}}
    assert load_repair_suite(manifest)[2] == 2
    with pytest.raises(ValueError):
        load_repair_suite({**manifest, 'supplier_call_limit': 20})


def approved():
    change = {'after_model_entry_id': 'glm-entry', 'after_model_revision': 2,
              'model_id': 'glm-5.1', 'reasoning_effort': None, 'timeout_seconds': 60,
              'max_output_tokens': None, 'destination_id': 'glm-current'}
    plan = {'approved_verifier_model_entry_id': 'glm-entry', 'official_api_model': 'glm-5.1',
            'configuration_change': change,
            'purpose_destinations': {'answer': 'deepseek-official', 'attachment_analysis': 'glm-current'}}
    snapshot = {'purpose_bindings': [{'purpose_id': 'attachment_analysis', 'network_mode': 'connected',
        'model_entry_id': 'glm-entry', 'model_revision': 2, 'timeout_seconds': 60, 'max_output_tokens': None}],
        'models': [{'model_entry_id': 'glm-entry', 'revision': 2, 'model_id': 'glm-5.1',
                    'reasoning_effort': None, 'connection_id': 'glm-connection'}],
        'connections': [{'connection_id': 'glm-connection', 'destination_id': 'glm-current'}]}
    return plan, snapshot


def test_published_verifier_requires_exact_entry_revision_config_and_destination():
    plan, snapshot = approved()
    assert approved_verifier_binding(snapshot, plan)[1]['model_id'] == 'glm-5.1'
    for group, key, value in [('models','model_id','deepseek-v4-pro'),
            ('models','reasoning_effort','high'), ('models','revision',3),
            ('connections','destination_id','different-recipient'),
            ('purpose_bindings','timeout_seconds',120), ('purpose_bindings','model_revision',1)]:
        bad = deepcopy(snapshot)
        bad[group][0][key] = value
        with pytest.raises(AssertionError):
            approved_verifier_binding(bad, plan)


@pytest.mark.parametrize('new_batch', [False, True])
def test_grants_resolve_each_purpose_destination_and_leave_legacy_default(new_batch):
    response = lambda value: NS(raise_for_status=lambda: None, json=lambda: value)
    posts = []

    class Employee:
        def get(self, url, **kwargs):
            if url.endswith('/recipients'):
                return response({'items': [{'destination_id': name, 'destination_revision': index + 1}
                    for index, name in enumerate(['deepseek-official', 'glm-current'])]})
            return response({'source': {'source_id': 'original:att-original', 'version': 'v1', 'content_hash': 'same-hash'}})

        def post(self, url, *, json):
            posts.append(json)
            return response({'grant_id': 'grant-' + str(len(posts)), **json})

    cfg = {'destination_id': 'deepseek-official', 'approval_record': 'offline-only', 'expires_at_utc': 'stop80'}
    if new_batch:
        cfg['purpose_destinations'] = approved()[0]['purpose_destinations']
    proof = {'documents': {'original': {'attachment_ref': 'att-original', 'source': {'sha256': 'same-hash'}}}, 'grants': []}
    with patch.object(shared, 'management', return_value=nullcontext()), patch.object(shared, 'write'):
        shared.grant_documents(cfg, Employee(), proof, None, ('original',))
    assert [(p['purpose'],p['destination_id']) for p in posts] == [
        ('answer', 'deepseek-official'), ('attachment_analysis', 'glm-current' if new_batch else 'deepseek-official')]
    assert len(posts) == 2 and all(p['expires_at'] == 'stop80' and p['content_hash'] == 'same-hash' for p in posts)
    assert [p['destination_revision'] for p in posts] == ([1,2] if new_batch else [1,1])
