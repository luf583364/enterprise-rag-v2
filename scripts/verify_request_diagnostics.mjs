/** Real diagnostics page, synthetic API results; no shared API, login or model calls. */
import assert from 'node:assert/strict';
import { mkdirSync, writeFileSync } from 'node:fs';
import { createServer as createSocketServer } from 'node:net';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { chromium, expect } from '../apps/web/node_modules/@playwright/test/index.mjs';
import { createServer } from '../apps/web/node_modules/vite/dist/node/index.js';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = path.join(root, 'logs/diagnostic-reasons-browser');
mkdirSync(output, { recursive: true });
const base = { request_id:'synthetic-failure', ts:'2026-10-25T09:01:24Z', route:'route_guard', query_type:'route_terminal',
 actor_username:'synthetic-admin', kb_id:null, db_query_id:null, latency_ms:13937, table_fact_hits:0, vector_hits:0, rerank_hits:0,
 refused:true, disposition:'reject', terminal_stage:'analysis', authorization_outcome:'full', execution_invoked:true, retrieval_invoked:true,
 reason_codes:['ATTACHMENT_PRIMARY_ANALYSIS_FAILED','MODEL_SOURCE_ATTACHMENT_BINDINGS_LIMIT_EXCEEDED'],
 standalone_query:'合成附件：分析工作计划', answer_preview:'附件分析未完成', schema_version:6 };
const records = [base, {...base, request_id:'synthetic-history', ts:'2026-10-24T09:01:24Z', standalone_query:'历史记录：具体原因未采集', reason_codes:['ATTACHMENT_PRIMARY_ANALYSIS_FAILED']},
 {...base, request_id:'synthetic-denied', ts:'2026-10-23T09:01:24Z', standalone_query:'合成附件：云端许可拒绝', reason_codes:['ATTACHMENT_SOURCE_EGRESS_DENIED']}];
function snapshot(record) {
 return { schemaVersion:'operation-snapshot.v1', requestId:record.request_id, generatedAt:record.ts,
 overallStatus:record.request_id==='synthetic-denied'?'refused':'failed', runtime:{indexVersions:[]},
 availability:[], auditSummary:{recordCount:0,allowedCount:0,deniedCount:0,failedCount:0,reasonCodes:[]},
 stages:['query_routing','execution','evidence','analysis','delivery'].map(layer=>({layer,
 status:layer==='analysis'?(record.request_id==='synthetic-denied'?'rejected':'failed'):layer==='delivery'?'not_applicable':'limited',
 authority:'legacy',sourceKinds:['query_log'],durationMs:null,metrics:[],artifactRefs:[],
 reasonCodes:layer==='analysis'?record.reason_codes:layer==='execution'?['EXECUTION_INVOKED_OUTCOME_NOT_RECORDED']:['SOURCE_NOT_RECORDED']})) };
}
const api = `const rows=${JSON.stringify(records)}; const snapshots=${JSON.stringify(records.map(snapshot))};
export async function getTraceQueries(){return rows.slice()}; export async function getQueryActors(){return []};
export async function getQueryDetail(id){return {query:rows.find(r=>r.request_id===id),audit:[],conversation:null}};
export async function getOperationSnapshot(id){return snapshots.find(r=>r.requestId===id)};
export async function getOperationReview(){throw Error('No synthetic review')};
export function isConsoleApiError(){return false}; export async function downloadOperationDiagnostic(){};`;
const entry = `import {createApp} from 'vue'; import TracesPage from '/src/modules/console/pages/TracesPage.vue';
import AppSelect from '/src/components/ui/AppSelect.vue';
import '/src/styles/tokens.css'; import '/src/styles/themes.css'; import '/src/modules/console/styles/console.css';
createApp(TracesPage).component('AppSelect',AppSelect).mount('#app');`;
const server = await createServer({root:path.join(root,'apps/web'), server:{host:'127.0.0.1',port:0,open:false},
 plugins:[{name:'diagnostic-fixture',enforce:'pre',
 resolveId(id){if(id==='virtual:diagnostic-ui')return '\0diagnostic-ui';
  if(id==='@/modules/console/api'||id.replaceAll('\\','/').endsWith('/src/modules/console/api'))return '\0diagnostic-api';},
 load(id){if(id==='\0diagnostic-ui')return entry;if(id==='\0diagnostic-api')return api;},
 configureServer(vite){vite.middlewares.use('/__diagnostic-fixture',(_req,res)=>{
  res.setHeader('Content-Type','text/html');res.end('<!doctype html><html lang="zh-CN"><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1"><style>body{margin:0;padding:24px;background:#faf9f6;color:#293331;font-family:Arial,sans-serif}</style><div id="app" class="console-page"></div><script type="module" src="/@id/virtual:diagnostic-ui"></script></html>');});}}]});
let browser; const errors=[]; const checks=[];
try {
 const reservation=createSocketServer();
 await new Promise((resolve,reject)=>{reservation.once('error',reject);reservation.listen(0,'127.0.0.1',resolve);});
 const port=reservation.address().port;
 await new Promise(resolve=>reservation.close(resolve));
 await server.listen(port);
 browser=await chromium.launch({headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1100}});
 page.on('pageerror',error=>errors.push(error.message));
 const origin=`http://127.0.0.1:${port}`;
 await page.route('**/*',route=>{
  const url=new URL(route.request().url());
  return url.origin===origin&&!url.pathname.startsWith('/api/')?route.continue():route.abort();
 });
 await page.goto(`${origin}/__diagnostic-fixture`);
 const summary=page.getByRole('region',{name:'失败原因与处理事实'});
 await expect(summary).toBeVisible();
 await expect(page.locator('.hero-main')).toContainText('附件来源绑定数量超过允许上限');
 await expect(summary).toContainText('授权通过');
 await expect(page.locator('.stage-detail')).toContainText('附件来源绑定数量超过允许上限');
 checks.push('Specific failure and invocation facts visible without expanding details; failed stage selected');
 await page.locator('.diagnostic-hero').screenshot({path:path.join(output,'failure-summary.png')});
 await page.locator('.stage-rail button').filter({hasText:'执行'}).click();
 await expect(page.locator('.stage-detail')).toContainText('已调用执行');
 await page.locator('.request-row').filter({hasText:'历史记录'}).click();
 await expect(page.locator('.hero-main')).toContainText('未采集可展示的具体根因');
 await expect(page.locator('.hero-main')).not.toContainText('来源绑定数量超过');
 checks.push('Historical record does not inherit another request cause; stage switching works');
 await page.locator('.request-row').filter({hasText:'云端许可拒绝'}).click();
 await expect(summary).toContainText('权限或资料许可拒绝');
 await expect(page.locator('.stage-detail')).toContainText('许可不可用或已到期');
 checks.push('Permission refusal remains distinct from runtime failure');
 await page.setViewportSize({width:390,height:844});
 await summary.scrollIntoViewIfNeeded();
 assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'mobile horizontal overflow');
 await page.screenshot({path:path.join(output,'mobile.png')});
 assert.deepEqual(errors,[]);
 checks.push('Mobile has no horizontal overflow and no browser runtime errors');
 writeFileSync(path.join(output,'result.json'),JSON.stringify({scope:'synthetic UI only; real page, fake API',checks,errors},null,2));
 console.log(JSON.stringify({output,checks}));
} finally {await browser?.close();await server.close();}
