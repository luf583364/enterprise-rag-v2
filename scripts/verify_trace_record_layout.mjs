import assert from 'node:assert/strict';
import { existsSync, mkdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from '../apps/web/node_modules/@playwright/test/index.mjs';
import { createServer } from '../apps/web/node_modules/vite/dist/node/index.js';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = path.join(root, 'logs/trace-record-layout-20260911');
const answer = '完整回答开始\n' + '| FOB宁波 | 56 | 1315 | 73640 | 1313 | 73528 | 2026-05-31 |\n'.repeat(80) + '完整回答结束';
const records = Array.from({ length: 20 }, (_, index) => ({
 request_id: 'layout-'+index, ts:'2026-09-11T06:00:00Z', route:'doc', query_type:'order_by_brand_with_long_metadata',
 standalone_query:`请求 ${index}：`+'查询订单、销售记录及相关信息。'.repeat(25), actor_display_name:'很长的账号名称用于检验文本边界', actor_department:'信息技术与业务数据管理部',
 latency_ms:22421, table_fact_hits:0, vector_hits:19, rerank_hits:19, refused:false, reason_codes:[], schema_version:6,
 kb_id:null, db_query_id:null, answer_preview:answer,
}));
records.push(
 {...records[0],request_id:'layout-20',standalone_query:'普通请求用于验证全部队列',route:'chat',latency_ms:10},
 {...records[0],request_id:'layout-21',standalone_query:'历史补录用于验证全部队列',record_source:'session_history',latency_ms:0},
);
const snapshot = {
 schema_version:'operation-snapshot.v1',request_id:'layout-0',trace_id:'layout-0',generated_at:'2026-09-11T06:00:00Z',overall_status:'partial',
 runtime:{release_id:'release-demo',configuration_version:null,capability_registry_version:null,data_profile_version:null,source_binding_version:null,policy_snapshot_version:null,index_versions:[]},
 stages:['query_routing','execution','evidence','analysis','delivery'].map((layer,index)=>({layer,status:index<3?'succeeded':'not_recorded',authority:index<3?'primary':'none',source_kinds:index<3?['runtime_span']:[],duration_ms:index<3?5000:null,artifact_refs:[],reason_codes:['SOURCE_NOT_RECORDED'],metrics:[{name:['routing.goal_count','execution.node_count','evidence.item_count','analysis.verified_claim_count','delivery.block_count'][index],value:19,unit:'count'}]})),
 availability:['query_log','audit','runtime_span','evidence_store'].map(source_kind=>({source_kind,status:source_kind==='query_log'?'available':'not_recorded',reason_codes:['SOURCE_NOT_RECORDED']})),
 audit_summary:{record_count:0,allowed_count:0,denied_count:0,failed_count:0,reason_codes:[]},
};
const entry = `import {createApp} from 'vue'; import {createPinia} from 'pinia';
import {createRouter,createMemoryHistory} from 'vue-router';
import ConsoleLayout from '/src/modules/console/layout/ConsoleLayout.vue';
import TracesPage from '/src/modules/console/pages/TracesPage.vue';
import AppSelect from '/src/components/ui/AppSelect.vue';
import '/src/styles/tokens.css'; import '/src/modules/console/styles/console.css';
const router=createRouter({history:createMemoryHistory(),routes:[{path:'/',component:TracesPage}]});
createApp(ConsoleLayout).use(router).use(createPinia()).component('AppSelect',AppSelect).mount('#app');`;
const server=await createServer({root:path.join(root,'apps/web'),server:{host:'127.0.0.1',port:0},plugins:[{
 name:'trace-layout-check',resolveId(id){if(id==='virtual:trace-layout')return '\0trace-layout';},load(id){if(id==='\0trace-layout')return entry;},
 configureServer(vite){vite.middlewares.use('/__trace-layout',async(_req,res)=>{res.setHeader('Content-Type','text/html');res.end(await vite.transformIndexHtml('/__trace-layout',`<!doctype html><html lang="zh-CN"><meta name="viewport" content="width=device-width, initial-scale=1"><style>*{box-sizing:border-box}body{margin:0;font-family:system-ui;background:#f4f3eb}#app{margin-left:var(--workspace-sidebar-w,240px)}</style><div id="app"></div><script type="module" src="/@id/virtual:trace-layout"></script></html>`));});}
}]});
let browser;
try {
 await server.listen();const origin='http://127.0.0.1:'+server.httpServer.address().port;
 const edge='C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
 browser=await chromium.launch({headless:true,...(existsSync(edge)?{executablePath:edge}:{})});
 const page=await browser.newPage();const errors=[];page.on('pageerror',err=>errors.push(err.message));
 await page.route('**/*',async route=>{
  const url=new URL(route.request().url()); if(url.origin!==origin)return route.abort();
  const json=body=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(body)});
  if(url.pathname==='/api/observability/queries')return json(records);
  if(url.pathname==='/api/observability/query-actors')return json([]);
  if(url.pathname==='/api/admin/operations/requests/layout-0')return json(snapshot);
  if(/^\/api\/observability\/queries\/layout-\d+$/.test(url.pathname)){
   const record=records.find(item=>url.pathname.endsWith('/'+item.request_id));
   return json({query:record,audit:[],conversation:{question:record.standalone_query,answer:answer+'\n'+record.request_id}});
  }
  if(url.pathname.startsWith('/api/'))return route.fulfill({status:404,contentType:'application/json',body:JSON.stringify({detail:{code:'operation_snapshot_not_found'}})});
  return route.continue();
 });
 mkdirSync(output,{recursive:true});
 for(const [width,height] of [[3840,2160],[2560,1440],[1920,1080],[1536,864],[1440,900],[1024,768]]){
  await page.setViewportSize({width,height});await page.goto(origin+'/__trace-layout');
  const card=page.locator('.conversation-panel');const toggle=card.locator('button');
  await page.waitForFunction(()=>document.querySelector('.conversation-answer')?.textContent.endsWith('layout-0'));
  await page.locator('.span-panel .snapshot').waitFor();
  assert.equal(await page.locator('.table-wrap').count(),0);
  const layout=await page.evaluate(()=>{
   const panels=[...document.querySelectorAll('.trace-workbench > .panel')].map(el=>{const r=el.getBoundingClientRect();return {top:r.top,bottom:r.bottom,height:r.height,width:r.width};});
   const content=document.querySelector('.content'),page=document.querySelector('.traces-page');
   return {panels,width:page.getBoundingClientRect().width,available:content.clientWidth-parseFloat(getComputedStyle(content).paddingLeft)-parseFloat(getComputedStyle(content).paddingRight),overflow:document.documentElement.scrollWidth>innerWidth};
  });
  assert(Math.abs(layout.width-layout.available)<2,'Page should use available shell width');
  assert.equal(layout.overflow,false,'Page must not overflow horizontally');
  if(width>1500){
   assert(layout.panels.every(p=>Math.abs(p.top-layout.panels[0].top)<1&&Math.abs(p.bottom-layout.panels[0].bottom)<1),'Three panels must align');
  } else if(width>1280){
   assert.equal(layout.panels[0].height,layout.panels[1].height);
   assert(layout.panels[2].top>=layout.panels[0].bottom);
  } else {
   assert(layout.panels[1].top>=layout.panels[0].bottom&&layout.panels[2].top>=layout.panels[1].bottom);
  }
  assert(await page.locator('.span-panel').evaluate(el=>getComputedStyle(el).overflowY==='auto'));
  await page.locator('.trace-workbench').screenshot({path:path.join(output,'responsive-workbench-'+width+'.png')});
  await page.locator('.span-panel').screenshot({path:path.join(output,'snapshot-only-'+width+'.png')});
  assert.equal(await toggle.getAttribute('aria-expanded'),'false');
  assert.equal(Math.round((await card.boundingBox()).height),300);
  await card.screenshot({path:path.join(output,'record-collapsed-'+width+'.png')});
  await toggle.focus();await page.keyboard.press('Enter');
  assert.equal(await toggle.getAttribute('aria-expanded'),'true');
  assert.equal(await page.locator('.conversation-answer').textContent(),answer+'\nlayout-0');
  assert(await page.locator('.conversation-content').evaluate(el=>getComputedStyle(el).overflowY==='auto' && el.scrollHeight>el.clientHeight));
  await page.locator('.conversation-content').evaluate(el=>el.scrollTop=el.scrollHeight);
  await card.screenshot({path:path.join(output,'record-expanded-'+width+'.png')});
  const rows=page.locator('.request-row');assert.equal(await rows.count(),20);
  for(let index=0;index<3;index++){
   const row=rows.nth(index);await row.scrollIntoViewIfNeeded();const before=await row.boundingBox();await row.hover();
   assert.deepEqual(await row.boundingBox(),before);
   assert(await row.evaluate(el=>{const r=el.getBoundingClientRect();return [...el.querySelectorAll('strong,span,b')].every(child=>{const c=child.getBoundingClientRect();return c.left>=r.left&&c.right<=r.right+1&&c.top>=r.top&&c.bottom<=r.bottom+1;});}));
  }
  await rows.nth(1).click();
  await page.waitForFunction(()=>document.querySelector('.conversation-answer')?.textContent.endsWith('layout-1'));
  await page.locator('.legacy-chain').waitFor();
  assert.equal(await toggle.getAttribute('aria-expanded'),'false');
  assert.equal(Math.round((await card.boundingBox()).height),300);
  assert(await page.locator('.request-list').evaluate(el=>getComputedStyle(el).overflowY==='auto' && el.scrollHeight>el.clientHeight));
  await page.locator('.request-panel').screenshot({path:path.join(output,'queue-'+width+'.png')});
  const all=page.getByRole('button',{name:/^全部请求 \d+/});
  const anomalies=page.getByRole('button',{name:/^异常请求 \d+/});
  await all.focus();await page.keyboard.press('Enter');
  assert.equal(await all.getAttribute('aria-pressed'),'true');
  assert.equal(await rows.count(),22);
  assert((await page.locator('.conversation-answer').textContent()).endsWith('layout-1'));
  const history=page.locator('.request-row').filter({hasText:'历史补录用于验证全部队列'});
  assert.equal(await history.locator('b').innerText(),'耗时未知');await history.click();
  await page.waitForFunction(()=>document.querySelector('.conversation-answer')?.textContent.endsWith('layout-21'));
  const search=page.getByPlaceholder('账号 / 部门 / 问题 / 回答 / 请求 ID');
  await search.fill('普通请求用于验证');assert.equal(await rows.count(),1);
  await anomalies.click();assert.equal(await rows.count(),0);
  assert.match(await page.locator('.request-empty').innerText(),/没有异常请求/);
  await search.fill('不存在的请求');await all.click();assert.equal(await rows.count(),0);
  assert.match(await page.locator('.request-empty').innerText(),/没有符合筛选条件/);
  await search.fill('');assert.equal(await rows.count(),22);
  await page.locator('.request-panel').screenshot({path:path.join(output,'all-requests-'+width+'.png')});
  console.log('PASS',width,'anomaly/all switch, normal and historical selection, search and empty states, no duplicate table, preview layout retained');
 }
 assert.deepEqual(errors,[]);
} finally {await browser?.close();await server.close();}
