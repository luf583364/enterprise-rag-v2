"""Publish the user's existing DeepSeek Flash binding only in isolated 5128."""
from contextlib import closing
import json
from pathlib import Path
import sys
import httpx
from dotenv import dotenv_values
from client import ROOT, save

BASE=ROOT/'tests/dsh_comparison_runtime'
MODEL='1d0dc86f81a945d68b192061378e651e'
PREFIX='/api/model-access/v1'
RECORD='dsh-comparison-model-noocr'
CHANGED={'answer','question_decompose','query_rewrite','conversation_title','query_understanding',
         'workspace_intent','attachment_analysis','analysis_planning'}


def pick(value, fields):return {k:value[k] for k in fields if k in value}


def projection(value):
    return {**pick(value,['release_id','revision','base_release_id','purpose_bindings']),
            'connections':[pick(c,['connection_id','display_name','base_url','provider_key','adapter_id']) for c in value['connections']],
            'models':[pick(m,['model_entry_id','model_id','connection_id','revision']) for m in value['models']]}


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    env=dotenv_values(BASE/'ws/.env')
    with httpx.Client(base_url='http://127.0.0.1:5128',timeout=120,trust_env=False,
                      headers={'Origin':'http://127.0.0.1:5198'}) as c:
        c.post('/api/auth/login',json={'username':env['SMOKE_USERNAME'],'password':env['SMOKE_PASSWORD']}).raise_for_status()
        def call(method,path,body=None):
            r=c.request(method,PREFIX+path,json=body)
            if not r.is_success:raise RuntimeError(str(r.status_code)+' '+r.text)
            return r.json()
        state=call('GET','/state');draft=call('GET','/draft')
        save(RECORD+'-before',{'state':state,'draft':projection(draft)})
        connections=[]
        for conn in draft['connections']:
            models=[]
            for model in draft['models']:
                if model['connection_id']!=conn['connection_id']:continue
                item=pick(model,['model_entry_id','model_id','display_name','model_kind','capabilities'])
                item['metadata_provenance']=pick(model['metadata_provenance'],['source','source_ref'])
                models.append(item)
            connections.append({'connection_id':conn['connection_id'],
                'input':pick(conn,['display_name','provider_key','adapter_id','service_kind','base_url','destination_id','destination_revision','logo_asset_id']),
                'credential':{'action':'retain'},'models':models})
        bindings=[]
        for b in draft['purpose_bindings']:
            if b['purpose_id']=='ocr':continue
            b=pick(b,['purpose_id','network_mode','model_entry_id','timeout_seconds','max_output_tokens'])
            if b['purpose_id'] in CHANGED and b['network_mode']=='connected':b['model_entry_id']=MODEL
            bindings.append(b)
        body={'schema_version':'model-access.v1','expected_revision':draft['revision'],
              'connections':connections,'purpose_bindings':bindings,
              'search_service':pick(draft['search_service'],['connection_id','adapter_id','timeout_seconds','max_results','max_page_bytes','max_total_bytes','max_pages']) if draft['search_service'] else None}
        draft=call('PUT','/draft',body)
        validation=call('POST','/draft/validate',{'schema_version':'model-access.v1','expected_revision':draft['revision']})
        save(RECORD+'-validation-before',validation)
        for issue in validation['issues']:
            if issue['code']!='MODEL_TEST_REQUIRED':raise RuntimeError(json.dumps(issue))
            if issue['field_path']=='search_service':
                conn=next(x for x in draft['connections'] if x['connection_id']==draft['search_service']['connection_id'])
                result=call('POST','/connection-tests',{'schema_version':'model-access.v1','connection_id':conn['connection_id'],
                    'connection_revision':conn['revision']})
                save(RECORD+'-probe-search-service',result)
                print('Probe search_service',result['status'],flush=True)
                assert result['status']=='passed',result
                continue
            index=int(issue['field_path'].split('.')[1]);b=draft['purpose_bindings'][index]
            m=next(m for m in draft['models'] if m['model_entry_id']==b['model_entry_id'])
            conn=next(x for x in draft['connections'] if x['connection_id']==m['connection_id'])
            result=call('POST','/connection-tests',{'schema_version':'model-access.v1','connection_id':conn['connection_id'],
                'connection_revision':conn['revision'],'model_id':m['model_id'],'purpose_id':b['purpose_id']})
            save(RECORD+'-probe-'+b['purpose_id'],result)
            print('Probe',b['purpose_id'],result['status'],flush=True)
            assert result['status']=='passed',result
        validation=call('POST','/draft/validate',{'schema_version':'model-access.v1','expected_revision':draft['revision']})
        save(RECORD+'-validation-after',validation)
        assert validation['status']=='ready',validation
        result=call('POST','/releases',{'schema_version':'model-access.v1','expected_draft_revision':draft['revision'],
            'expected_activation_revision':state['activation_revision'],'change_reason':'用户明确授权本轮DSH同模型真实对照，仅5128独立测试实例绑定既有deepseek-flash'})
        save(RECORD+'-after',{'state':result['state'],'release':projection(result['release']),
                            'limitation':'OCR purpose unbound: this text DOCX/XLSX comparison does not offer image OCR.'})
        print('Published isolated DeepSeek Flash binding',result['state']['active_release_id'])


if __name__=='__main__':main()
