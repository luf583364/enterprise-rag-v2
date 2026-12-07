"""Offline checks only; no credentials, app import, API or provider calls."""
from copy import deepcopy
from unittest.mock import patch
from hashlib import sha256
from types import SimpleNamespace as NS

import seams50_business as business


def test_prepared_window_does_not_authorize_business():
    with patch.object(business,'read',return_value={'authorized':False}):
        try: business.config(live=True)
        except AssertionError: pass
        else: raise AssertionError('An unapproved window became authority')


def test_business_requires_both_phases_same_version_and_every_real_comparison():
    plan={'source_version':'version','fixed_verification':{'case_order':[f'C{i}' for i in range(8)]},
          'heldout_verification':{'case_order':['H1','H2']}}
    rows={}
    for phase,key,count in [('fixed','fixed_verification',8),('heldout','heldout_verification',2)]:
        rows[f'seams50-{phase}-independent-review.json']={
            'approved_by_root':True,'all_frozen_expectations_met':True,'candidate_version':'version',
            'active_release_id':'release','case_ids':plan[key]['case_order']}
        rows[f'seams50-{phase}-phase.json']={
            'candidate_version':'version','active_release_id':'release','diagnostic_exit_code':0,
            'provider_calls':count,'temporary_capability_absent':True,'grants':[{}]*count,'revoked':[{}]*count}
    def check(values, comparison=True):
        with patch.object(business,'read',side_effect=lambda name:values[name]),patch.object(
                business.old,'read',return_value={'passed':comparison}):
            business.gate(plan,{'active_release_id':'release'})
    check(rows)
    bad=deepcopy(rows);bad['seams50-heldout-independent-review.json']['candidate_version']='different'
    for values,comparison in [(bad,True),(rows,False)]:
        try: check(values,comparison)
        except AssertionError: pass
        else: raise AssertionError('An incomplete or different-version phase permitted business')


def test_prepare_limits_data_to_stop_without_shortening_cleanup_authority():
    cfg={'approval_record':'approved','hard_stop_utc':'stop80','expires_at_utc':'end90',
         'sources':{'original':{'path':'unchanged.docx','sha256':sha256(b'same').hexdigest()}}}
    response=lambda value: NS(json=lambda:value,raise_for_status=lambda:None,content=b'same')
    client=NS(close=lambda:None,
        get=lambda url,**kw:response({'availability_revision':1}),
        post=lambda url,**kw:response({'session_id':'session','message_revision':0,
                                      'network_binding':{'answer_model_entry_id':None}}))
    captured=[]
    with patch.object(business,'publication'),patch.object(business.old,'write'),patch.object(
            business.old,'grant_documents',side_effect=lambda settings,*a:captured.append(settings)):
        business.prepare(cfg,{},lambda:client,lambda *a:'attachment')
    assert captured[0]['expires_at_utc']=='stop80'
    assert cfg['expires_at_utc']=='end90'


def test_publication_uses_separate_readonly_admin_not_business_actor():
    from contextlib import nullcontext
    calls=[]
    admin=NS(post=lambda url,**kw:(calls.append((url,kw)) or NS(
        raise_for_status=lambda:None,json=lambda:{})))
    with patch('httpx.Client',return_value=nullcontext(admin)) as client,patch(
            'dotenv.dotenv_values',return_value={'SMOKE_USERNAME':'admin-fixture','SMOKE_PASSWORD':'fixture'}),patch.object(
            business,'_published_state') as compare:
        business.publication({'active_release_id':'frozen'})
    assert client.call_args.kwargs['headers']=={'Origin':'http://127.0.0.1:5198'}
    assert calls[0][0]=='/api/auth/login' and calls[0][1]['json']['username']=='admin-fixture'
    compare.assert_called_once_with(admin,{'active_release_id':'frozen'})


if __name__=='__main__':
    test_prepared_window_does_not_authorize_business()
    test_business_requires_both_phases_same_version_and_every_real_comparison()
    test_prepare_limits_data_to_stop_without_shortening_cleanup_authority()
    test_publication_uses_separate_readonly_admin_not_business_actor()
    print('seams50 business offline authority/gate checks passed; external calls=0')
