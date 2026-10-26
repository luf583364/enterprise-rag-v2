// Actual AppShell/DialogueView/stores; isolated synthetic API responses, no model or business calls.
import assert from 'node:assert/strict';
import { mkdirSync, writeFileSync, readFileSync, existsSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { createServer as createSocketServer } from 'node:net';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';
const root = fileURLToPath(new URL('../../../', import.meta.url));
const output = path.dirname(fileURLToPath(import.meta.url));
const sendDenied = process.argv.includes('--send-denied');
const evidencePrefix = sendDenied ? 'frontend-browser-send-denied' : 'frontend-browser';
const submissions = [];
const { chromium, expect } = await import(pathToFileURL(path.join(root, 'apps/web/node_modules/@playwright/test/index.mjs')).href);
const { createServer } = await import(pathToFileURL(path.join(root, 'apps/web/node_modules/vite/dist/node/index.js')).href);
const files = ['apps/web/src/components/AppShell.vue', 'apps/web/src/views/DialogueView.vue',
  'apps/web/src/stores/dialogue.ts', 'apps/web/src/api/networkPolicy.ts', 'packages/shared-types/src/networkPolicy.ts'];
const fingerprints = Object.fromEntries(files.map(file => [file, createHash('sha256').update(readFileSync(path.join(root, file))).digest('hex')]));
const entry = `
import { createApp } from 'vue';
import { createPinia } from 'pinia';
import { createRouter, createWebHistory } from 'vue-router';
import AppShell from '/src/components/AppShell.vue';
import DialogueView from '/src/views/DialogueView.vue';
import { useAuthStore } from '/src/stores/auth.ts';
import { useDialogueStore } from '/src/stores/dialogue.ts';
import { useSessionsStore } from '/src/stores/sessions.ts';
import '/src/styles/tokens.css'; import '/src/styles/themes.css';
const pinia = createPinia();
const router = createRouter({history:createWebHistory(),routes:[
  {path:'/__attachment-preauth',name:'fixture',component:{template:'<p>合成员工登录后准备</p>'}},
  {path:'/dialogue',name:'dialogue',component:DialogueView},
]});
const app=createApp(AppShell);app.use(pinia);app.use(router);
const auth=useAuthStore(),dialogue=useDialogueStore(),sessions=useSessionsStore();
auth.user={user_id:'synthetic-employee',username:'employee',display_name:'合成员工',status:'ACTIVE',role:'viewer'};
auth.accessContext={user_id:'synthetic-employee',status:'ACTIVE',capabilities:['network.external_model.use','knowledge.query.execute'],roles:[]};
auth.initialized=true;
window.fixture={auth,dialogue,sessions,router};
await router.isReady();app.mount('#app');
`;
const server = await createServer({root:path.join(root,'apps/web'),
  cacheDir:path.join(root,`apps/web/node_modules/.vite-fixtures/attachment-preauth-${process.pid}`),
  resolve:{alias:{vue:path.join(root,'apps/web/node_modules/vue/dist/vue.esm-bundler.js')}},
  server:{host:'127.0.0.1',port:0,strictPort:true,open:false},
  plugins:[{name:'attachment-preauth-browser-fixture',
    resolveId(id){if(id==='virtual:attachment-preauth')return '\0attachment-preauth';},
    load(id){if(id==='\0attachment-preauth')return entry;},
    configureServer(vite){vite.middlewares.use('/__attachment-preauth',async(_req,res)=>{
      res.setHeader('Content-Type','text/html');
      res.end(await vite.transformIndexHtml('/__attachment-preauth','<!doctype html><html lang="zh-CN"><head><meta name="viewport" content="width=device-width,initial-scale=1"></head><body><div id="app"></div><script type="module" src="/@id/virtual:attachment-preauth"></script></body></html>'));
    });},
  }],
});
const binding={session_id:'synthetic-session',actor_id:'synthetic-employee',workspace_id:'synthetic-workspace',
  data_profile_version:'synthetic-profile',answer_method:'cloud',answer_model_entry_id:'synthetic-model',recipient_set_hash:'a'.repeat(64),revision:7,created_at:'2026-10-25T00:00:00Z'};
const recipient={destination_id:'synthetic-cloud',destination_revision:1,display_name:'合成云端服务',service_host:'synthetic.invalid',purposes:['ocr','attachment_analysis','answer']};
const availability={contract_version:'model-access.v1',availability_revision:'synthetic-preauth',default_answer_method:'cloud',network_binding_revision:7,
  methods:['intranet','cloud','web_search'].map(answer_method=>({answer_method,available:answer_method==='cloud',recipients:answer_method==='cloud'?[recipient]:[],model_summary:[],
    answer_model_options:answer_method==='cloud'?[{model_entry_id:'synthetic-model',display_name:'合成模型',model_id:'synthetic-model',is_default:true}]:[]})),
  attachment_preauthorization:{schema_version:'attachment-model-preauthorization.v1',policy_hash:'b'.repeat(64),recipients:[recipient]}};
const requests=[], blocked=[], errors=[], checks=[];
let browser;
try{
  const reservation=createSocketServer();
  await new Promise((resolve,reject)=>{reservation.once('error',reject);reservation.listen(0,'127.0.0.1',resolve);});
  const port=reservation.address().port;await new Promise(resolve=>reservation.close(resolve));
  await server.listen(port);const origin=`http://127.0.0.1:${server.httpServer.address().port}`;
  const executablePath=[chromium.executablePath(),'C:/Program Files/Google/Chrome/Application/chrome.exe','C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].find(existsSync);
  browser=await chromium.launch({headless:true,...(executablePath?{executablePath}:{})});
  const context=await browser.newContext({viewport:{width:1440,height:1000}});
  await context.route('**/*',async route=>{
    const req=route.request(),url=new URL(req.url());
    if(url.origin!==origin){blocked.push(url.href);return route.abort();}
    if(!url.pathname.startsWith('/api/'))return route.continue();
    requests.push({path:url.pathname,query:url.search,method:req.method()});
    const json=body=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(body)});
    if(url.pathname==='/api/sessions')return json([{session_id:'synthetic-session',session_type:'dialogue',title:'合成附件测试',message_revision:0,created_at:'2026-10-25T00:00:00Z',network_binding:binding}]);
    if(url.pathname.endsWith('/messages'))return json([]);
    if(url.pathname.endsWith('/memory-capability'))return json({session_id:'synthetic-session',enabled:true,mode:'primary',session_revision:0,turn_state:'ready',client_history_required:false,client_message_writes_allowed:false,expected_revision_required:true});
    if(url.pathname==='/api/chat' && sendDenied){
      submissions.push(req.postDataJSON());
      return route.fulfill({status:403,contentType:'application/json',body:JSON.stringify({detail:{code:'egress_source_denied',message:'Synthetic denial: source is not permitted for this destination.'}})});
    }
    if(url.pathname.endsWith('/pending-task'))return json({schema_version:'pending-task-view.v1',enabled:false,status:'none',task:null});
    if(url.pathname==='/api/model-access/v1/availability')return json(availability);
    if(url.pathname==='/api/chat/attachments/capability')return json({mode:'original_job_v1',allow_csv:false});
    if(url.pathname==='/api/chat/attachments')return json([]);
    if(url.pathname==='/api/chat/attachments/originals')return json({schema_version:'chat-attachment-original.v1',attachment_ref:'synthetic-attachment',session_id:'synthetic-session',status:'uploaded'});
    if(url.pathname==='/api/chat/attachments/originals/synthetic-attachment/jobs')return json({schema_version:'chat-attachment-job.v1',job_id:'synthetic-job',session_id:'synthetic-session',status:'ready',stage:'ready',progress:100,attachment_ref:'synthetic-attachment',error_code:null});
    if(url.pathname.includes('/report') || url.pathname.includes('/notification'))return json({items:[],total:0,unread_count:0});
    blocked.push(url.pathname);return route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({detail:{code:'synthetic_unhandled_endpoint'}})});
  });
  const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
  await page.goto(origin+'/__attachment-preauth');
  await page.waitForFunction(()=>window.fixture?.dialogue.networkState==='ready');
  const availabilityCalls=()=>requests.filter(r=>r.path==='/api/model-access/v1/availability').length;
  assert.equal(availabilityCalls(),1);
  assert.equal(await page.evaluate(()=>window.fixture.auth.hasCapability('network.egress_grant.manage')),false);
  await page.evaluate(()=>Promise.all([window.fixture.dialogue.prepareNetworkAvailability(),window.fixture.dialogue.prepareNetworkAvailability()]));
  assert.equal(availabilityCalls(),1);
  checks.push('Actual AppShell prepares the employee session once; repeated preparation reuses it without blocking login.');
  await page.evaluate(()=>window.fixture.router.push('/dialogue'));
  const input=page.getByRole('combobox',{name:'输入对话问题',exact:true});
  await expect(input).toBeEnabled();
  await expect(page.getByText('企业已允许附件用于当前云端分析服务；实际处理仍会核对文件权限。',{exact:true})).toBeVisible();
  assert.equal(availabilityCalls(),1);
  await page.locator('input[type="file"]').setInputFiles({name:'合成资料.txt',mimeType:'text/plain',buffer:Buffer.from('合成资料：任务一已完成，任务二待核对。')});
  await expect(page.getByRole('group',{name:'已选择的附件'})).toContainText('合成资料.txt');
  await expect(page.getByRole('button',{name:'总结文件',exact:true})).toBeVisible();
  await input.fill('请总结这份合成资料。');
  await expect(page.getByRole('button',{name:'发送消息',exact:true})).toBeEnabled();
  assert.equal(requests.filter(r=>r.path.includes('egress-grants')).length,0);
  assert.equal(requests.filter(r=>r.path.endsWith('/originals')).length,1);
  assert.equal(requests.filter(r=>r.path.endsWith('/synthetic-attachment/jobs')).length,1);
  await expect.poll(async()=>page.evaluate(()=>{
    const notice=document.querySelector('.attachment-policy-notice').getBoundingClientRect();
    const composer=document.querySelector('.composer-card').getBoundingClientRect();
    return Math.max(Math.abs(notice.x-composer.x),Math.abs(notice.width-composer.width));
  })).toBeLessThan(2);
  checks.push('Actual DialogueView uploads a synthetic file, accepts ready processing, and enables input/send for a non-approver with zero grant API calls.');
  await page.screenshot({path:path.join(output,`${evidencePrefix}-ready.png`)});
  if(sendDenied){
    await page.getByRole('button',{name:'发送消息',exact:true}).click();
    await expect.poll(()=>submissions.length).toBe(1);
    const submitted=submissions[0];
    assert.equal(submitted.session_id,binding.session_id);
    assert.deepEqual(submitted.attachment_refs,['synthetic-attachment']);
    assert.equal(submitted.network_contract_version,'network-policy.v1');
    assert.equal(submitted.answer_method,binding.answer_method);
    assert.equal(submitted.expected_network_binding_revision,binding.revision);
    assert.equal(submitted.expected_session_revision,0);
    assert.ok(submitted.client_correlation_id);
    await expect(page.getByText('资料尚未获准发送至该服务，请调整资料或回答方式',{exact:true})).toBeVisible();
    await expect.poll(()=>page.evaluate(()=>window.fixture.dialogue.messages.length)).toBe(0);
    await expect(page.getByText('回答已完成',{exact:true})).toHaveCount(0);
    await expect.poll(()=>availabilityCalls()).toBe(2);
    assert.equal(submissions.length,1);
    assert.equal(requests.filter(r=>r.path.includes('egress-grants')).length,0);
    checks.push('Real send carries attachment_refs/session/revision; synthetic backend 403 egress_source_denied is shown, provisional success is removed, no automatic resend or grant request occurs.');
    await page.screenshot({path:path.join(output,`${evidencePrefix}-rejected.png`)});
  }
  await page.waitForFunction(()=>window.fixture.dialogue.networkState==='ready');
  await page.evaluate(()=>window.fixture.dialogue.loadNetworkAvailability());
  assert.equal(availabilityCalls(),sendDenied?3:2);
  await page.evaluate(()=>window.fixture.auth.clearSession());
  assert.equal(await page.evaluate(()=>window.fixture.dialogue.networkAvailability),null);
  checks.push('Explicit refresh re-fetches; logout clears prepared policy rather than retaining authority.');
  assert.deepEqual(errors,[]);assert.deepEqual(blocked,[]);
  writeFileSync(path.join(output,`${evidencePrefix}.json`),JSON.stringify({checkedAt:new Date().toISOString(),checks,requests,submissions,errors,blocked,
    browser:browser.version(),origin,sourceSha256:fingerprints,modelCalls:0,scope:sendDenied?'Real AppShell, DialogueView and Pinia stores, actual send to intercepted synthetic backend 403. No real backend/model/business acceptance.':'Real AppShell, DialogueView and Pinia stores with intercepted synthetic API responses. No backend/model/business acceptance; send button enabled, no analysis request executed.'},null,2));
  console.log(JSON.stringify({checks,apiRequests:requests.length,availabilityCalls:availabilityCalls(),modelCalls:0}));
}catch(error){writeFileSync(path.join(output,`${evidencePrefix}-failure.json`),JSON.stringify({error:String(error),requests,errors,blocked},null,2));throw error;}
finally{await browser?.close();await server.close();}
