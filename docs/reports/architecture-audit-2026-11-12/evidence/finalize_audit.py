"""Assemble audit indexes and compare source bytes; writes only this report directory."""
import collections
import csv
import datetime
import hashlib
import json
from pathlib import Path
import re

ROOT=Path(__file__).resolve().parents[4]
OUT=Path(__file__).resolve().parent.parent
def read(name): return json.loads((OUT/name).read_text(encoding='utf-8-sig'))
def save(name,obj): (OUT/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf8')


def main():
    baseline=read('baseline.json'); drift=[]; checked=0
    for r in baseline['source_hashes']:
        p=ROOT/r['path']
        if not p.exists(): drift.append(dict(path=r['path'],status='missing_since_baseline',baseline_sha256=r['sha256']));continue
        current=hashlib.sha256(p.read_bytes()).hexdigest();checked+=1
        if current!=r['sha256']:
            drift.append(dict(path=r['path'],status='changed_by_other_work_not_this_audit',baseline_sha256=r['sha256'],current_sha256=current,baseline_size=r['size'],current_size=p.stat().st_size))
    save('evidence/source-drift.json',dict(baseline_id=baseline['baseline_id'],checked_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),checked=checked,changes=drift,limits='Hash snapshots do not recover old bytes or identify author; no files restored. Runtime module identity remains unconfirmed.'))
    inv=read('inventory.json'); ca=read('evidence/chat-artifact-inventory.json'); rd=read('evidence/runtime-data-inventory.json'); fe=read('evidence/frontend-inventory.json')
    rd_symbols=read('evidence/runtime-data-symbols.json')
    deep={(r['source'],r['symbol']):r.get('card') for r in ca['items'] if r.get('mapped')}
    deep.update({(r['source'],r['symbol']):'functions/runtime-data.md' for r in rd_symbols})
    for name in ('get_retrieval_preview_index','run_retrieval_preview'): deep[('apps/api/app/api/knowledge_base_retrieval_preview.py',name)]='functions/retrieval-preview.md'
    for row in inv['items']:
        if row['category']=='api' and (row['path'],row['symbol']) in deep:
            row.update(mapped=True,core_card=deep[(row['path'],row['symbol'])],chain='See referenced core card',unknown='Source boundary mapped; live authorized end-to-end request not exercised by this audit')
        if row['category']=='api' and not row.get('live_route'):
            if '/tests/' in row['path']: row.update(usage_status='excluded_test_fixture',unknown='Explicit test-only fake route; not a production API')
            else: row.update(usage_status='conditional_cli_subapplication',unknown='CLI embedding app; current listener/activation not proved')
    inv['supplemental_catalogs']={
        'frontend':dict(path='evidence/frontend-inventory.json',data=fe),
        'runtime_data':dict(path='evidence/runtime-data-inventory.json',data=rd),
        'chat_artifacts':dict(path='evidence/chat-artifact-inventory.json',data=ca),
        'expanded_frontend_routes':dict(path='evidence/frontend-route-map.json',data=read('evidence/frontend-route-map.json'))}
    inv['metadata']['supplement_policy']='Catalog namespaces overlap semantic entities; preserve independent denominators and history, never sum to a percentage.'
    inv['metadata']['live_api_crosscheck']='evidence/api-route-crosscheck.json'
    inv['metadata']['core_cards']='functions/'
    save('inventory.json',inv)
    cols=['catalog','id','category','path','line','name','usage_status','chain','evidence_status','mapped','unknown']
    with (OUT/'inventory.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=cols,extrasaction='ignore');w.writeheader()
        for r in inv['items']:w.writerow(dict(catalog='whole-source',**r))
        for label,rows in [('frontend',fe['rows']),('runtime-data',rd['items']),('chat-artifact',ca['items'])]:
            for r in rows:
                w.writerow(dict(catalog=label,id=r['id'],category=r['category'],path=r.get('source',r.get('file',r.get('path'))),line=r.get('line'),name=r.get('symbol',r.get('name')),usage_status=r.get('use_status',r.get('status')),chain=r.get('chains',r.get('chain')),evidence_status=r.get('evidence_status'),mapped=r.get('mapped',False),unknown=r.get('unknown',r.get('unresolved'))))
    scenarios=read('scenarios.json')
    states={
        'S01':('controlled_local_result','evidence/retrieval-readonly-replay.json','Current planner/store and selected pure preview bodies, no API/session/DOM'),
        'S02':('controlled_local_result','evidence/retrieval-readonly-replay.json','Same release/full-name control, no live API'),
        'S03':('controlled_local_result','evidence/retrieval-readonly-replay.json','Same release/subsidiary control, no live API'),
        'S04':('blocked_authenticated_runtime','evidence/historical-provider-crosscheck.json','No authorized browser session available in tool context; MCP exposes metadata GET only. Historical provider result is not current run.'),
        'S05':('blocked_authenticated_runtime','functions/chat-artifacts.md','No available authenticated isolated chat session; existing shared instance has concurrent runs. No production session minted.'),
        'S06':('blocked_authenticated_runtime','functions/chat-artifacts.md','Same condition as S05; no model call or mock business acceptance'),
        'S07':('current_state_observed_transition_unverified','evidence/mcp-pdf-jobs.json','Catalog/release/index identity checked read-only; did not upload/publish or execute historical job'),
        'S08':('blocked_complete_artifact_trace','evidence/runtime-logs-selected.json','Existing projections lack a complete input/verified output/file/hash/download trace; source mapped, no new user data execution'),
        'S09':('blocked_dependency','functions/frontend-state-stream.md','No same-baseline authenticated S05/S08 run available to revise and reopen'),
        'S10':('controlled_defect_reproduced','evidence/frontend-parser-probe.json','4 pure parser stimuli; standard comment heartbeat and split comment reject, controls pass; no live request correlation'),
        'S11':('historical_partial_runtime','evidence/database-query-history.json','Existing db log entries are older than current source and lack row-level provenance; live DB numeric acceptance unavailable'),
        'S12':('blocked_no_isolated_owned_run','functions/frontend-state-stream.md','No isolated owned long-running task for safe cancellation; other tasks not interrupted')}
    # Restore intended Unicode scenario text after detecting a PowerShell stdin encoding loss.
    intended=[
        ('介绍一下东华能源？','同一发布母公司原文应可见；追踪候选、排序、摘录'),
        ('介绍一下东华能源股份有限公司。','同发布全称对照，母公司原文可追溯'),
        ('介绍一下东华能源（茂名）碳纤维有限公司。','子公司对照，不被母公司规则覆盖'),
        ('介绍一下东华能源？ [hybrid]','相同发布权限、真实向量链、API与DOM一致'),
        ('写一段简短的欢迎词。','普通写作不误当业务事实拒绝'),
        ('介绍一下东华能源？ [formal chat]','检索证据到最终答案和引用同一request'),
        ('现有pdf发布与最近ChangeJob核对','succeeded与active release区别可追踪'),
        ('已有附件处理、生成文件、预览下载记录','源文件到操作、产物hash与授权下载一致'),
        ('基于上一轮缩短输出并重开会话','history/revision/产物版本一致'),
        ('start → : keep-alive → done','标准SSE注释心跳不阻断done'),
        ('已有真实数据库查询记录','来源/权限/数值/终态可追踪，不以mock验收'),
        ('取消一个已有长任务的语义检查','取消请求、执行停止、UI停止分别有证据')]
    for s,(query,expectation) in zip(scenarios['scenarios'],intended,strict=True):
        s['input']=query; s['expectation']=expectation
        s['status'],s['evidence'],s['limitation']=states[s['id']];s['complete_live_trace']=False
    scenarios['counting']='All attempted reproductions count; metadata GET probes are separate and never business successes.'
    scenarios['encoding_correction']='Intended Chinese inputs were damaged by PowerShell stdin encoding in the initial manifest; restored during validation from the recorded task/scenario specification. Executed retrieval script was UTF-8 and used the intended original queries.'
    scenarios['accounting']=dict(new_business_http_requests=0,new_model_calls=0,local_retrieval_queries=3,pure_parser_inputs=4,conservatively_counted_reproduction_inputs=7,max_allowed=16,failed_inputs_counted=2,retries=0,metadata_probes='separately in HTTP/MCP evidence; not business success',protocol_probe_preceded_manifest_freeze=True,process_note='S10 opportunistic pure parser probe was executed before manifest freeze, then registered transparently; S01-S03 executed after freeze. No replay rerun to disguise order.')
    assert len(scenarios['scenarios'])==12 and scenarios['accounting']['conservatively_counted_reproduction_inputs']<=16
    save('scenarios.json',scenarios)
    with (OUT/'scenarios.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['id','chain','input','expectation','method','status','evidence','limitation','complete_live_trace']);w.writeheader();w.writerows(scenarios['scenarios'])
    cards={p.name:len(re.findall(r'^### F-',p.read_text('utf8'),re.M)) for p in (OUT/'functions').glob('*.md')}
    cross=read('evidence/api-route-crosscheck.json')['summary']
    coverage=dict(baseline_id=baseline['baseline_id'],denominator_policy='Separate source declarations, semantic function mapping, runtime schema matches and executed traces; unknowns never counted as understood.',
        whole_source=inv['metadata']['counts'],api=dict(**cross,deep_core_endpoints=sum(i['category']=='api' and i['mapped'] for i in inv['items']),authorized_live_end_to_end=0),
        frontend=read('evidence/frontend-review-check.json')['coverage'],runtime_data=read('evidence/runtime-data-coverage.json'),chat_artifacts=ca['coverage'],
        grouped_cards=cards,total_grouped_cards=sum(cards.values()),runtime_scenarios=dict(denominator=12,controlled_local=4,current_state_only=1,historical_partial=1,blocked=6,complete_current_authenticated_e2e=0),
        source_drift=drift,all_items_registered_is_not_semantic_completion=True)
    save('coverage.json',coverage)
    # Manual architecture edges supplement import syntax; every source points to a reviewed file.
    relations=read('relations.json');relations=[r for r in relations if r.get('catalog')!='reviewed-core']
    edges=[
        ('apps/api/app/main.py','apps/api/app/api/chat.py','static_router_registration','F-CA-01'),
        ('apps/api/app/main.py','apps/api/app/application/bootstrap/container.py','dynamic_dependency_injection','F-RD-01'),
        ('apps/api/app/application/bootstrap/container.py','apps/api/app/application/knowledge_base/retrieval_service.py','dynamic_assembly','F-P2-18'),
        ('apps/web/src/components/KnowledgeRetrievalPreview.vue','apps/api/app/api/knowledge_base_retrieval_preview.py','http_contract','F-P2-02'),
        ('apps/api/app/api/knowledge_base_retrieval_preview.py','apps/api/app/application/knowledge_base/knowledge_base_retrieval_preview.py','symbol_call','F-P2-03'),
        ('apps/api/app/application/knowledge_base/knowledge_base_retrieval_preview.py','apps/api/app/application/knowledge_base/retrieval_service.py','symbol_call','F-P2-06'),
        ('apps/api/app/application/knowledge_base/retrieval_service.py','apps/api/app/domain/retrieval/planner.py','symbol_call','F-P2-07'),
        ('apps/api/app/domain/retrieval/planner.py','apps/api/app/infrastructure/vector/sqlite_store.py','injected_protocol_call','F-P2-09'),
        ('apps/api/app/infrastructure/vector/sqlite_store.py','data/app.db','data_read','evidence/retrieval-readonly-replay.json'),
        ('apps/web/src/stores/dialogue.ts','apps/web/src/api/business.ts','symbol_call','F-FE-09'),
        ('apps/web/src/api/business.ts','apps/web/src/api/chat.ts','symbol_call','F-FE-10'),
        ('apps/api/app/application/orchestration/bounded_agent_online.py','apps/web/src/utils/sseParser.ts','event_handoff','evidence/frontend-parser-probe.json'),
        ('apps/api/app/api/chat.py','apps/api/app/application/orchestration/bounded_agent_online.py','symbol_call','F-CA-02'),
        ('apps/api/app/application/orchestration/bounded_agent_online.py','apps/api/app/infrastructure/storage/bounded_agent_runs.py','state_read_write','F-CA-02'),
        ('apps/api/app/application/orchestration/bounded_chat_agent.py','apps/api/app/application/conversation/chat_service.py','delegated_runtime_call','F-CA-04'),
        ('apps/api/app/application/ingestion/index_rebuild_service.py','data/knowledge_base_candidate_indexes','data_read_write','F-RD-09')]
    for source,target,kind,evidence in edges:
        assert (ROOT/source).exists() and (ROOT/target).exists(),(source,target)
        relations.append(dict(catalog='reviewed-core',source=source,target=target,target_path=target,kind=kind,evidence=evidence,evidence_status='controlled_runtime' if evidence.endswith('.json') else 'source_confirmed'))
    save('relations.json',relations)
    with (OUT/'relations.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['source','target','kind','line','evidence_status','target_path','evidence'],extrasaction='ignore');w.writeheader();w.writerows(relations)
    print(json.dumps(dict(cards=cards,deep_api=coverage['api']['deep_core_endpoints'],source_files_checked=checked,drift=drift),ensure_ascii=True))


if __name__=='__main__':main()
