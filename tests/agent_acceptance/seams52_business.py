"""Isolated business diagnostics are distinct from formal release acceptance."""
from hashlib import sha256
from pathlib import Path
import sys

import seams50_business as business
from seams51_business import gate as results_gate

LABELS={'diagnostic_only':True,'cannot_release':True}


def diagnostic_gate(plan, baseline):
    results_gate(plan,baseline,batch='seams52',require_all=False)


def inspect_diagnostic_result(client, name, wire, current):
    """Keep actual artifact bytes; mark collected evidence and artifact sidecars."""
    from dsh_comparison_baseline import inspect_result
    try:
        inspect_result(client,name,wire,current)
    finally:
        evidence=business.E
        for suffix in ('','-state','-runs','-history','-downloads'):
            path=evidence/(name+suffix+'.json')
            if not path.exists(): continue
            value=business.old.read(path)
            if isinstance(value,dict): value.update(LABELS)
            elif isinstance(value,list):
                for item in value:
                    item.update(LABELS)
                    if suffix=='-downloads' and item.get('path'):
                        artifact=Path(item['path']).resolve()
                        assert artifact.is_relative_to(evidence.resolve())
                        business.old.write(artifact.with_suffix(artifact.suffix+'.diagnostic.json'),{
                            **LABELS,'artifact':artifact.name,'sha256':sha256(artifact.read_bytes()).hexdigest()})
            business.old.write(path,value)
        business.old.write(evidence/(name+'-diagnostic.json'),{
            **LABELS,'case_prefix':name,'note':'Independent isolated business diagnosis; not release acceptance.'})


def release_acceptance_gate(plan, baseline):
    """Read-only formal checks; never publish or remove diagnostic markings."""
    results_gate(plan,baseline,batch='seams52',require_all=True)
    review=business.read('seams52-release-independent-review.json')
    assert review.get('approved_by_root') is True and review.get('all_user_tasks_passed') is True
    assert review.get('candidate_version')==plan['source_version']
    assert review.get('active_release_id')==baseline['active_release_id']
    assert review.get('release_acceptance_reviewed') is True
    ledger=business.read('dsh-comparison-seams52-batch-ledger.json')
    assert ledger.get('diagnostic_only') is True and ledger.get('cannot_release') is True
    assert ledger['business_started']==4 and len(ledger['requests'])==4
    assert {item['case'] for item in ledger['requests']}=={'1','2','3','4'}
    for item in ledger['requests']:
        assert item.get('content_accepted') is True and item.get('cannot_release') is True
        path=Path(item['review']).resolve()
        assert path.is_relative_to(business.E.resolve())
        digest=sha256(path.read_bytes()).hexdigest()
        assert review['business_review_sha256'][item['case']]==digest==item['review_sha256']
        content=business.old.read(path)
        assert content['run_id']==item['run_id'] and content['content_accepted'] is True
        assert content['candidate_version']==plan['source_version']
        assert content['active_release_id']==baseline['active_release_id']
        assert content.get('diagnostic_only') is True and content.get('cannot_release') is True
        assert content['findings'] and content['unresolved_failures']==[]
        for name,expected in content['evidence_sha256'].items():
            evidence=(business.E/name).resolve()
            assert evidence.is_relative_to(business.E.resolve())
            assert sha256(evidence.read_bytes()).hexdigest()==expected


def main():
    business.BATCH='seams52'
    business.PREFIX='dsh-comparison-seams52'
    business.DIAGNOSTIC_ONLY=True
    business.gate=diagnostic_gate
    if len(sys.argv)>1 and sys.argv[1]=='release-check':
        _,plan,baseline=business.config(live=False)
        release_acceptance_gate(plan,baseline)
        print('Formal evidence checks passed; publication still requires the existing release approval.')
    else:
        business.main()


if __name__=='__main__': main()
