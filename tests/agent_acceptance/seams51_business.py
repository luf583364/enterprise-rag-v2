"""Thin v3 business adapter; every prerequisite is accepted with its actual version."""
from hashlib import sha256

import seams50_business as business
from semantic_focus46_execute import load_repair_suite


def gate(plan, baseline, *, batch="seams51", require_all=True):
    read, old = business.read, business.old
    review = read(batch+'-results-independent-review.json')
    assert review['approved_by_root'] is True
    if require_all:
        assert review['all_frozen_expectations_met'] is True
    else:
        assert review['diagnostic_only'] is True and review['cannot_release'] is True
        assert review['controls_reviewed'] is True
    assert review['candidate_version']==plan['source_version']
    assert review['active_release_id']==baseline['active_release_id']
    expected=plan['fixed_verification']['case_order']+plan['heldout_verification']['case_order']
    cases=review['cases']
    assert len(cases)==len(expected)==10 and {c['case_id'] for c in cases}==set(expected)
    repair=None
    if any(c['phase']=='repair' for c in cases):
        repair_receipt=read(batch+'-repair-phase.json')
        assert repair_receipt['repair_manifest_sha256']==plan['repair_manifest_sha256']
        repair=repair_receipt['repair_manifest']
        load_repair_suite(repair)
        assert repair['candidate_version']==plan['source_version']
        assert review['source_impact_review']['approved_by_root'] is True
        assert review['source_impact_review']['changed_source_paths']==repair['changed_source_paths']
        assert review['source_impact_review']['impact_by_case']==repair['impact_by_case']
    checked={}
    verdicts=[]
    for case in cases:
        phase=case['phase']
        assert phase in {'fixed','heldout','repair'}
        if phase not in checked:
            receipt=read(f'{batch}-{phase}-phase.json')
            summary=old.read(old.BASE/f'{batch}-{phase}'/'run-summary.json')
            count=len(repair['case_ids']) if phase=='repair' else 8 if phase=='fixed' else 2
            limit=20 if phase=='repair' else count*2
            assert receipt['diagnostic_exit_code']==0 and count<=receipt['provider_calls']<=limit
            assert receipt['active_release_id']==baseline['active_release_id']
            assert receipt['temporary_capability_absent'] and len(receipt['grants'])==len(receipt['revoked'])==count
            assert summary['all_cases_evaluated'] is True
            checked[phase]=receipt
        receipt=checked[phase]
        assert case['candidate_version']==receipt['candidate_version']
        key=case['case_id']
        if phase!='repair':
            assert key in plan['fixed_verification' if phase=='fixed' else 'heldout_verification']['case_order']
        if repair:
            assert (phase=='repair')==(repair['impact_by_case'][key]=='affected')
        if case['candidate_version']!=plan['source_version']:
            assert repair and repair['impact_by_case'][key]=='unaffected'
            assert case['reuse_rationale'] and case['unaffected_source_reviewed'] is True
        else:
            assert phase=='repair' or case['candidate_version']==plan['source_version']
        comparison=old.BASE/f'{batch}-{phase}'/(key+'-comparison.json')
        assert sha256(comparison.read_bytes()).hexdigest()==case['comparison_sha256']
        result=old.read(comparison)
        verdicts.append(result['passed'] is True)
        if require_all:
            assert result['passed'] is True
        elif result['passed'] is not True:
            from semantic_focus46_execute import may_continue_case
            assert may_continue_case(result.get('category'),result.get('actual',{}))
        required={key+'.jsonl',key+'-http.json','model-wire.jsonl','run-summary.json'}
        assert required<=case['evidence_sha256'].keys()
        for name,digest in case['evidence_sha256'].items():
            path=(comparison.parent/name).resolve()
            assert path.is_relative_to(comparison.parent.resolve())
            assert sha256(path.read_bytes()).hexdigest()==digest
    assert review['all_frozen_expectations_met'] is all(verdicts)


def main():
    business.BATCH='seams51'
    business.PREFIX='dsh-comparison-seams51'
    business.gate=gate
    business.main()


if __name__=='__main__': main()
