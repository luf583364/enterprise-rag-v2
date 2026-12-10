"""Offline safety and dependency checks for diagnostic versus release gates."""
from contextlib import nullcontext
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import seams52_business as adapter
from semantic_focus46_execute import load_suite


class DiagnosticGateTests(unittest.TestCase):
    def test_independent_failure_allows_diagnosis_but_not_release_or_control_failure(self):
        fixed,coverage,_=load_suite(False);heldout,_,_=load_suite(True)
        ids=[c['id'] for c in coverage['cases']]+list(fixed)
        plan={'source_version':'current','fixed_verification':{'case_order':ids},
              'heldout_verification':{'case_order':list(heldout)}}
        review={'approved_by_root':True,'all_frozen_expectations_met':False,'candidate_version':'current',
                'active_release_id':'published','diagnostic_only':True,'cannot_release':True,
                'controls_reviewed':True,'cases':[]}
        records={'seams52-results-independent-review.json':review}
        with TemporaryDirectory(dir=Path(__file__).resolve().parent,prefix='seams52-offline-') as directory:
            base=Path(directory)
            for phase,keys in [('fixed',ids),('heldout',list(heldout))]:
                folder=base/f'seams52-{phase}';folder.mkdir()
                records[f'seams52-{phase}-phase.json']={'diagnostic_exit_code':0,'provider_calls':len(keys),
                    'candidate_version':'current','active_release_id':'published',
                    'temporary_capability_absent':True,'grants':keys,'revoked':keys}
                (folder/'run-summary.json').write_text(json.dumps({'all_cases_evaluated':True}))
                (folder/'model-wire.jsonl').write_text('original calls')
                for key in keys:
                    (folder/(key+'.jsonl')).write_text('original receipt')
                    (folder/(key+'-http.json')).write_text('normal route')
                    comparison=folder/(key+'-comparison.json')
                    comparison.write_text(json.dumps({'passed':key!=ids[0], 'category':'coverage_failure','actual':{}}))
                    names=[key+'.jsonl',key+'-http.json','model-wire.jsonl','run-summary.json']
                    review['cases'].append({'case_id':key,'phase':phase,'candidate_version':'current',
                        'comparison_sha256':sha256(comparison.read_bytes()).hexdigest(),
                        'evidence_sha256':{n:sha256((folder/n).read_bytes()).hexdigest() for n in names}})
            with patch.object(adapter.business,'read',side_effect=lambda n:records[n]), patch.object(adapter.business.old,'BASE',base):
                adapter.diagnostic_gate(plan,{'active_release_id':'published'})
                with self.assertRaises(AssertionError): adapter.release_acceptance_gate(plan,{'active_release_id':'published'})
                review['cannot_release']=False
                with self.assertRaises(AssertionError): adapter.diagnostic_gate(plan,{'active_release_id':'published'})
                review['cannot_release']=True
                failed=base/'seams52-fixed'/(ids[0]+'-comparison.json')
                failed.write_text(json.dumps({'passed':False,'category':'access_or_provider_call_failure','actual':{}}))
                review['cases'][0]['comparison_sha256']=sha256(failed.read_bytes()).hexdigest()
                with self.assertRaises(AssertionError): adapter.diagnostic_gate(plan,{'active_release_id':'published'})

    def test_unaccepted_first_answer_still_blocks_dependent_business_request(self):
        old=adapter.business.old
        ledger={'requests':[{'case':'1','content_accepted':False}],'business_limit':4,'business_started':1}
        login=Mock()
        with patch.object(old,'ledger_lock',return_value=nullcontext()), patch.object(old,'read',side_effect=[ledger,{}]):
            with self.assertRaisesRegex(AssertionError,'Dependency'):
                old.request({'prefix':'dsh-comparison-seams52','business_limit':4},'2',login,Mock(),Mock(),[])
        login.assert_not_called()

    def test_diagnostic_review_marker_is_required_before_acceptance(self):
        business=adapter.business
        with patch.object(business,'DIAGNOSTIC_ONLY',True), patch.object(business.old,'read',return_value={'content_accepted':True}):
            with self.assertRaises(AssertionError): business.accept('1',Path('unused'),{}, {})

    def test_marked_artifact_keeps_original_bytes(self):
        # Existing downloader is replaced only to isolate the metadata wrapper;
        # the actual sidecar/hash writer and unchanged artifact are exercised.
        import sys
        with patch.object(sys,'argv',['offline','dsh-comparison-seams52']):
            import dsh_comparison_baseline as baseline
        with TemporaryDirectory(dir=Path(__file__).resolve().parent,prefix='seams52-offline-') as directory:
            root=Path(directory);name='dsh-comparison-seams52-2'
            artifact=root/'actual.xlsx';artifact.write_bytes(b'original downloaded workbook bytes')
            digest=sha256(artifact.read_bytes()).hexdigest()
            (root/(name+'-downloads.json')).write_text(json.dumps([{'path':str(artifact),'sha256':digest,'status':200}]))
            (root/(name+'.json')).write_text(json.dumps({'events':[]}))
            with patch.object(adapter.business,'E',root), patch.object(baseline,'inspect_result'):
                adapter.inspect_diagnostic_result(None,name,{}, {})
            self.assertEqual(sha256(artifact.read_bytes()).hexdigest(),digest)
            sidecar=json.loads(artifact.with_suffix('.xlsx.diagnostic.json').read_text())
            self.assertTrue(sidecar['diagnostic_only'] and sidecar['cannot_release'])
            self.assertEqual(sidecar['sha256'],digest)


if __name__=='__main__': unittest.main()
