"""Local driver tests: real ledger/files and request payloads, no HTTP/model/service."""
from contextlib import contextmanager
from datetime import datetime, timedelta, UTC
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import seams53 as driver
import dsh_comparison_query as transport
from coverage48_authorized import absolute_manifest_path
from semantic_focus46_execute import load_repair_suite, load_suite

REAL_EVIDENCE = Path(__file__).resolve().parents[2]/'docs/reports/agent-comprehensive-20261102/evidence'


class DriverTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory(dir=Path(__file__).resolve().parent, prefix='seams53-offline-')
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name); self.e = self.base/'evidence'; self.e.mkdir()
        for obj, name, value in ((driver,'E',self.e),(driver.old,'EVIDENCE',self.e),(driver.old,'ROOT',self.base)):
            patcher = patch.object(obj,name,value); patcher.start(); self.addCleanup(patcher.stop)
        now = datetime.now(UTC)
        self.window = {'authorized':True,'approval_reference':'offline-only',
            'status':'authorized_new_window','approved_at':(now-timedelta(minutes=1)).isoformat(),
            'last_new_task_at':(now+timedelta(minutes=79)).isoformat(),
            'expires_at':(now+timedelta(minutes=89)).isoformat(),
            'verification_calls_limit':20,'repair_verification_calls_limit':20,
            'business_requests_limit':8,'business_diagnostic_only':True}
        self.write('seams53-authorized-window.json',self.window)
        source=self.base/'failure.json';source.write_text('{"failed":true}')
        self.plan={'source_version':'v2','source_manifest':[{'path':'app.py','sha256':'b'}],
            'source_versions':{'v1':[{'path':'app.py','sha256':'a'}]}}
        self.impact={'approved_by_root':True,'candidate_version':'v2','baseline_candidate_version':'v1',
            'changed_source_paths':['app.py'],'first_deviation_evidence_sha256':{'failure.json':sha256(source.read_bytes()).hexdigest()},
            'case_ids':['C01']}

    def write(self,name,value):
        path=self.e/name;path.write_text(json.dumps(value),encoding='utf-8');return path

    def ledger(self): return driver.read('seams53-total-ledger.json')

    def receipt(self,calls):
        return {'diagnostic_exit_code':0,'temporary_capability_absent':True,'provider_calls':calls,
                'grants':[{'grant_id':'g'}],'revoked':[{'grant_id':'g'}]}

    def test_closed_unapproved_or_extended_window_cannot_reserve(self):
        for update in ({'authorized':False},{'status':'closed'},
                       {'last_new_task_at':self.window['expires_at']}):
            self.write('seams53-authorized-window.json',{**self.window,**update})
            with self.assertRaises(AssertionError):driver.reserve('fixed','initial',16,self.plan)
        self.assertFalse((self.e/'seams53-total-ledger.json').exists())

    def test_shared_budget_multiple_batches_actual_settlement_and_no_semantic_rerun(self):
        driver.reserve('fixed','initial',16,self.plan)
        driver.settle('fixed',receipt=self.receipt(8))
        driver.reserve('heldout','initial',4,self.plan)
        driver.settle('heldout',receipt=self.receipt(2))
        for number in range(3):
            impact={**self.impact,'case_ids':[f'C{number}']}
            driver.reserve(f'repair-{number}','repair',2,self.plan,impact)
            driver.settle(f'repair-{number}',receipt=self.receipt(1))
        entries=self.ledger()['entries']
        self.assertEqual(sum(i['charged'] for i in entries if i['kind']=='repair'),3)
        with self.assertRaises(AssertionError):driver.reserve('different-name','repair',2,self.plan,impact)
        with self.assertRaises(AssertionError):driver.reserve('too-many','repair',20,self.plan,{**impact,'case_ids':['new']})
        with self.assertRaises(AssertionError):driver.reserve('fixed','initial',1,self.plan)

    def test_unknown_call_count_stays_charged_and_requires_local_recovery_evidence(self):
        driver.reserve('repair-a','repair',4,self.plan,self.impact)
        driver.settle('repair-a',receipt=self.receipt(None))
        with self.assertRaises(AssertionError):driver.reserve('repair-b','repair',2,self.plan,self.impact)
        review={'approved_by_root':True,'controls_safe_to_continue':True,'owned_runs_terminal':True,
            'cleanup_confirmed':True,'approval_reference':'offline-only','key':'repair-a',
            'actual_supplier_calls':None,'evidence_sha256':self.impact['first_deviation_evidence_sha256']}
        driver.reconcile(self.write('recovery.json',review))
        self.assertEqual(self.ledger()['entries'][0]['charged'],4)
        self.assertEqual(self.ledger()['entries'][0]['state'],'settled')

    def test_business_total_eight_never_refunded(self):
        for number in range(8):
            driver.reserve(str(number),'business',1,self.plan)
            driver.settle(str(number),business_terminal=True)
        self.assertEqual(sum(i['charged'] for i in self.ledger()['entries']),8)
        with self.assertRaises(AssertionError):driver.reserve('ninth','business',1,self.plan)

    def test_business_restart_requires_new_fix_but_same_session_can_continue(self):
        driver.reserve('original-1','business',1,{**self.plan,'source_version':'v1'})
        driver.settle('original-1',business_terminal=True)
        impact={k:v for k,v in self.impact.items() if k!='case_ids'}
        for case in ('1','2'):
            driver.reserve('repaired-'+case,'business',1,self.plan,impact)
            driver.settle('repaired-'+case,business_terminal=True)
        with self.assertRaises(AssertionError):driver.reserve('repeat-1','business',1,self.plan,impact)

    def test_impact_requires_actual_changed_version_and_hash_bound_failure(self):
        for edit in ({'candidate_version':'other'},{'baseline_candidate_version':'v2'},
                     {'changed_source_paths':[]},{'first_deviation_evidence_sha256':{'failure.json':'bad'}}):
            with self.assertRaises((AssertionError,KeyError)):
                driver.reserve('repair','repair',2,self.plan,{**self.impact,**edit})
        self.assertFalse((self.e/'seams53-total-ledger.json').exists())

    def test_repair_small_batch_limit_and_legacy_default(self):
        fixed,coverage,_=load_suite(False);heldout,_,_=load_suite(True)
        known=set(fixed)|set(heldout)|{c['id'] for c in coverage['cases']}
        case=next(iter(known))
        manifest={**self.impact,'case_ids':[case],'supplier_call_limit':2,'acceptance_batch':'seams53',
            'impact_by_case':{k:'affected' if k==case else 'unaffected' for k in known}}
        self.assertEqual(load_repair_suite(manifest)[2],2)
        manifest.pop('acceptance_batch')
        with self.assertRaises(ValueError):load_repair_suite(manifest)
        manifest['supplier_call_limit']=20
        self.assertEqual(load_repair_suite(manifest)[2],20)

    def test_payload_explicit_v2_and_default_v1(self):
        class Client:
            @contextmanager
            def stream(self,method,url,json):
                self.payload=json
                response=Mock(status_code=200)
                response.iter_lines.return_value=[]
                yield response
        current={'session_id':'s','message_revision':0,'network_binding':{'revision':1}}
        c=Client()
        with patch.object(transport,'save'):
            transport.query(c,'offline','message',current)
            self.assertEqual(c.payload['delivery_stream_version'],'delivery-stream.v1')
            transport.query(c,'offline','message',current,delivery_stream_version='delivery-stream.v2')
            self.assertEqual(c.payload['delivery_stream_version'],'delivery-stream.v2')

    def test_unaccepted_dependency_stops_before_login(self):
        prefix='dsh-comparison-seams53-initial'
        self.write(prefix+'-batch-ledger.json',{'business_limit':4,'business_started':1,
            'requests':[{'case':'1','content_accepted':False}]})
        self.write(prefix+'-window.json',{'documents':{}})
        login=Mock(side_effect=AssertionError('HTTP forbidden'))
        with self.assertRaisesRegex(AssertionError,'Dependency'):
            driver.old.request({'prefix':prefix,'business_limit':4,'acceptance_batch':'seams53'},'2',login,Mock(),Mock(),[])
        login.assert_not_called()

    def test_real_request_helper_passes_v2_to_actual_payload_and_keeps_dependency_ledger(self):
        prefix='dsh-comparison-seams53-initial'
        current={'session_id':'s','message_revision':0,'network_binding':{'revision':1,'answer_model_entry_id':None}}
        self.write(prefix+'-batch-ledger.json',{'business_limit':4,'business_started':0,'requests':[]})
        self.write(prefix+'-window.json',{'documents':{'original':{'session':current,'attachment_ref':'a'}}})
        class Client:
            def close(self): pass
            def get(self,url):
                if url=='/api/sessions': value=[current];status=200
                elif url=='/api/auth/me':value={'user_id':driver.old.ACTOR};status=200
                else:value={};status=404
                return Mock(status_code=status,json=lambda:value)
            @contextmanager
            def stream(self,method,url,json):
                self.payload=json
                response=Mock(status_code=200);response.iter_lines.return_value=[]
                yield response
        c=Client()
        cfg={'prefix':prefix,'business_limit':4,'acceptance_batch':'seams53','model_entry_id':driver.business.FLASH,
             'hard_stop_utc':(datetime.now(UTC)+timedelta(minutes=1)).isoformat(),
             'per_request_seconds':None,'delivery_stream_version':'delivery-stream.v2'}
        with patch.object(transport,'save'),patch.object(transport,'uuid4'):
            driver.old.request(cfg,'1',lambda:c,Mock(),transport,['actual frozen request'])
        self.assertEqual(c.payload['delivery_stream_version'],'delivery-stream.v2')
        ledger=driver.read(prefix+'-batch-ledger.json')
        self.assertEqual(ledger['business_started'],1)
        self.assertFalse(ledger['requests'][0]['content_accepted'])
        self.assertEqual(c.payload['client_correlation_id'],ledger['requests'][0]['correlation_id'])

    def test_reused_failed_case_allows_diagnosis_but_never_formal_acceptance(self):
        fixed=[f'C{n}' for n in range(8)];heldout=['H0','H1'];cases=[]
        plan={**self.plan,'fixed_verification':{'case_order':fixed},'heldout_verification':{'case_order':heldout}}
        for phase,ids in (('fixed',fixed),('heldout',heldout)):
            folder=self.base/f'seams52-{phase}';folder.mkdir()
            receipt={'diagnostic_exit_code':0,'provider_calls':len(ids),'temporary_capability_absent':True,
                'grants':[{} for _ in ids],'revoked':[{} for _ in ids],
                'candidate_version':'v1','active_release_id':'release'}
            self.write(f'seams52-{phase}-phase.json',receipt)
            (folder/'run-summary.json').write_text(json.dumps({'all_cases_evaluated':True}))
            (folder/'model-wire.jsonl').write_text('model original result')
            for key in ids:
                comparison=folder/(key+'-comparison.json')
                comparison.write_text(json.dumps({'passed':key!='C0','category':'semantic_misjudgment','actual':{}}))
                (folder/(key+'.jsonl')).write_text('response')
                (folder/(key+'-http.json')).write_text('{}')
                hashes={name:sha256((folder/name).read_bytes()).hexdigest() for name in
                        (key+'.jsonl',key+'-http.json','model-wire.jsonl','run-summary.json')}
                cases.append({'case_id':key,'batch':'seams52','phase':phase,'candidate_version':'v1',
                    'comparison_sha256':sha256(comparison.read_bytes()).hexdigest(),'evidence_sha256':hashes,
                    'reuse_rationale':'Verifier code and frozen input unchanged.'})
        impact={**self.impact,'impact_by_case':{key:'unaffected' for key in fixed+heldout}}
        review={'approved_by_root':True,'controls_reviewed':True,'candidate_version':'v2','active_release_id':'release',
            'diagnostic_only':True,'cannot_release':True,'cases':cases,'all_frozen_expectations_met':False,
            'source_impact_reviews':{'v1':impact}}
        self.write('seams53-results-independent-review.json',review)
        with patch.object(driver.old,'BASE',self.base):
            driver.results_gate(plan,{'active_release_id':'release'})
            with self.assertRaises(AssertionError):driver.results_gate(plan,{'active_release_id':'release'},require_all=True)
            review['source_impact_reviews']['v1']['impact_by_case']['C0']='affected'
            self.write('seams53-results-independent-review.json',review)
            with self.assertRaises(AssertionError):driver.results_gate(plan,{'active_release_id':'release'})

    def test_actual_seams52_repair_receipt_is_bound_to_its_original_plan_and_manifest(self):
        names=('seams52-acceptance-plan.json','seams52-repair-manifest.json','seams52-repair-phase.json')
        before={name:sha256((REAL_EVIDENCE/name).read_bytes()).hexdigest() for name in names}
        for name in names:
            (self.e/name).write_bytes((REAL_EVIDENCE/name).read_bytes())
        receipt=driver.read('seams52-repair-phase.json')
        ids,limit=driver.repair_bounds('seams52','repair',receipt,{})
        self.assertEqual(ids,['R46_actual_added_future','S04_explicit_new_proposal','S05_current_status_unknown','H01_grounded_unknown'])
        self.assertEqual(limit,20)
        self.assertEqual(receipt['candidate_version'],'a433fec89104f898746dc5a59f8fd7d54a78ac5e9903ea750cb73e9dbc1b245a')
        for bad in ({**receipt,'repair_manifest_sha256':'bad'},
                    {**receipt,'repair_manifest':{**receipt['repair_manifest'],'case_ids':['C01_missing_status_and_needed_information']}}):
            with self.assertRaises((AssertionError,ValueError)):driver.repair_bounds('seams52','repair',bad,{})
        with self.assertRaises(AssertionError):driver.repair_bounds('seams53','repair',receipt,{})
        self.assertEqual(before,{name:sha256((REAL_EVIDENCE/name).read_bytes()).hexdigest() for name in names})

    def test_manifest_is_resolved_before_workspace_change(self):
        prior=Path.cwd()
        try:
            os.chdir(self.base)
            resolved=absolute_manifest_path('failure.json')
            os.chdir(self.e)
            self.assertEqual(json.loads(resolved.read_text()),{'failed':True})
            self.assertTrue(resolved.is_absolute())
            with self.assertRaises(FileNotFoundError):absolute_manifest_path('missing.json')
        finally:
            os.chdir(prior)

    def test_audited_zero_call_pre_dispatch_failure_can_use_new_id_without_erasing_ledger(self):
        key='seams53-initial-setupfailed'
        driver.reserve(key,'initial',2,self.plan,self.impact)
        review={'approved_by_root':True,'controls_safe_to_continue':True,'owned_runs_terminal':True,
            'cleanup_confirmed':True,'approval_reference':'offline-only','key':key,
            'actual_supplier_calls':0,'not_dispatched':True,
            'dispatch_failure_stage':'before_phase_receipt_and_client_creation',
            'evidence_sha256':self.impact['first_deviation_evidence_sha256']}
        path=self.write('recovery.json',review)
        self.write(key+'-phase.json',{})
        with self.assertRaises(AssertionError):driver.reconcile(path)
        (self.e/(key+'-phase.json')).unlink()
        driver.reconcile(path)
        driver.reserve('seams53-initial-resolved','initial',2,self.plan,self.impact)
        entries=self.ledger()['entries']
        self.assertEqual(len(entries),2)
        self.assertEqual(entries[0]['key'],key)
        self.assertEqual(entries[0]['charged'],0)
        self.assertTrue(entries[0]['not_dispatched'])
        self.assertEqual(entries[1]['charged'],2)
        with self.assertRaises(AssertionError):driver.reserve(key,'initial',2,self.plan,self.impact)


if __name__ == '__main__':unittest.main()
