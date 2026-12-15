"""One explicitly approved clean-session recheck; original cancelled attempt stays intact."""
from hashlib import sha256
from pathlib import Path
import sys

import seams52_business as previous

business=previous.business
ORIGINAL='dsh-comparison-seams52'
PREFIX=ORIGINAL+'-recheck'
read_original=business.read


def check_amendment():
    window=read_original('seams52-authorized-window.json')
    approval=read_original('seams52-business-recheck-approval.json')
    assert approval.get('authorized') is True and approval.get('approval_reference')
    assert approval['original_approval_reference']==window['approval_reference']
    assert approval['last_new_task_at']==window['last_new_task_at']
    assert approval['expires_at']==window['expires_at']
    assert approval['total_business_limit']==5 and approval['recheck_business_limit']==4
    assert approval['source_sha256']==business.old.SOURCES['original']
    assert approval.get('same_published_bindings') is True and approval.get('diagnostic_only') is True
    path=business.E/(ORIGINAL+'-batch-ledger.json')
    assert sha256(path.read_bytes()).hexdigest()==approval['original_ledger_sha256']
    original=business.old.read(path)
    assert original['business_started']==1 and len(original['requests'])==1
    item=original['requests'][0]
    assert item['case']=='1' and item.get('content_accepted') is False
    state=business.old.read(business.old.BASE/'ws/data/bounded-chat-runs'/item['run_id']/'state.json')
    assert state['status']=='cancelled' and not state.get('files')
    proof_path=business.E/(PREFIX+'-window.json')
    if proof_path.exists():
        proof=business.old.read(proof_path)
        if proof.get('documents'):
            original_proof=read_original(ORIGINAL+'-window.json')
            assert proof['documents']['original']['session']['session_id']!=original_proof['documents']['original']['session']['session_id']
    ledger=business.E/(PREFIX+'-batch-ledger.json')
    new=business.old.read(ledger) if ledger.exists() else {'business_started':0,'requests':[]}
    assert new['business_started']==len(new['requests']) and 0<=new['business_started']<=4
    assert original['business_started']+new['business_started']<=approval['total_business_limit']
    return approval,window,original,new


def read(name):
    if name=='seams52-authorized-window.json':
        approval,window,_,_=check_amendment()
        # Shared four-turn helper sees its own four-request allocation. The total
        # five-request bound is checked against the immutable original ledger.
        return {**window,'business_requests_limit':4,'approval_reference':approval['approval_reference']}
    if name=='seams52-acceptance-plan.json':
        return read_original('seams52-business-recheck-plan.json')
    return read_original(name)


def diagnostic_gate(plan, baseline):
    initial=read_original('seams52-acceptance-plan.json')
    previous.diagnostic_gate(initial,baseline)
    impact=read_original('seams52-business-recheck-impact-review.json')
    assert impact['approved_by_root'] is True and impact['verification_path_unchanged'] is True
    assert impact['baseline_candidate_version']==initial['source_version']
    assert impact['candidate_version']==plan['source_version']
    old={i['path']:i['sha256'] for i in initial['source_manifest'] if i['path'].startswith('apps/api/app/') and '/tests/' not in i['path']}
    new={i['path']:i['sha256'] for i in plan['source_manifest'] if i['path'].startswith('apps/api/app/') and '/tests/' not in i['path']}
    assert set(old)==set(new)
    assert set(impact['changed_source_paths'])=={path for path in old if old[path]!=new[path]}
    assert impact['changed_source_paths']
    cases=initial['fixed_verification']['case_order']+initial['heldout_verification']['case_order']
    assert set(impact['unaffected_case_ids'])==set(cases) and len(impact['unaffected_case_ids'])==10
    for name in ('seams52-acceptance-plan.json','seams52-results-independent-review.json'):
        assert impact['evidence_sha256'][name]==sha256((business.E/name).read_bytes()).hexdigest()
    approval,_,_,_=check_amendment()
    assert approval['candidate_version']==plan['source_version']
    assert approval['active_release_id']==baseline['active_release_id']
    # Formal release uses the original strict gate; this exception is diagnosis only.


def save_total():
    approval,_,original,new=check_amendment()
    business.old.write(business.E/(PREFIX+'-total-ledger.json'),{
        'original_started':original['business_started'],'recheck_started':new['business_started'],
        'business_started_total':original['business_started']+new['business_started'],'business_limit_total':5,
        'original_ledger':ORIGINAL+'-batch-ledger.json','original_ledger_sha256':approval['original_ledger_sha256'],
        'recheck_ledger':PREFIX+'-batch-ledger.json','approval_reference':approval['approval_reference'],
        'diagnostic_only':True,'cannot_release':True})


def main():
    business.BATCH='seams52';business.PREFIX=PREFIX;business.DIAGNOSTIC_ONLY=True
    business.read=read;business.gate=diagnostic_gate
    if len(sys.argv)>1 and sys.argv[1]=='check':
        business.main();return
    check_amendment()  # Before shared code can log in, upload, grant or dispatch.
    try: business.main()
    finally: save_total()


if __name__=='__main__': main()
