"""Apply the user's isolated test-only role increment and exact attachment grants."""
from contextlib import closing
from datetime import datetime,UTC,timedelta
from pathlib import Path
import json
import httpx
from dotenv import dotenv_values
from client import ROOT,save

BASE=ROOT/'tests/dsh_comparison_runtime'
GRANTS='/api/admin/network-policy/egress-grants'
REASON='负责人明确授权本轮独立测试身份管理单个测试文档的DeepSeek外发许可；不得用于共享或业务资料'
PURPOSES={'answer','attachment_analysis','query_understanding','query_rewrite','question_decompose'}


def setup_role():
    env=dotenv_values(BASE/'ws/.env')
    employee=json.loads((ROOT/'tests/ca27/credentials.json').read_text())
    with httpx.Client(base_url='http://127.0.0.1:5128',trust_env=False,timeout=30,
                      headers={'Origin':'http://127.0.0.1:5198'}) as c:
        c.post('/api/auth/login',json=employee).raise_for_status()
        me=c.get('/api/auth/me');me.raise_for_status();user=me.json()['user_id']
        c.post('/api/auth/logout').raise_for_status()
        c.post('/api/auth/login',json={'username':env['SMOKE_USERNAME'],'password':env['SMOKE_PASSWORD']}).raise_for_status()
        before=c.get(f'/api/admin/users/{user}/roles');before.raise_for_status()
        save('dsh-comparison-permissions-before',before.json())
        roles=c.get('/api/admin/roles');roles.raise_for_status()
        role=next((r for r in roles.json()['items'] if r['key']=='dsh-comparison-egress'),None)
        if role is None:
            r=c.post('/api/admin/roles',json={'key':'dsh-comparison-egress','name':'DSH对照临时资料许可管理',
                'description':'仅本次隔离测试文档；不向业务角色增权','capability_keys':['network.egress_grant.manage'],'reason':REASON})
            r.raise_for_status();role=r.json()
        assignment=c.post(f'/api/admin/users/{user}/roles',json={'role_id':role['id'],'expected_role_version':role['version'],
            'valid_until':(datetime.now(UTC)+timedelta(hours=8)).isoformat(),'reason':REASON})
        assignment.raise_for_status()
        after=c.get(f'/api/admin/users/{user}/roles');after.raise_for_status()
        assert set(after.json()['capabilities'])-set(before.json()['capabilities'])=={'network.egress_grant.manage'}
        save('dsh-comparison-permissions-after',{'roles':after.json(),'assignment':assignment.json(),
             'rollback':{'method':'DELETE','path':f'/api/admin/users/{user}/roles/{role["id"]}',
                         'body':{'expected_role_version':role['version'],'reason':'本轮隔离测试结束，撤销临时许可管理能力'}}})
        print('Added exactly network.egress_grant.manage to isolated test identity')


def grant_attachment(c,ref,name):
    result=c.get(GRANTS+'/source',params={'source_kind':'attachment','source_id':'original:'+ref})
    result.raise_for_status();source=result.json()['source']
    recipients=c.get(GRANTS+'/recipients');recipients.raise_for_status()
    choices=recipients.json()['items']
    matches=[r for r in choices if 'deepseek' in json.dumps(r).lower()]
    assert len(matches)==1,matches
    dest=matches[0]
    grants=[]
    for purpose in sorted(PURPOSES):
        body={'source_kind':'attachment','source_id':source['source_id'],'source_version':source['version'],
              'content_hash':source['content_hash'],'destination_id':dest['destination_id'],
              'destination_revision':dest['destination_revision'],'purpose':purpose,'reason':REASON,
              'expires_at':(datetime.now(UTC)+timedelta(hours=8)).isoformat()}
        r=c.post(GRANTS,json=body);r.raise_for_status();grants.append(r.json())
    save(name+'-exact-grants',{'source':source,'recipient':dest,'grants':grants,
                              'rollback':'PATCH each grant_id with expected_revision and status REVOKED'})


if __name__=='__main__':setup_role()
