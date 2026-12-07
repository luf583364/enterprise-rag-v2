// Actual Vue components, isolated synthetic responses. No backend or cloud requests.
import { createRequire } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { resolve } from 'node:path';
import { mkdir, writeFile } from 'node:fs/promises';
import assert from 'node:assert/strict';

const root = fileURLToPath(new URL('../', import.meta.url));
const web = resolve(root, 'apps/web');
const require = createRequire(resolve(web, 'package.json'));
const { chromium } = require('playwright');
const { createServer } = await import(pathToFileURL(resolve(web, 'node_modules/vite/dist/node/index.js')));
const vue = (await import(pathToFileURL(resolve(web, 'node_modules/@vitejs/plugin-vue/dist/index.mjs')))).default;
const out = resolve(root, 'tests/ui-design-20261109');
await mkdir(out, { recursive: true });
const entry = `
import {createApp,h,ref} from 'vue'; import {createPinia} from 'pinia';
import {createRouter,createMemoryHistory} from 'vue-router';
import AppShell from '/src/components/AppShell.vue';
import ConsoleLayout from '/src/modules/console/layout/ConsoleLayout.vue';
import TracesPage from '/src/modules/console/pages/TracesPage.vue';
import DataServicesPage from '/src/modules/console/pages/DataServicesPage.vue';
import NotificationsView from '/src/views/NotificationsView.vue';
import LoginView from '/src/views/LoginView.vue';
import DocumentAssociationEditor from '/src/modules/console/components/DocumentAssociationEditor.vue';
import AppSelect from '/src/components/ui/AppSelect.vue';
import AppDatePicker from '/src/components/ui/AppDatePicker.vue';
import {useAuthStore} from '/src/stores/auth';
import {initializeColorTheme,useColorTheme} from '/src/composables/useColorTheme';
import '/src/styles/tokens.css'; import '/src/styles/themes.css';
initializeColorTheme();window.previewTheme=useColorTheme().setColorTheme;
const pinia=createPinia(),auth=useAuthStore(pinia);
auth.user={user_id:'preview',username:'admin',display_name:'admin',role:'admin',status:'ACTIVE'};
auth.accessContext={user_id:'preview',status:'ACTIVE',capabilities:['system.runtime.read','system.audit.read','system.platform.manage','system.badcase.manage','report.read','identity.user.read','knowledge.read','business.sales.read','business.logistics.read','dialogue.use'],roles:[{key:'super_admin'}]};auth.initialized=true;
const Controls={setup(){const date=ref('2026-11-09');return()=>h('div',{style:'padding:24px;max-width:1000px'},[h('h1','关联资料 · 控件验收'),h(DocumentAssociationEditor),h('div',{style:'max-width:300px;margin-top:24px'},[h(AppDatePicker,{modelValue:date.value,'onUpdate:modelValue':v=>date.value=v,ariaLabel:'统计日期'})])]);}};
const router=createRouter({history:createMemoryHistory(),routes:[{path:'/admin',component:ConsoleLayout,children:[{path:'traces',component:TracesPage},{path:'data-services',component:DataServicesPage},{path:'controls',component:Controls}]},{path:'/notifications',name:'notifications',component:NotificationsView},{path:'/login',meta:{layout:'auth'},component:LoginView}]});
window.previewRouter=router;
await router.push('/admin/traces');
createApp(AppShell).component('AppSelect',AppSelect).use(pinia).use(router).mount('#app');
`;
const server = await createServer({root:web,configFile:false,cacheDir:resolve(out,'vite-cache'),
  plugins:[vue(),{name:'workspace-design-fixture',resolveId(id){if(id==='virtual:workspace-design')return '\0workspace-design';},load(id){if(id==='\0workspace-design')return entry;},
    configureServer(s){s.middlewares.use(async(req,res,next)=>{if(req.url!=='/')return next();res.setHeader('Content-Type','text/html; charset=utf-8');res.end(await s.transformIndexHtml('/',`<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>工作台设计验收 · 合成数据</title><div id="app"></div><script type="module" src="/@id/virtual:workspace-design"></script></html>`));});}}],
  resolve:{alias:{'@':resolve(web,'src'),'@shared':resolve(root,'packages/shared-types/src')}},server:{host:'127.0.0.1',port:0}});
const questions=['总结这份附件，另外查一下那张订单的运单号。','分别查订单 A 和订单 B 关联的运单。','2025 年 6 月有多少张销售订单？','公司的年假几天？具体怎么申请？','测试客户的销售订单及关联运单','总结附件中的维修计划'];
const records=Array.from({length:24},(_,i)=>({request_id:`preview-request-${i}`,record_source:'runtime',ts:'2026-11-09T03:00:00Z',route:'doc',query_type:'attachment',kb_id:null,db_query_id:null,latency_ms:6728+i*100,table_fact_hits:0,vector_hits:0,rerank_hits:0,refused:true,reason_codes:['STEP_CANCELLED'],standalone_query:questions[i%questions.length],answer_preview:'任务未完成；已完成的操作保留。',schema_version:6,actor_id:'preview',actor_username:'admin',actor_department:'IT',authorization_outcome:'full',execution_invoked:true,retrieval_invoked:false,terminal_stage:'execution'}));
function snapshot(id){return {schema_version:'operation-snapshot.v1',request_id:id,trace_id:id,generated_at:'2026-11-09T03:00:00Z',overall_status:'failed',runtime:{release_id:'synthetic-design-fixture',configuration_version:null,capability_registry_version:null,data_profile_version:null,source_binding_version:null,policy_snapshot_version:null,index_versions:[]},stages:['query_routing','execution','evidence','analysis','delivery'].map((layer,i)=>({layer,status:i===0?'succeeded':i===1?'failed':'not_recorded',authority:i<2?'primary':'none',source_kinds:i<2?['runtime_span']:[],duration_ms:i===0?1200:i===1?5528:null,artifact_refs:[],metrics:[],reason_codes:i===0?['ROUTING_OPERATION_RECORDED']:i===1?['STEP_CANCELLED']:['SOURCE_NOT_RECORDED']})),availability:[{source_kind:'runtime_span',status:'available',reason_codes:['RUNTIME_SPAN_AVAILABLE']}],audit_summary:{record_count:0,allowed_count:0,denied_count:0,failed_count:0,reason_codes:[]}};}
let browser,page;
const errors=[],calls=[],checks=[];
let mode='ready';
try {
  await server.listen();const port=server.httpServer.address().port;
  browser=await chromium.launch({executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',headless:true});
  page=await browser.newPage({viewport:{width:1600,height:1000}});page.setDefaultTimeout(12000);
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',async route=>{
    const url=new URL(route.request().url());
    if(url.hostname!=='127.0.0.1'||url.port!==String(port))return route.abort();
    if(!url.pathname.startsWith('/api/'))return route.continue();
    const p=url.pathname;calls.push(p);
    const send=(status,json)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(json)});
    if(p==='/api/observability/queries')return send(mode==='error'?503:mode==='denied'?403:200,mode==='ready'?records:mode==='empty'?[]:{detail:'synthetic test state'});
    if(p==='/api/observability/query-actors')return send(200,[{actor_id:'preview',actor_username:'admin',actor_department:'IT'}]);
    if(p.startsWith('/api/observability/queries/')){const record=records.find(r=>r.request_id===p.split('/').pop());return send(200,{query:record,audit:[],conversation:{question:record.standalone_query,answer:record.answer_preview}});}
    if(p.endsWith('/review'))return send(404,{detail:'operation_review_not_found'});
    if(p.startsWith('/api/admin/operations/requests/'))return send(200,snapshot(p.split('/').pop()));
    if(p.startsWith('/api/observability/spans/'))return send(200,[]);
    if(p==='/api/sessions')return send(200,[]);
    if(p==='/api/notifications/capability')return send(200,{enabled:true});
    if(p==='/api/notifications')return send(200,{schema_version:'notification-center.v1',enabled:true,items:[],unread_count:0,truncated:false,unavailable_sources:[]});
    if(p==='/api/knowledge-bases')return send(200,[{kb_id:'preview-kb',name:'测试产品资料',description:'合成资料'}]);
    if(p==='/api/admin/knowledge-base-operations/kb/preview-kb/documents')return send(200,{documents:[{document_id:'draft',display_name:'未发布的测试手册',status:'draft',enabled:false},{document_id:'published',display_name:'已发布的测试手册',status:'active',enabled:true}]});
    if(p.includes('entity-registry'))return send(200,[]);
    return send(404,{detail:'fixture_not_supported'});
  });
  await page.goto(`http://127.0.0.1:${port}/`);
  await page.locator('.stage-rail').waitFor();
  assert.equal(await page.locator('.request-row').count(),24);
  assert.equal(await page.locator('details.technical-details').evaluate(el=>el.open),false);
  await page.screenshot({path:resolve(out,'traces-desktop.png'),fullPage:true,animations:'disabled'});
  const queue=page.locator('.request-list'),detail=page.locator('.request-detail');
  const hero=await page.locator('.diagnostic-hero').boundingBox();
  assert.ok(await queue.evaluate(el=>el.scrollHeight>el.clientHeight));
  await queue.hover();await page.mouse.wheel(0,600);
  await page.waitForFunction(()=>document.querySelector('.request-list').scrollTop>0);
  assert.deepEqual(await page.locator('.diagnostic-hero').boundingBox(),hero);
  await queue.evaluate(el=>{el.scrollTop=0;});
  await page.locator('details.technical-details > summary').click();
  assert.ok(await detail.evaluate(el=>el.scrollHeight>el.clientHeight));
  await detail.evaluate(el=>{el.scrollTop=el.scrollHeight;});
  assert.equal(await queue.evaluate(el=>el.scrollTop),0);
  await page.locator('.request-row').nth(1).click();
  await page.waitForFunction(()=>!document.querySelector('details.technical-details').open);
  assert.equal(await detail.evaluate(el=>el.scrollTop),0);
  await page.getByRole('button',{name:'问答内容',exact:true}).click();
  assert.ok((await page.locator('.conversation-question').innerText()).includes('订单 A'));
  await page.getByRole('button',{name:'执行过程',exact:true}).click();
  await page.locator('.request-row').first().click();
  checks.push('列表与详情独立滚动，切换请求收起技术详情，问答/执行页签可用');
  const search = page.getByRole('searchbox', { name: '搜索请求' });
  await search.focus();
  await page.keyboard.press('Tab');
  await page.keyboard.press('Shift+Tab');
  // Exercise the cascade when the shared console styles load after the page.
  await page.evaluate(() => {
    const styles = document.querySelector('style[data-vite-dev-id$="/styles/console.css"]');
    if (!styles) throw new Error('Console styles missing from browser fixture');
    document.head.append(styles);
  });
  assert.deepEqual(await search.evaluate(input => ({
    focused: input.matches(':focus-visible'),
    inputOutline: getComputedStyle(input).outlineStyle,
    fieldOutline: getComputedStyle(input.parentElement).outlineStyle,
  })), { focused: true, inputOutline: 'none', fieldOutline: 'solid' });
  await search.fill('维修计划');
  await page.waitForFunction(()=>document.querySelectorAll('.request-row').length===4);
  const selectedQuestion = await queue.locator('[aria-pressed="true"] strong').innerText();
  await search.fill('');
  await page.waitForFunction(()=>document.querySelectorAll('.request-row').length===24);
  assert.equal(await queue.locator('[aria-pressed="true"] strong').innerText(), selectedQuestion);
  await page.waitForFunction(() => {
    const list = document.querySelector('.request-list');
    const selected = list.querySelector('[aria-pressed="true"]');
    const visibleArea = list.getBoundingClientRect();
    const row = selected.getBoundingClientRect();
    return row.top >= visibleArea.top - 1 && row.bottom <= visibleArea.bottom + 1;
  });
  await page.locator('.request-row').first().click();
  checks.push('实际搜索保留正确记录');
  for(const width of [1920,1280,768,390]){
    await page.setViewportSize({width,height:1000});
    await page.waitForTimeout(200);
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false,`overflow at ${width}`);
    for(const selector of ['.search-field','.request-detail','.request-panel']){
      const box=await page.locator(selector).boundingBox();assert.ok(box.x>=0&&box.x+box.width<=width+1,`${selector} clipped at ${width}`);
    }
    await page.screenshot({path:resolve(out,`traces-${width}.png`),fullPage:true,animations:'disabled'});
  }
  checks.push('1920 / 1280 / 768 / 390 宽度无横向溢出');
  await page.setViewportSize({width:1600,height:1000});
  await page.evaluate(()=>window.previewTheme('apricot'));
  assert.equal(await page.evaluate(()=>getComputedStyle(document.body).backgroundColor),'rgb(247, 248, 250)');
  await page.screenshot({path:resolve(out,'traces-apricot.png'),fullPage:true,animations:'disabled'});
  await page.evaluate(()=>window.previewTheme('original'));
  await page.getByRole('button',{name:/选择配色，当前/}).click();
  await page.getByRole('dialog',{name:'选择配色',exact:true}).waitFor();
  await page.screenshot({path:resolve(out,'theme-picker.png'),fullPage:true,animations:'disabled'});
  await page.keyboard.press('Escape');
  assert.equal(await page.getByRole('dialog',{name:'选择配色',exact:true}).count(),0);
  checks.push('配色切换保留中性底色，配色面板 Escape 关闭');
  await page.evaluate(()=>window.previewRouter.push('/admin/controls'));
  await page.getByRole('heading',{name:'关联资料 · 控件验收'}).waitFor();
  await page.waitForTimeout(250);
  await page.locator('.document-choices .app-select__trigger').first().click();
  await page.getByRole('option',{name:'测试产品资料',exact:true}).waitFor();
  await page.screenshot({path:resolve(out,'association-select.png'),fullPage:true,animations:'disabled'});
  await page.keyboard.press('Escape');
  await page.locator('.document-choices .app-select__trigger').first().click();
  await page.getByRole('option',{name:'测试产品资料',exact:true}).click();
  await page.waitForFunction(()=>!document.querySelectorAll('.document-choices .app-select__trigger')[1].disabled);
  assert.ok(calls.includes('/api/admin/knowledge-base-operations/kb/preview-kb/documents'));
  await page.locator('.document-choices .app-select__trigger').nth(1).click();
  assert.equal(await page.getByRole('option',{name:'未发布的测试手册 · 待发布',exact:true}).isDisabled(),true);
  await page.keyboard.press('Escape');
  await page.locator('.date-picker__trigger').click();
  await page.locator('.date-picker__panel:popover-open').waitFor();
  await page.screenshot({path:resolve(out,'date-picker.png'),fullPage:true,animations:'disabled'});
  await page.keyboard.press('Escape');
  checks.push('关联资料共享下拉触发原查询、保留未发布选项禁用；日期面板及 Escape 可用');
  await page.evaluate(()=>window.previewRouter.push('/notifications'));
  await page.getByText('暂无新通知',{exact:true}).waitFor();
  await page.screenshot({path:resolve(out,'notifications-empty.png'),fullPage:true,animations:'disabled'});
  for(const state of ['denied','error','empty']){
    mode=state;await page.evaluate(()=>window.previewRouter.push('/admin/traces'));
    const expected={denied:'登录会话已失效或无权查看请求诊断，请检查登录与权限。',error:'请求记录暂不可用',empty:'暂无请求记录。'}[state];
    await page.getByText(expected,{exact:true}).waitFor();
    await page.screenshot({path:resolve(out,`traces-${state}.png`),fullPage:true,animations:'disabled'});
    const text=await page.locator('.state-panel').innerText();assert.ok(text.includes(expected));
    await page.evaluate(()=>window.previewRouter.push('/notifications'));
    await page.getByText('暂无新通知',{exact:true}).waitFor();
  }
  checks.push('请求无权限、服务失败、空记录，以及通知空状态');
  await page.evaluate(()=>window.previewRouter.push('/admin/data-services'));
  await page.getByRole('heading',{name:'数据服务',exact:true}).waitFor();
  await page.getByRole('button',{name:'演示预览',exact:true}).click();
  await page.getByText('静态预览 · 待连接真实服务',{exact:true}).waitFor();
  await page.screenshot({path:resolve(out,'data-services-demo.png'),fullPage:true,animations:'disabled'});
  checks.push('数据服务实际页面的显式演示预览；未宣称真实目录或查询已接通');
  await page.evaluate(()=>window.previewRouter.push('/login'));
  await page.getByRole('heading',{name:'登录工作台',exact:true}).waitFor();
  await page.screenshot({path:resolve(out,'login-desktop.png'),fullPage:true,animations:'disabled'});
  await page.setViewportSize({width:390,height:844});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);
  await page.screenshot({path:resolve(out,'login-mobile.png'),fullPage:true,animations:'disabled'});
  checks.push('登录桌面/窄屏无溢出，保留真实登录表单（未提交凭据）');
  assert.deepEqual(errors,[]);
  await writeFile(resolve(out,'browser-checks.json'),JSON.stringify({result:'passed',checks,pageErrors:errors,apiPaths:[...new Set(calls)],boundary:'synthetic only; all non-fixture origins blocked'},null,2));
  console.log('PASS',checks);
} catch(error){if(page)await page.screenshot({path:resolve(out,'failure.png'),fullPage:true,animations:'disabled'});throw error;}
finally{await browser?.close();await server.close();}
