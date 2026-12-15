// Synthetic browser acceptance data only. No live API is called.
import { readFileSync } from 'node:fs';
import ts from '../../apps/web/node_modules/typescript/lib/typescript.js';

// Reuse the existing, contract-tested BI fixture builders.
const source = readFileSync(new URL('../../apps/web/e2e/sales-bi.spec.ts', import.meta.url), 'utf8');
const builders = source.slice(source.indexOf('const rule ='), source.indexOf('async function authenticate'));
const { rule, summaryAnswerView } = new Function(ts.transpileModule(builders + '\nreturn { rule, summaryAnswerView };', { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText)();
const iconSource = readFileSync(new URL('../../apps/web/e2e/provider-icons-preview.mjs', import.meta.url), 'utf8');
const modelFixtures = new Function(iconSource.slice(iconSource.indexOf('const providerNames ='), iconSource.indexOf('const entry =')) + '\nreturn fixtures;')();
const at = '2026-10-22T00:00:00Z';
const buyer = { key:'1'.repeat(24), name:'SYNTHETIC BUYER · 示例采购方', identity_basis:'id',logistics_hint:true,records:12,first_date:'2026-01-03',last_date:'2026-10-15',active_months:2,supplier_count:2,
 months:[{month:'2026-01',records:5},{month:'2026-10',records:7}],
 evidence:[{record_id:'synthetic-001',source_index:0,date:'2026-10-15',supplier:'示例供应方',product:'原料候选',description:'SYNTHETIC RESIN',hs_code:'390210',bill:'TEST-001'}] };
export function themeFixtureFor(path, method, input, capabilities) {
 if(path.startsWith('/api/model-access/v1/'))return modelFixtures[path.replace('/api/model-access/v1','')];
 if(path==='/api/auth/me')return {user_id:'theme-fixture-user',username:'ui-preview',display_name:'示例管理员',status:'ACTIVE',is_active:true,role:'admin',roles:[],must_change_password:false,email:'preview@example.test',timezone:'Asia/Shanghai',language:'zh-CN'};
 if(['/api/auth/me/activity','/api/auth/me/sessions','/api/admin/capabilities'].includes(path))return [];
 if(['/api/reports/tasks','/api/reports/export-jobs','/api/reports/analysis-outputs','/api/report-schedules'].includes(path))return {items:[]};
 if(path==='/api/reports/center')return {items:[],page:1,page_size:12,total_groups:0,total_versions:0,integrity_failure_count:0};
 if(path==='/api/admin/roles')return {archive_enabled:true,items:[{id:'synthetic-role',key:'preview',name:'示例角色',description:'界面验收示例',type:'CUSTOM',status:'DISABLED',protected:false,version:1,capability_count:0,member_count:0,created_by:'synthetic',created_at:'2026-10-22T00:00:00Z',updated_at:'2026-10-22T00:00:00Z',archived_at:null,actions:{archive:{allowed:false},restore:{allowed:false},delete:{allowed:false}}}]};
 if(path==='/api/admin/roles/synthetic-role')return themeFixtureFor('/api/admin/roles').items[0];
 if(path==='/api/admin/roles/synthetic-role/capabilities')return {role:themeFixtureFor('/api/admin/roles').items[0],capabilities:[]};
 if(path==='/api/admin/roles/synthetic-role/users')return {items:[],total:0};
 if(path==='/api/admin/entity-registry')return {runtime_state:null,preview:{validation:{valid:true,blocking_issues:[],warnings:[]},active_release_id:null,active_release_version:null,added_entity_ids:['synthetic-entity'],changed_entity_ids:[],removed_entity_ids:[]}};
 if(path==='/api/admin/entity-registry/entities')return [{entity_id:'synthetic-entity',revision:1,canonical_name:'界面验收示例实体',entity_type:'example',aliases:[{value:'示例别名'}],source_bindings:[],enabled:false,created_at:at,updated_at:at}];
 if(['/api/admin/entity-registry/binding-options','/api/admin/entity-registry/binding-sources','/api/admin/entity-registry/releases'].includes(path))return [];
 if(path==='/api/admin/authorization/reviews')return {findings:[],summary:{BLOCKER:0,HIGH:0,WARNING:0,INFO:0},evaluated_revision:1,evaluated_at:at};
 if(path==='/api/admin/authorization/cutover-readiness')return {status:'NOT_READY',runtime_mode:'shadow',blocker_codes:['SYNTHETIC_PREVIEW'],high_impact_count:0,unexpected_count:0,evaluated_revision:1,evaluated_at:at};
 if(path==='/api/admin/knowledge-bases/runtime')return {generatedAt:at,source:'runtime_state',persistenceBackend:'synthetic',embeddingModel:'synthetic',embeddingFingerprint:'synthetic',kpis:{totalKnowledgeBases:1,healthyKnowledgeBases:0,indexingKnowledgeBases:0,attentionDocuments:1},knowledgeBases:[{kbId:'synthetic-kb',name:'界面验收知识库',ownerActorId:null,ownerDisplayName:null,registryCollection:'synthetic',activeCollection:'synthetic',stagingCollection:'synthetic',health:'attention',healthNote:'仅用于检查异常状态的演示数据',fileCount:1,readyFileCount:0,processingFileCount:0,attentionFileCount:1,activeChunkCount:0,storedChunkCount:0,uniqueChunkCount:0,createdAt:at,updatedAt:at,documents:[{jobId:'synthetic-job',fileId:'synthetic-file',filename:'界面验收示例.pdf',contentType:'application/pdf',contentHash:null,status:'failed',stage:'preview',progress:0,enabled:false,error:'示例异常状态，未执行数据处理',createdAt:at,updatedAt:at,activeChunkCount:0,storedChunkCount:0,uniqueChunkCount:0,collectionStats:[],dataState:'failed',retrievable:false}],indexes:[]}]};
 if(path==='/api/admin/policies')return {overview:{roleCount:1,policyCount:1,protectedDatasourceCount:1,deniedRecentCount:0,deniedWindowDays:7},roles:[{role:'preview',label:'示例角色',userCount:1,activeUserCount:1,allowedQueryCount:1,restrictedFieldCount:1,isBuiltin:false}],rowFilters:[{queryId:'synthetic-query',queryType:'示例查询',datasource:'synthetic-source',column:'example_field',expression:'示例范围'}],fieldPolicies:[{queryId:'synthetic-query',datasource:'synthetic-source',field:'example_field',kind:'masked',roles:['preview']}],datasources:[{name:'synthetic-source',dialect:'示例',hostMasked:'不可连接',status:'disabled'}]};
 if(path==='/api/auth/me/access-context')return {user_id:'theme-fixture-user',status:'ACTIVE',roles:[],capabilities,authorization_revision:1};
 if(path==='/api/auth/me/preferences')return {default_kb_id:null,page_size:20,streaming_output:true};
 if(path==='/api/report-notifications')return {items:[],unread_count:0};
 if(path==='/api/data/query-rules')return ['sales_amount_total','sales_order_count','shipment_count','delivery_quantity_total'].map(rule);
 if(['/api/data/sales/query','/api/data/logistics/query'].includes(path)&&method==='POST'){
   const view=summaryAnswerView();
   if(path.includes('logistics')){
     const quantity=input.rule_id==='delivery_quantity_total';
     const values=quantity?['120.5','164.05','150']:['56','58','60'];
     const unit=quantity?'tonne':'count',label=quantity?'示例配送量':'示例发货票数';
     const grid=view.blocks.find(b=>b.kind==='metric_grid');
     grid.items=[{...grid.items[0],metric_id:input.rule_id,label,value:values[0],formatted_value:values[0],unit}];
     const chart=view.blocks.find(b=>b.kind==='chart');chart.categories=['2025-01','2025-02','2025-03'];chart.series[0].values=values;chart.series[0].label=label;chart.title=label;chart.unit=unit;
     const table=view.blocks.find(b=>b.kind==='data_table');table.columns[1].column_id=input.rule_id;table.columns[1].label=label;
     table.rows=values.map((v,i)=>({...table.rows[0],row_id:'row-'+i,cells:[{...table.rows[0].cells[0],value:chart.categories[i],formatted_value:chart.categories[i]},{...table.rows[0].cells[1],column_id:input.rule_id,value:v,formatted_value:v}]}));
     table.row_count=table.preview_row_count=3;
   }
   return {...input,schema_version:path.includes('logistics')?'logistics-data-result.v1':'sales-data-result.v1',source_id:'synthetic-lf',request_id:'synthetic-query',trace_id:'synthetic-query',answer_view:view};
 }
 if(path==='/api/data/foreign-trade/snapshot')return {request_id:'test',trace_id:'test',snapshot:{
   schema_version:'foreign-trade-snapshot.v1',source_id:'foreign_trade_local',source_file:'SYNTHETIC_DATA.json',source_sha256:'a'.repeat(64),rule_hash:'b'.repeat(64),snapshot_id:'c'.repeat(64),
   generated_at:'2026-10-22T08:00:00Z',records:12,period_start:'2026-01-03',period_end:'2026-10-15',
   cohorts:['raw_material_candidate','finished_product_candidate','review_required','outside_pp_default'].map((id,i)=>({id,label:['原料候选','制品候选','待复核','默认范围外'][i],records:i?0:12,missing_date:0,missing_buyer:0,buyer_count:i?0:1,repeat_buyers:i?0:1,displayed_buyers:i?0:1,buyers:i?[]:[buyer],months:i?[]:buyer.months,countries:[]})),
   limitations:['界面验收示例，未连接真实业务数据。']}};
}

