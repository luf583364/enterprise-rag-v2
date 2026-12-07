"""Offline driver assertions; no model, app service, credentials or permissions."""
import copy
import json
import unittest
from pathlib import Path

from controlled_high_case_check import check_coverage_v3
from semantic_focus46_execute import may_continue_case, load_repair_suite, load_suite
from semantic_focus46_preflight import FIXTURES


class DriverTests(unittest.TestCase):
    def test_independent_failure_does_not_hide_control_failure(self):
        for kind in ('coverage_failure','semantic_misjudgment'):
            self.assertTrue(may_continue_case(kind, {}))
        self.assertTrue(may_continue_case('coverage_protocol_failure',
            {'failure_code':'ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID'}))
        for code in ('ATTACHMENT_SEMANTIC_VERIFIER_SCOPE_MISMATCH',
                     'ATTACHMENT_SEMANTIC_VERIFICATION_BUDGET_EXCEEDED',
                     'MODEL_CANCELLED','EGRESS_DENIED',None):
            self.assertFalse(may_continue_case('coverage_protocol_failure', {'failure_code':code}))
        self.assertFalse(may_continue_case('access_or_provider_call_failure', {}))
        timeout={'failure_code':'ATTACHMENT_SEMANTIC_VERIFIER_TIMEOUT'}
        self.assertTrue(may_continue_case('provider_technical_failure',timeout))
        rejection={'failure_code':'ATTACHMENT_SEMANTIC_VERIFIER_PROVIDER_REJECTED'}
        for failure in ({'http_status':400,'reason':'json_instruction_required'},
                        {'http_status':422,'reason':'unsupported_parameter'}, {'http_status':503}):
            self.assertTrue(may_continue_case('provider_technical_failure',{**rejection,'provider_failure':failure}))
        for failure in ({'http_status':401},{'http_status':403},{'http_status':429},
                        {'http_status':400,'reason':'parameter_or_token_limit'}, {'http_status':400}):
            self.assertFalse(may_continue_case('provider_technical_failure',{**rejection,'provider_failure':failure}))
        self.assertFalse(may_continue_case('provider_technical_failure',rejection))


    def test_v3_unknown_requires_two_axes_and_real_anchors(self):
        expected=json.loads((FIXTURES/'coverage-v3-expected.json').read_text(encoding='utf-8'))['cases'][1]
        fixture=json.loads((FIXTURES/'coverage-inputs.json').read_text(encoding='utf-8'))['cases'][1]
        document=fixture['additional_documents'][0]
        quote={'claim_id':'C2','text':document['body']}
        raw=[{'id':key,'completion':choices[0][0],'information_state':choices[0][1],
              'claims':['C2'],'comparisons':[{'answer_quotes':[quote]}]}
             for key,choices in expected['allowed_by_requirement'].items()]
        raw[1].update(uncertainty=quote,resolution=quote)
        program=[{**u,'requirement_id':u['id'],'claim_ids':u['claims']} for u in raw]
        decision={'schema_version':'attachment-request-coverage.v3','items':program}
        payload={'candidates':[{'id':'C2','content':document}]}
        self.assertTrue(check_coverage_v3(decision,raw,payload,expected,fixture)[0])
        for change in ('legacy','missing_anchor','fabricated_anchor'):
            broken=copy.deepcopy(raw)
            if change=='legacy':
                for unit in broken:
                    unit['status']='answered';unit.pop('completion');unit.pop('information_state')
            elif change=='missing_anchor': broken[1].pop('resolution')
            else: broken[1]['uncertainty']['text']='not actually in candidate'
            self.assertFalse(check_coverage_v3(decision,broken,payload,expected,fixture)[0])
        raw[1]['information_state']='determinate'
        # A valid raw headline may be corrected to bounded_unknown by the reducer.
        self.assertTrue(check_coverage_v3(decision,raw,payload,expected,fixture)[0])
        stale={**decision,'schema_version':'attachment-request-coverage.v2'}
        self.assertFalse(check_coverage_v3(stale,raw,payload,expected,fixture)[0])

    def test_missing_candidate_checks_reduced_result_and_actual_partial_content(self):
        expected=json.loads((FIXTURES/'coverage-v3-expected.json').read_text(encoding='utf-8'))['cases'][0]
        fixture={'additional_documents':[]}
        raw=[{'id':key,'completion':choices[0][0],'information_state':choices[0][1],
              'explanation':'Specific unanswered requirement', 'comparisons':[]}
             for key,choices in expected['allowed_by_requirement'].items()]
        decision={'schema_version':'attachment-request-coverage.v3',
                  'items':copy.deepcopy([{**u,'requirement_id':u['id']} for u in raw])}
        # Unanswered needs an accurate explanation, not invented comparison quotes.
        self.assertTrue(check_coverage_v3(decision,raw,{},expected,fixture)[0])
        quote={'claim_id':'C1','text':'historical inspection'}
        comparisons=[{'outcome':'missing'},{'outcome':'matched','answer_quotes':[quote]}]
        raw[1].update(completion='answered',information_state='determinate',claims=['C1'],comparisons=comparisons)
        decision['items'][1].update(completion='partial',information_state='determinate',
                                    claim_ids=['claim1'],comparisons=copy.deepcopy(comparisons))
        decision['items'][1]['comparisons'][1]['answer_quotes'][0]['claim_id']='claim1'
        payload={'candidates':[{'id':'C1','content':{'body':'historical inspection'}}]}
        self.assertTrue(check_coverage_v3(decision,raw,payload,expected,fixture)[0])
        decision['items'][1]['information_state']='not_assessed'
        self.assertFalse(check_coverage_v3(decision,raw,payload,expected,fixture)[0])
        decision['items'][1]['information_state']='determinate'
        raw[1]['comparisons']=[]
        self.assertFalse(check_coverage_v3(decision,raw,payload,expected,fixture)[0])

    def test_repair_reserve_is_separate_bounded_and_affected_only(self):
        fixed, coverage, initial=load_suite(False)
        heldout,_,rest=load_suite(True)
        self.assertEqual(initial+rest,20)
        known=set(fixed)|set(heldout)|{c['id'] for c in coverage['cases']}
        selected=[c['id'] for c in coverage['cases']]
        manifest={'case_ids':selected,'supplier_call_limit':20,'candidate_version':'prepared-not-authorized',
                  'changed_source_paths':['apps/api/app/domain/agent_run/attachment_request_coverage.py'],
                  'first_deviation_evidence_sha256':{'existing-evidence':'hash'},
                  'impact_by_case':{key:'affected' if key in selected else 'unaffected' for key in known}}
        self.assertEqual(load_repair_suite(manifest)[2],20)
        for update in ({'supplier_call_limit':21},{'case_ids':selected+[selected[0]]},
                       {'first_deviation_evidence_sha256':{}},{'case_ids':[next(iter(heldout))]}):
            with self.assertRaises(ValueError): load_repair_suite({**manifest,**update})


    def test_business_gate_requires_actual_success_and_version_impact(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from hashlib import sha256
        import seams51_business as adapter
        fixed,coverage,_=load_suite(False)
        heldout,_,_=load_suite(True)
        fixed_ids=[c['id'] for c in coverage['cases']]+list(fixed)
        all_ids=fixed_ids+list(heldout)
        affected=fixed_ids[:2]
        repair={'case_ids':affected,'supplier_call_limit':20,'candidate_version':'new',
                'changed_source_paths':['coverage.py'],'first_deviation_evidence_sha256':{'old':'hash'},
                'impact_by_case':{k:'affected' if k in affected else 'unaffected' for k in all_ids}}
        plan={'source_version':'new','repair_manifest_sha256':'frozen-repair-hash',
              'fixed_verification':{'case_order':fixed_ids},'heldout_verification':{'case_order':list(heldout)}}
        review={'approved_by_root':True,'all_frozen_expectations_met':True,'candidate_version':'new',
                'active_release_id':'published','cases':[],
                'source_impact_review':{'approved_by_root':True,'changed_source_paths':['coverage.py'],
                                       'impact_by_case':repair['impact_by_case']}}
        documents={'seams51-results-independent-review.json':review}
        with TemporaryDirectory(dir=Path(__file__).resolve().parent, prefix='seams51-offline-') as directory:
            base=Path(directory)
            for phase,ids,version in [('fixed',fixed_ids,'old'),('heldout',list(heldout),'old'),('repair',affected,'new')]:
                folder=base/f'seams51-{phase}';folder.mkdir()
                receipt={'diagnostic_exit_code':0,'provider_calls':len(ids),'active_release_id':'published',
                         'candidate_version':version,'temporary_capability_absent':True,
                         'grants':ids,'revoked':ids,'repair_manifest':repair,'repair_manifest_sha256':'frozen-repair-hash'}
                documents[f'seams51-{phase}-phase.json']=receipt
                (folder/'run-summary.json').write_text(json.dumps({'all_cases_evaluated':True}))
                (folder/'model-wire.jsonl').write_text('frozen raw calls')
                for key in ids:
                    (folder/(key+'.jsonl')).write_text('frozen receipt')
                    (folder/(key+'-http.json')).write_text('frozen normal route')
                    comparison=folder/(key+'-comparison.json')
                    comparison.write_text(json.dumps({'passed':not (phase=='fixed' and key in affected)}))
                    if (phase=='repair') != (key in affected): continue
                    names=[key+'.jsonl',key+'-http.json','model-wire.jsonl','run-summary.json']
                    review['cases'].append({'case_id':key,'phase':phase,'candidate_version':version,
                        'reuse_rationale':'coverage-only change; no semantic request path affected',
                        'unaffected_source_reviewed':True,'comparison_sha256':sha256(comparison.read_bytes()).hexdigest(),
                        'evidence_sha256':{n:sha256((folder/n).read_bytes()).hexdigest() for n in names}})
            with patch.object(adapter.business,'read',side_effect=lambda n:documents[n]), patch.object(adapter.business.old,'BASE',base):
                adapter.gate(plan,{'active_release_id':'published'})
                stale=next(c for c in review['cases'] if c['candidate_version']=='old')
                stale['unaffected_source_reviewed']=False
                with self.assertRaises(AssertionError): adapter.gate(plan,{'active_release_id':'published'})
                stale['unaffected_source_reviewed']=True
                failed=base/f"seams51-{stale['phase']}"/(stale['case_id']+'-comparison.json')
                failed.write_text(json.dumps({'passed':False}))
                stale['comparison_sha256']=sha256(failed.read_bytes()).hexdigest()
                with self.assertRaises(AssertionError): adapter.gate(plan,{'active_release_id':'published'})
                # Straight-through initial success needs no repair or impact manifest.
                plan.pop('repair_manifest_sha256')
                plan['source_version']=review['candidate_version']='old'
                review.pop('source_impact_review')
                review['cases']=[]
                for phase,ids in [('fixed',fixed_ids),('heldout',list(heldout))]:
                    folder=base/f'seams51-{phase}'
                    for key in ids:
                        comparison=folder/(key+'-comparison.json')
                        comparison.write_text(json.dumps({'passed':True}))
                        names=[key+'.jsonl',key+'-http.json','model-wire.jsonl','run-summary.json']
                        review['cases'].append({'case_id':key,'phase':phase,'candidate_version':'old',
                            'comparison_sha256':sha256(comparison.read_bytes()).hexdigest(),
                            'evidence_sha256':{n:sha256((folder/n).read_bytes()).hexdigest() for n in names}})
                adapter.gate(plan,{'active_release_id':'published'})


if __name__=='__main__': unittest.main()
