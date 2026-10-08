import assert from 'node:assert/strict';
import { mkdirSync, existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from '../apps/web/node_modules/@playwright/test/index.mjs';
import { createServer } from '../apps/web/node_modules/vite/dist/node/index.js';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = path.join(root, 'logs/compact-citations-20260911');
const drawerStyle = readFileSync(path.join(root, 'apps/web/src/views/DialogueView.vue'), 'utf8').split('<style scoped>')[1].split('</style>')[0].replace(/:deep\(([^)]+)\)/g, '$1');
const entry = `
import { createApp, h, ref } from 'vue';
import { createPinia } from 'pinia';
import ChatContainer from '/src/components/ChatContainer.vue';
import ChatEvidencePanel from '/src/components/chat-home/ChatEvidencePanel.vue';
import '/src/styles/tokens.css';
import '/src/styles/floatingDrawer.css';
const binding = { claim_ids: [], data_view_ids: [], comparison_matrix_ids: [], calculation_ids: [], limitation_ids: [], evidence_ids: [] };
const base = { binding, citation_ids: [], visibility: 'details' };
const citations = Array.from({length: 19}, (_, i) => ({ schema_version: 'citation-item.v2', citation_id: 'c'+i, evidence_id: 'e'+i, source_type: 'chunk', file_id: 'file-a', file_name: '7.22采购款.xlsx', page: 1, source_span: 'Sheet1!A'+(i+1)+':G'+(i+1), preview_text: '引用记录 '+(i+1)+'：'+ '该行包含成交方式、数量、销售单价、销售总额、采购单价、采购总额和交期；保留完整原文用于核对。'.repeat(6) }));
const limitations = ['本次使用的资料存在限制。', '现有证据只能支持部分要求。', '当前无法确认数据更新时间。', '部分资料未提供更新时间。', '本次未追加检索。', '数据来源未提供更新时间。'];
const model = { schema_version: 'answer-view-model.v1', view_model_id: 'demo', status: 'ready', locale: 'zh-CN', timezone: 'Asia/Shanghai', citations, artifacts: [], capabilities: [], reason_codes: [], blocks: [
 {...base, block_id:'intro', kind:'summary', order:0, headline:'查询结果', body:'以下为界面验证示例，引用保留 19 条原始记录。'},
 {...base, block_id:'limits', kind:'limitations', label:'限制说明', order:1, items:limitations.map((message,i)=>({limitation_id:'l'+i,code:'NOTICE_'+i,message,severity:'warning'}))},
 {...base, block_id:'sources', kind:'citations', label:'引用来源', order:2, display:'capsules'},
] };
const message = { id:'demo', role:'assistant', status:'complete', content:'', citations:[], table:null, answerView:model };
window.fixture = { model, original:JSON.stringify(model) };
const trace = { requestId:null, workspaceTraceId:null, sessionId:null, startedAt:null, context:null, route:null, retrieval:null, warnings:[], error:'', latencyMs:null };
createApp({ setup() { const selected=ref(null); return () => h('main', {}, [
 h(ChatContainer, { messages:[message], onOpenCitationSource:({citation, message:clicked}) => { if(clicked.id !== 'demo') throw Error('wrong message'); selected.value=citation.citation_id; } }),
 selected.value ? h('aside', {class:'evidence-column drawer-open workspace-drawer', role:'dialog', 'aria-label':'引用详情'}, [h('header', {class:'evidence-drawer-header workspace-drawer-header'}, [h('div', [h('h2','引用详情'),h('p','查看本次回答的来源与依据')]),h('button', {class:'drawer-close workspace-drawer-close',onClick:()=>selected.value=null,'aria-label':'关闭'}, '×')]),h('div',{class:'evidence-drawer-body'},[h(ChatEvidencePanel, {bound:true, knowledgeName:'测试', latestAssistant:message, trace, isStreaming:false, compact:true, selectedCitationId:selected.value})])]) : null,
]); } }).use(createPinia()).mount('#app');
`;
const server = await createServer({ root:path.join(root,'apps/web'), server:{host:'127.0.0.1',port:0}, plugins:[{
 name:'compact-citation-preview', resolveId(id){ if(id==='virtual:compact')return '\0compact'; }, load(id){if(id==='\0compact')return entry;},
 configureServer(vite){vite.middlewares.use('/__compact',async(_req,res)=>{res.setHeader('Content-Type','text/html');res.end(await vite.transformIndexHtml('/__compact',`<!doctype html><html lang="zh-CN"><meta name="viewport" content="width=device-width, initial-scale=1"><style>body{margin:0;background:#f3f2e9;font-family:system-ui}main{max-width:850px;margin:50px auto;padding:16px}${drawerStyle}</style><div id="app"></div><script type="module" src="/@id/virtual:compact"></script></html>`));});}
}] });
let browser;
try {
 await server.listen();
 const origin = 'http://127.0.0.1:'+server.httpServer.address().port;
 const edge = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
 browser = await chromium.launch({headless:true,...(existsSync(edge)?{executablePath:edge}:{})});
 const page = await browser.newPage();
 const errors=[]; page.on('pageerror',error=>errors.push(error.message));
 await page.route('**/*',route=>route.request().url().startsWith(origin+'/')&&!new URL(route.request().url()).pathname.startsWith('/api/')?route.continue():route.abort());
 mkdirSync(output,{recursive:true});
 for(const width of [1440,1920,390]){
  await page.setViewportSize({width,height:960}); await page.goto(origin+'/__compact');
  const capsule=page.locator('.citation-capsules button'); await capsule.waitFor();
  assert.equal(await capsule.count(),1);
  assert.equal(await page.locator('.limitation-list').isVisible(),false);
  assert.equal(await page.locator('.limitation-summary').count(),1);
  await page.screenshot({path:path.join(output,'compact-'+width+'.png')});
  await page.locator('.limitation-details summary').focus(); await page.keyboard.press('Enter');
  assert.equal(await page.locator('.limitation-list li').count(),6);
  assert.equal(await page.locator('.limitation-list').isVisible(),true);
  await page.locator('.limitation-details summary').click();
  await capsule.focus(); await page.keyboard.press('Enter');
  await page.getByRole('dialog',{name:'引用详情'}).waitFor();
  assert.equal(await page.locator('.source-row').count(),1);
  assert.equal(await page.locator('.source-detail-list details').count(),19);
  assert.equal(await page.locator('.citation-full-text').first().isVisible(),false);
  assert.match(await page.locator('.source-detail-list').innerText(),/Sheet1!A19:G19/);
  const drawer = await page.getByRole('dialog',{name:'引用详情'}).boundingBox();
  assert(drawer.y>=16 && drawer.y+drawer.height<=944 && drawer.x>=12 && drawer.x+drawer.width<=width-12);
  const headingBefore=await page.locator('.evidence-drawer-header').boundingBox();
  await page.screenshot({path:path.join(output,'drawer-'+width+'.png')});
  await page.locator('.citation-detail summary').first().click();
  assert.equal(await page.locator('.citation-full-text').first().isVisible(),true);
  assert(await page.evaluate(()=>document.querySelector('.citation-full-text').textContent===window.fixture.model.citations[0].preview_text));
  await page.locator('.evidence-panel').evaluate(el=>el.scrollTop=el.scrollHeight);
  assert.deepEqual(await page.locator('.evidence-drawer-header').boundingBox(),headingBefore);
  await page.locator('.citation-detail').last().scrollIntoViewIfNeeded();
  assert.equal(await page.locator('.citation-detail').last().isVisible(),true);
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  assert(await page.evaluate(()=>JSON.stringify(window.fixture.model)===window.fixture.original));
  console.log('PASS',width,'one capsule, compact notice, 19 expandable citations, full text intact, floating drawer gaps and fixed header, no overflow or mutation');
 }
 assert.deepEqual(errors,[]);
} finally {await browser?.close();await server.close();}
