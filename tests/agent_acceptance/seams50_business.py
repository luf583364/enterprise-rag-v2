"""Thin four-turn driver over existing real API, ledger, artifact and cleanup tools."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import sys

import dsh_comparison_acceptance as old

BATCH = 'seams50'
PREFIX = 'dsh-comparison-'+BATCH
DIAGNOSTIC_ONLY = False
E = old.EVIDENCE
FLASH = '1d0dc86f81a945d68b192061378e651e'


def read(name):
    return old.read(E/name)


def gate(plan, baseline):
    for phase, key, count in [('fixed','fixed_verification',8), ('heldout','heldout_verification',2)]:
        review = read(f'{BATCH}-{phase}-independent-review.json')
        receipt = read(f'{BATCH}-{phase}-phase.json')
        assert review['approved_by_root'] is True and review['all_frozen_expectations_met'] is True
        assert review['candidate_version'] == plan['source_version'] == receipt['candidate_version']
        assert review['active_release_id'] == baseline['active_release_id'] == receipt['active_release_id']
        assert review['case_ids'] == plan[key]['case_order']
        assert receipt['diagnostic_exit_code'] == 0 and count <= receipt['provider_calls'] <= count*2
        assert receipt['temporary_capability_absent'] and len(receipt['grants']) == len(receipt['revoked']) == count
        for case in plan[key]['case_order']:
            assert old.read(old.BASE/f'{BATCH}-{phase}'/(case+'-comparison.json'))['passed'] is True


def config(*, live):
    window = read(BATCH+'-authorized-window.json')
    assert window['authorized'] is True and window['approval_reference']
    assert window['business_requests_limit'] == 4 and window['verification_calls_limit'] == 20
    plan = read(BATCH+'-acceptance-plan.json')
    baseline = read(BATCH+'-active-bindings.json')
    source = next(item for item in plan['documents'] if 'answer' in item['purposes'])
    assert source['sha256'] == old.SOURCES['original']
    cfg = dict(prefix=PREFIX, approval_record=window['approval_reference'], actor_id=old.ACTOR,
        approved_at_utc=window['approved_at'], hard_stop_utc=window['last_new_task_at'],
        expires_at_utc=window['expires_at'], business_limit=4, per_request_seconds=None,
        model_entry_id=FLASH, destination_id='deepseek-official', sources={'original':{
            'path':str(old.ROOT/source['path']), 'sha256':source['sha256']}}, verification_budget='published')
    if BATCH in {'seams54', 'seams55'}:
        assert plan['acceptance_batch'] == BATCH
        assert set(plan['purpose_destinations']) == {'answer','attachment_analysis'}
        cfg['purpose_destinations'] = plan['purpose_destinations']
    if DIAGNOSTIC_ONLY:
        assert window.get('business_diagnostic_only') is True
        assert plan['conditional_business'].get('diagnostic_only') is True
        cfg.update(diagnostic_only=True,cannot_release=True)
    if live:
        assert window['status'] not in {'closed','closed_after_failure'} and not window['status'].startswith('closed_')
        now=datetime.now(timezone.utc)
        start,stop,end=(datetime.fromisoformat(window[k]) for k in ('approved_at','last_new_task_at','expires_at'))
        assert start <= now < stop < end and (end-start).total_seconds() <= 90*60
        gate(plan,baseline)
        assert sha256(Path(cfg['sources']['original']['path']).read_bytes()).hexdigest() == source['sha256']
        loaded=read(PREFIX+'-loaded-proof.json')
        assert Path(loaded['cwd']).resolve() == (old.BASE/'ws').resolve()
        cfg['owned_api_pid']=loaded['pid']
        assert type(loaded['pid']) is int
        modules=loaded['modules']
        if isinstance(modules,list): modules={m['module']:m for m in modules}
        for item in plan['source_manifest']:
            path=item['path']
            if not path.startswith('apps/api/app/') or '/tests/' in path: continue
            module=path.removeprefix('apps/api/').removesuffix('.py').replace('/','.')
            entry=modules[module];actual=(old.BASE/'ws'/path).resolve()
            assert Path(entry['path']).resolve() == actual and entry['sha256'] == item['sha256']
            assert sha256(actual.read_bytes()).hexdigest() == item['sha256']
    return cfg,plan,baseline


def publication(baseline):
    import httpx
    from dotenv import dotenv_values
    env=dotenv_values(old.BASE/'ws/.env')
    with httpx.Client(base_url='http://127.0.0.1:5128',trust_env=False,timeout=30,
                      headers={'Origin':'http://127.0.0.1:5198'}) as admin:
        old.checked(admin.post('/api/auth/login',json={'username':env['SMOKE_USERNAME'],'password':env['SMOKE_PASSWORD']}))
        _published_state(admin,baseline)


def _published_state(client, baseline):
    state=old.checked(client.get('/api/model-access/v1/state'))
    assert state['active_release_id']==baseline['active_release_id'] and state['activation_revision']==baseline['activation_revision']
    release=old.checked(client.get('/api/model-access/v1/releases/'+state['active_release_id']))
    if BATCH in {'seams54', 'seams55'}:
        from coverage48_authorized import approved_verifier_binding
        approved_verifier_binding(release, read(BATCH+'-acceptance-plan.json'))
    bindings=[]
    for purpose in ('answer','attachment_analysis'):
        binding=next(b for b in release['purpose_bindings'] if b['purpose_id']==purpose and b['network_mode']=='connected')
        model=next(m for m in release['models'] if m['model_entry_id']==binding['model_entry_id'])
        bindings.append({k:binding[k] for k in ('purpose_id','network_mode','timeout_seconds','max_output_tokens')} |
                        {k:model.get(k) for k in ('model_id','reasoning_effort')})
        if purpose=='answer': assert binding['model_entry_id']==FLASH
    assert bindings==baseline['bindings']


def prepare(cfg,baseline,login,upload):
    proof_path=E/(PREFIX+'-window.json');ledger_path=E/(PREFIX+'-batch-ledger.json')
    labels={'diagnostic_only':True,'cannot_release':True} if DIAGNOSTIC_ONLY else {}
    proof={'approval_record':cfg['approval_record'],'grants':[],'documents':{},**labels}
    old.write(ledger_path,{'business_started':0,'business_limit':4,'requests':[],**labels},exclusive=True)
    old.write(proof_path,proof,exclusive=True)
    with closing(login()) as employee:
        publication(baseline)
        available=old.checked(employee.get('/api/model-access/v1/availability'))
        session=old.checked(employee.post('/api/sessions',json={'session_type':'dialogue','title':PREFIX,
            'network_preference':{'contract_version':'network-policy.v1','answer_method':'cloud',
                'expected_availability_revision':available['availability_revision']}}))
        assert session['message_revision']==0 and session['network_binding']['answer_model_entry_id'] in (None,FLASH)
        source=cfg['sources']['original'];ref=upload(employee,PREFIX,Path(source['path']),session)
        content=employee.get('/api/chat/attachments/'+ref+'/content',params={'session_id':session['session_id']})
        content.raise_for_status();assert sha256(content.content).hexdigest()==source['sha256']
        proof['documents']['original']={'session':session,'attachment_ref':ref,'source':source}
        old.write(proof_path,proof)
        old.grant_documents({**cfg,'expires_at_utc':cfg['hard_stop_utc']},employee,proof,proof_path,('original',))


def accept(case, review_path, plan, baseline):
    review=old.read(review_path)
    if DIAGNOSTIC_ONLY:
        assert review.get('diagnostic_only') is True and review.get('cannot_release') is True
    with old.ledger_lock(PREFIX):
        ledger_path=E/(PREFIX+'-batch-ledger.json');ledger=old.read(ledger_path)
        request=next(item for item in ledger['requests'] if item['case']==case)
        assert review['approved_by_root'] is True and review['content_accepted'] is True
        assert review['case']==case and review['run_id']==request['run_id']
        assert review['candidate_version']==plan['source_version'] and review['active_release_id']==baseline['active_release_id']
        assert review['source_sha256']==old.SOURCES['original']
        required={PREFIX+'-'+case+suffix+'.json' for suffix in ('','-state','-downloads','-history')}
        assert required <= review['evidence_sha256'].keys()
        if case in ('2','3'):
            downloads=read(PREFIX+'-'+case+'-downloads.json')
            assert downloads and all(item['status']==200 and item['sheets'] for item in downloads)
            for item in downloads:
                artifact=Path(item['path']).resolve()
                assert artifact.is_relative_to(E.resolve())
                assert review['evidence_sha256'][artifact.name] == item['sha256'] == sha256(artifact.read_bytes()).hexdigest()
        for name,digest in review['evidence_sha256'].items():
            path=(E/name).resolve();assert path.is_relative_to(E.resolve())
            assert sha256(path.read_bytes()).hexdigest()==digest
        assert review['findings'] and review['unresolved_failures']==[]
        if DIAGNOSTIC_ONLY:
            request.update(diagnostic_only=True,cannot_release=True)
        request.update(content_accepted=True,review=str(review_path),review_sha256=sha256(review_path.read_bytes()).hexdigest())
        old.write(ledger_path,ledger)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=('check','prepare','request','accept','cleanup'))
    parser.add_argument('--case',choices=('1','2','3','4'));parser.add_argument('--review',type=Path)
    args=parser.parse_args()
    if args.command=='check':
        print('Offline entry ready; no authority inferred and no HTTP performed');return
    cfg,plan,baseline=config(live=args.command in {'prepare','request','accept'})
    if args.command=='accept':
        assert args.case and args.review;accept(args.case,args.review,plan,baseline);return
    sys.argv=[sys.argv[0],PREFIX]
    from dsh_comparison_baseline import login,inspect_result,PROMPTS
    from client import upload
    import dsh_comparison_query as transport
    assert plan['conditional_business']['prompts']==[*PROMPTS,old.FILE_FLOW_TEXT_PROMPT]
    if args.command=='prepare': prepare(cfg,baseline,login,upload)
    elif args.command=='request':
        assert args.case
        publication(baseline)
        if DIAGNOSTIC_ONLY:
            from seams52_business import inspect_diagnostic_result
            inspect_result=inspect_diagnostic_result
        old.request(cfg,args.case,login,inspect_result,transport,PROMPTS)
    else:
        ledger=read(PREFIX+'-batch-ledger.json')
        with closing(login()) as employee:
            for item in ledger['requests']:
                response=employee.get('/api/chat/agent-runs/'+item['run_id'])
                if response.status_code==404: continue
                state=old.checked(response)
                if state['status'] in ('accepted','running','recovering'):
                    cancelled=employee.post('/api/chat/agent-runs/'+item['run_id']+'/cancel')
                    assert cancelled.status_code in (200,409)
        old.cleanup(cfg,login)


if __name__=='__main__': main()
