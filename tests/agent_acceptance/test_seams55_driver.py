"""Offline batch and staged qualification guards; no external operations."""
from unittest.mock import patch

import pytest
import seams53 as driver
from semantic_focus46_execute import load_repair_suite


def test_batch_check_has_no_authority_or_dispatch():
    with patch.object(driver, 'BATCH', 'seams53'), patch.object(driver.sys, 'argv',
            ['seams53.py', '--batch', 'seams55', 'check']), patch.object(driver, 'authority') as authority:
        driver.main()
        assert driver.BATCH == 'seams55'
        authority.assert_not_called()


@pytest.mark.parametrize('stage', ['qualification', 'remaining'])
def test_initial_selection_does_not_invent_code_repair_or_unaffected_cases(stage):
    manifest = driver.read('seams55-'+stage+'-manifest.json')
    assert 'changed_source_paths' not in manifest
    assert 'unaffected' not in manifest['impact_by_case'].values()
    assert load_repair_suite(manifest)[2] == 10


def test_same_version_repair_and_selection_in_repair_pool_still_rejected():
    plan = {'source_version':'same'}
    impact = {'approved_by_root':True, 'candidate_version':'same', 'baseline_candidate_version':'same'}
    with pytest.raises(AssertionError):
        driver.impact_check(plan, impact)
    with patch.object(driver, 'BATCH', 'seams55'), patch.object(driver, 'authority', return_value={}):
        with pytest.raises(AssertionError, match='cannot bypass'):
            driver.reserve('test', 'repair', 10, plan,
                {**impact,'validation_kind':'initial_configuration_qualification'})


@pytest.mark.parametrize('passed', [True, False])
def test_remaining_requires_actual_qualification_content_results(passed):
    keys = ['C01','C02','R46','S01','S04']
    plan = {'source_version':'candidate','repair_manifests':{'qualification':'hash'},
            'execution':{'qualification_cases':keys,'remaining_cases_after_qualification_pass':['next']}}
    grants = [{'grant_id':str(i)} for i in range(5)]
    receipt = {'candidate_version':'candidate','active_release_id':'release','diagnostic_exit_code':0,
        'temporary_capability_absent':True,'grants':grants,'revoked':grants,'provider_calls':5,
        'repair_manifest_sha256':'hash','repair_manifest':{'case_ids':keys}}
    def result(path):
        return {'all_cases_evaluated':True} if path.name == 'run-summary.json' else {'passed':passed}
    with patch.object(driver, 'read', return_value=receipt), patch.object(driver.old, 'read', side_effect=result):
        args = (plan,'repair','initial','remaining',{'case_ids':['next']},'release')
        if passed:
            driver.qualification_gate(*args)
        else:
            with pytest.raises(AssertionError): driver.qualification_gate(*args)


def test_business_still_requires_all_ten_expectations():
    with patch.object(driver, 'BATCH', 'seams55'), patch.object(driver, 'read',
            return_value={'all_frozen_expectations_met':False}):
        with pytest.raises(AssertionError): driver.results_gate({}, {})


def test_repair_may_defer_unexecuted_cases_but_still_needs_failure_and_source_diff():
    initial = driver.read('seams55-qualification-manifest.json')
    selected = 'S04_explicit_new_proposal'
    repair = {**initial, 'validation_kind':'affected_repair', 'case_ids':[selected],
        'supplier_call_limit':2, 'changed_source_paths':['shared.py'],
        'impact_by_case':{key:'affected' if key == selected else 'deferred'
                          for key in initial['impact_by_case']}}
    assert load_repair_suite(repair)[2] == 2
    for field in ('changed_source_paths','first_deviation_evidence_sha256'):
        with pytest.raises(ValueError): load_repair_suite({**repair, field:[]})


def test_deferred_result_cannot_be_reused_as_unaffected():
    keys = [str(i) for i in range(10)]
    cases = [{'case_id':key,'phase':'repair-prior','candidate_version':'prior',
              'reuse_rationale':'not yet tested'} for key in keys]
    plan = {'source_version':'current','fixed_verification':{'case_order':keys[:8]},
            'heldout_verification':{'case_order':keys[8:]}}
    review = {'all_frozen_expectations_met':True,'approved_by_root':True,'controls_reviewed':True,
        'candidate_version':'current','active_release_id':'release','diagnostic_only':True,
        'cannot_release':True,'cases':cases,
        'source_impact_reviews':{'prior':{'impact_by_case':{key:'deferred' for key in keys}}}}
    receipt = {'diagnostic_exit_code':0,'provider_calls':10,'temporary_capability_absent':True,
        'grants':[{}]*10,'revoked':[{}]*10,'active_release_id':'release','candidate_version':'prior'}
    def read(name):
        return review if name.endswith('independent-review.json') else receipt
    with patch.object(driver,'BATCH','seams55'), patch.object(driver,'read',side_effect=read), \
            patch.object(driver.old,'read',return_value={'all_cases_evaluated':True}), \
            patch.object(driver,'repair_bounds',return_value=(keys,20)), \
            patch.object(driver,'impact_check') as impact:
        with pytest.raises(AssertionError): driver.results_gate(plan,{'active_release_id':'release'})
        impact.assert_called_once()
