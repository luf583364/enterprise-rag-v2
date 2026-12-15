"""Offline checker compatibility with actual v5 reduction; no model quality claim."""
import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'apps/api'))
from controlled_high_case_check import check_semantic_units
from semantic_focus46_preflight import FIXTURES


class AlignmentCaseCheckTests(unittest.TestCase):
    def expected(self,key):
        name='heldout48-expected.json' if key.startswith('H') else 'expected.json'
        return next(c for c in json.loads((FIXTURES/name).read_text(encoding='utf-8'))['cases'] if c['id']==key)

    def unit(self,reason='source_support'):
        assessment={'verdict':'supported','reason':reason,'evidence':['Q1']}
        return {'id':'U7',**assessment,'parts':[{'fragment':'claim text',**assessment}],
                'relations':[{'relation':name,**assessment} for name in ('action_object','time_scope','polarity_condition')]}

    def decision(self,outcome):
        return {'outcome':outcome,'reason_code':'ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED' if outcome=='supported' else 'ATTACHMENT_SEMANTIC_NOT_ENTAILED'}

    def test_local_negative_overrules_supported_whole_without_changing_frozen_expectation(self):
        key='R46_actual_added_future';unit=self.unit()
        unit['relations'][1].update(verdict='unsupported',reason='insufficient',gap='Added time is not established')
        passed,actual=check_semantic_units(self.decision('unsupported'),[unit],self.expected(key),key)
        self.assertTrue(passed)
        self.assertEqual(actual['units'][0]['verdict'],'supported')
        self.assertFalse(actual['units'][0]['effective_supported'])
        self.assertEqual(actual['units'][0]['relations'],unit['relations'])
        self.assertEqual(actual['alignment_reduced_outcome'],'unsupported')

    def test_positive_paraphrase_requires_all_components_and_legacy_receipt_is_preserved(self):
        key='S01_legal_paraphrase';unit=self.unit()
        self.assertTrue(check_semantic_units(self.decision('supported'),[unit],self.expected(key),key)[0])
        unit['parts'][0].update(verdict='uncertain',reason='uncertain')
        self.assertFalse(check_semantic_units(self.decision('supported'),[unit],self.expected(key),key)[0])
        old={'id':'U7','verdict':'unsupported','reason':'insufficient','evidence':['Q1']}
        key='R46_actual_added_future'
        self.assertTrue(check_semantic_units(self.decision('unsupported'),[old],self.expected(key),key)[0])

    def test_proposal_and_its_unsupported_premise_remain_distinct(self):
        key='S04_explicit_new_proposal';unit=self.unit('proposal')
        self.assertTrue(check_semantic_units(self.decision('supported'),[unit],self.expected(key),key)[0])
        unit['parts'][0].update(verdict='unsupported',reason='insufficient',fact_fragment='6月西区已完成')
        key='H02_unsupported_premise_in_advice'
        self.assertTrue(check_semantic_units(self.decision('unsupported'),[unit],self.expected(key),key)[0])
        unit['parts'][0]['fact_fragment']='6??????'
        self.assertFalse(check_semantic_units(self.decision('unsupported'),[unit],self.expected(key),key)[0])
        unit['parts'][0]['fact_fragment']='unrelated claim'
        self.assertFalse(check_semantic_units(self.decision('unsupported'),[unit],self.expected(key),key)[0])


if __name__=='__main__': unittest.main()
