"""Offline amendment/total-budget checks; no credentials, API or model calls."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import seams52_business_recheck as recheck


class RecheckTests(unittest.TestCase):
    def test_new_authority_immutable_cancelled_original_and_combined_total(self):
        with TemporaryDirectory(dir=Path(__file__).resolve().parent,prefix='seams52-recheck-offline-') as folder:
            base=Path(folder);e=base/'evidence';e.mkdir()
            state=base/'ws/data/bounded-chat-runs/run1/state.json';state.parent.mkdir(parents=True)
            state.write_text(json.dumps({'status':'cancelled','files':[]}))
            original_path=e/(recheck.ORIGINAL+'-batch-ledger.json')
            original_path.write_text(json.dumps({'business_started':1,'requests':[{'case':'1','run_id':'run1','content_accepted':False}]}))
            original_bytes=original_path.read_bytes()
            window={'approval_reference':'old','last_new_task_at':'stop','expires_at':'end'}
            approval={'authorized':False,'approval_reference':'new','original_approval_reference':'old',
                'last_new_task_at':'stop','expires_at':'end','total_business_limit':5,'recheck_business_limit':4,
                'source_sha256':recheck.business.old.SOURCES['original'],'same_published_bindings':True,
                'diagnostic_only':True,'original_ledger_sha256':sha256(original_bytes).hexdigest()}
            def read(name):
                return window if name=='seams52-authorized-window.json' else approval
            with patch.object(recheck,'read_original',side_effect=read),patch.object(recheck.business,'E',e),patch.object(recheck.business.old,'BASE',base):
                with self.assertRaises(AssertionError):recheck.check_amendment()
                approval['authorized']=True
                recheck.check_amendment()
                new_path=e/(recheck.PREFIX+'-batch-ledger.json')
                new_path.write_text(json.dumps({'business_started':4,'requests':[{'case':str(n)} for n in range(1,5)]}))
                recheck.save_total()
                total=json.loads((e/(recheck.PREFIX+'-total-ledger.json')).read_text())
                self.assertEqual(total['business_started_total'],5)
                self.assertEqual(original_path.read_bytes(),original_bytes)
                new_path.write_text(json.dumps({'business_started':5,'requests':[{}]*5}))
                with self.assertRaises(AssertionError):recheck.check_amendment()
                new_path.write_text(json.dumps({'business_started':0,'requests':[]}))
                approval['last_new_task_at']='extended'
                with self.assertRaises(AssertionError):recheck.check_amendment()
                approval['last_new_task_at']='stop'
                state.write_text(json.dumps({'status':'completed','files':[]}))
                with self.assertRaises(AssertionError):recheck.check_amendment()
                state.write_text(json.dumps({'status':'cancelled','files':[]}))
                original_path.write_text(json.dumps({'business_started':2,'requests':[{'case':'1','run_id':'run1','content_accepted':False}]*2}))
                approval['original_ledger_sha256']=sha256(original_path.read_bytes()).hexdigest()
                with self.assertRaises(AssertionError):recheck.check_amendment()

    def test_source_impact_exception_still_checks_original_diagnostic_gate(self):
        initial={'source_version':'old','source_manifest':[{'path':'apps/api/app/a.py','sha256':'oldhash'}],
                 'fixed_verification':{'case_order':[str(n) for n in range(8)]},
                 'heldout_verification':{'case_order':['8','9']}}
        plan={**initial,'source_version':'new','source_manifest':[{'path':'apps/api/app/a.py','sha256':'newhash'}]}
        impact={'approved_by_root':True,'verification_path_unchanged':False,
                'baseline_candidate_version':'old','candidate_version':'new'}
        def read(name):return initial if name=='seams52-acceptance-plan.json' else impact
        with patch.object(recheck,'read_original',side_effect=read),patch.object(recheck.previous,'diagnostic_gate') as gate:
            with self.assertRaises(AssertionError):recheck.diagnostic_gate(plan,{'active_release_id':'same'})
            gate.assert_called_once_with(initial,{'active_release_id':'same'})


if __name__=='__main__':unittest.main()
