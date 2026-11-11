// Local component/browser check with synthetic API responses; never touches shared services.
import { createRequire } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { resolve } from 'node:path';
import { mkdir } from 'node:fs/promises';
import assert from 'node:assert/strict';

const root = fileURLToPath(new URL('../', import.meta.url));
const web = resolve(root, 'apps/web');
const require = createRequire(resolve(web, 'package.json'));
const { chromium } = require('playwright');
const { createServer } = await import(pathToFileURL(resolve(web, 'node_modules/vite/dist/node/index.js')));
const vue = (await import(pathToFileURL(resolve(web, 'node_modules/@vitejs/plugin-vue/dist/index.mjs')))).default;
const out = resolve(process.argv[2] || resolve(root, 'tests/.notification-browser'));
await mkdir(out, { recursive: true });
const entry = `
import {createApp,h} from 'vue'; import {createPinia} from 'pinia';
import {createRouter,createMemoryHistory,RouterView} from 'vue-router';
import NotificationsView from '/src/views/NotificationsView.vue';
import NotificationBell from '/src/components/notifications/NotificationBell.vue';
import {useAuthStore} from '/src/stores/auth';
import '/src/styles/tokens.css'; import '/src/styles/themes.css';
const pinia=createPinia();const auth=useAuthStore(pinia);
window.setPreviewActor=(admin=true)=>{auth.user={user_id:admin?'admin':'employee',username:'preview',display_name:'Preview',role:admin?'admin':'viewer',status:'ACTIVE'};auth.accessContext={user_id:auth.user.user_id,status:'ACTIVE',capabilities:admin?['system.platform.manage','report.read']:[],roles:[]};auth.initialized=true;};
window.setPreviewActor();
const router=createRouter({history:createMemoryHistory(),routes:[{path:'/notifications',component:NotificationsView},{path:'/dialogue',component:{render:()=>h('p',{id:'target'},'Original conversation target')}},{path:'/admin/report-notifications',component:{render:()=>h('p',{id:'report-target'},'Existing report notifications')}}]});
window.previewRouter=router;
createApp({render:()=>h('div',[h('header',{class:'preview-top'},[h('span','DHE 企业智能 · 通知中心'),h(NotificationBell)]),h(RouterView)])}).use(pinia).use(router).mount('#app');
await router.isReady();await router.replace('/notifications');
`;
const server = await createServer({ root: web, configFile: false, cacheDir: resolve(out, 'vite-cache'),
  plugins: [vue(), { name: 'notification-fixture', resolveId(id) { if(id==='virtual:notification-preview')return '\0notification-preview'; },
    load(id){if(id==='\0notification-preview')return entry;},
    configureServer(s){s.middlewares.use(async(req,res,next)=>{if(req.url!=='/')return next();
      const html=await s.transformIndexHtml('/',`<!doctype html><html lang="zh-CN" data-color-theme="apricot"><meta charset="utf-8"><title>通知中心本地验证</title><style>body{margin:0;font:14px/1.6 'Segoe UI','Microsoft YaHei',sans-serif;background:var(--app-canvas);color:var(--c-text);min-height:100vh}button,input,textarea{font:inherit}.preview-top{height:64px;display:flex;align-items:center;justify-content:space-between;padding:0 44px;background:var(--c-surface);border-bottom:1px solid var(--c-border);position:relative;z-index:5}</style><div id="app"></div><script type="module" src="/@id/virtual:notification-preview"></script></html>`);
      res.setHeader('Content-Type','text/html; charset=utf-8');res.end(html);});}
  }], resolve:{alias:{'@':resolve(web,'src'),'@shared':resolve(root,'packages/shared-types/src')}},server:{host:'127.0.0.1',port:0} });
let browser, page;
try {
  await server.listen();const port=server.httpServer.address().port;
  browser=await chromium.launch({executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',headless:true});
  page=await browser.newPage({viewport:{width:1440,height:950}});
  page.setDefaultTimeout(12000);
  const errors=[];page.on('pageerror',e=>{errors.push(e.message);console.error('PAGE ERROR',e.message)});
  page.on('console',m=>{if(m.type()==='error')console.error('BROWSER',m.text())});
  let failure=false,disabled=false,published=0;
  const notices=[
    {id:'system:update',kind:'system',status:'info',title:'系统更新已上线',description:'新增全局通知入口，后台任务结果与系统公告统一查看。',announcement_kind:'update',target_id:'update'},
    {id:'conversation:m1',kind:'conversation',status:'partial',title:'对话任务已部分完成',description:'2024—2025 年销售月度分析',session_id:'s1',target_id:'m1'},
    {id:'system:maintenance',kind:'system',status:'info',title:'周日维护安排',description:'11 月 8 日 22:00—22:30 进行维护，期间报告生成可能暂不可用。',announcement_kind:'maintenance',target_id:'maintenance'},
    {id:'attachment:j1:1',kind:'attachment',status:'failed',title:'附件处理失败',description:'返回原会话查看失败附件及处理说明。',session_id:'s1',target_id:'j1'},
    {id:'report:r1:1',kind:'report',status:'complete',title:'10 月销售月报已交付',description:'可查看完整报告及数据范围。',target_id:'r1'},
  ].map((n,i)=>({occurred_at:new Date(Date.now()-i*3600000).toISOString(),read:false,session_id:null,announcement_kind:null,...n}));
  for(let i=5;i<12;i++) notices.push({...notices[1],id:`conversation:m${i}`,target_id:`m${i}`,title:`历史任务 ${i}`,status:'complete'});
  const bodies=new Map(notices.filter(n=>n.kind==='system').map(n=>[n.target_id,{id:n.target_id,kind:n.announcement_kind,title:n.title,body:n.description,published_at:n.occurred_at}]));
  await page.route(url=>url.pathname.startsWith('/api/'),async route=>{
    const req=route.request(),path=new URL(req.url()).pathname;
    const send=(status,json)=>route.fulfill({status,contentType:'application/json',body:status===204?'':JSON.stringify(json)});
    if(path==='/api/notifications/capability')return send(200,{enabled:!disabled});
    if(path==='/api/notifications'&&req.method()==='GET')return send(failure?503:200,{schema_version:'notification-center.v1',enabled:true,items:notices,unread_count:notices.filter(n=>!n.read).length,truncated:false,unavailable_sources:[]});
    if(path==='/api/notifications/read'){const ids=req.postDataJSON().ids;notices.forEach(n=>{if(ids.includes(n.id))n.read=true});return send(204);}
    if(path==='/api/notifications/announcements'&&req.method()==='POST'){
      const p=req.postDataJSON();published++;const id='published';const detail={id,kind:p.kind,title:p.title,body:p.body,published_at:new Date().toISOString()};bodies.set(id,detail);
      notices.unshift({id:'system:'+id,kind:'system',status:'info',title:p.title,description:p.body,occurred_at:detail.published_at,read:false,target_id:id,session_id:null,announcement_kind:p.kind});return send(200,detail);
    }
    const match=path.match(/^\/api\/notifications\/announcements\/([^/]+)(\/withdraw)?$/);
    if(match){if(match[2]){const index=notices.findIndex(n=>n.target_id===match[1]);if(index>=0)notices.splice(index,1);bodies.delete(match[1]);return send(204);}return send(200,bodies.get(match[1]));}
    return send(404,{detail:'fixture_not_supported'});
  });
  await page.goto(`http://127.0.0.1:${port}/`);
  await page.getByRole('heading',{name:'通知中心',exact:true}).waitFor();
  await page.locator('.notifications-sheet .notice-row').first().waitFor();
  await page.screenshot({path:resolve(out,'notification-center.png'),fullPage:true});
  await page.getByRole('button',{name:'通知中心，12 条未读',exact:true}).click();
  await page.locator('.notification-popover').waitFor();
  assert.equal(await page.locator('.notification-popover .notice-row').count(),12);
  const popup = page.locator('.notification-popover'), body = page.locator('.popover-body');
  const before = await popup.boundingBox();
  const headerBefore = await popup.locator('> header').boundingBox();
  const footerBefore = await popup.locator('.all-notifications').boundingBox();
  assert.ok(await body.evaluate(el=>el.scrollHeight>el.clientHeight));
  await body.hover();await page.mouse.wheel(0,700);
  await page.waitForFunction(()=>document.querySelector('.popover-body').scrollTop>0);
  assert.deepEqual(await popup.boundingBox(),before);
  assert.deepEqual(await popup.locator('> header').boundingBox(),headerBefore);
  assert.deepEqual(await popup.locator('.all-notifications').boundingBox(),footerBefore);
  await body.focus();await page.keyboard.press('End');
  await page.waitForFunction(()=>{const el=document.querySelector('.popover-body');return el.scrollTop+el.clientHeight>=el.scrollHeight-2;});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollTop),0);
  await body.evaluate(el=>{el.scrollTop=0;});
  await page.screenshot({path:resolve(out,'notification-bell.png'),fullPage:true});
  await page.keyboard.press('Escape');assert.equal(await page.locator('.notification-popover').count(),0);
  await page.getByRole('button',{name:'发布公告',exact:true}).click();
  await page.getByLabel('标题',{exact:true}).fill('验收公告');
  await page.getByLabel('正文',{exact:true}).fill('<img src=x onerror=alert(1)> 纯文本发布与撤回验证');
  await page.getByRole('checkbox').check();
  await page.getByRole('button',{name:'确认发布',exact:true}).click();
  await page.getByRole('button',{name:'未读，验收公告',exact:true}).waitFor();assert.equal(published,1);
  await page.getByRole('button',{name:'未读，验收公告',exact:true}).click();
  await page.getByRole('heading',{name:'验收公告'}).waitFor();
  assert.equal(await page.locator('dialog[open] img').count(),0);
  await page.getByRole('button',{name:'撤回公告',exact:true}).click();
  await page.getByRole('button',{name:'确认撤回，对所有用户隐藏',exact:true}).click();
  await page.waitForFunction(()=>!document.querySelector('dialog[open]'));
  await page.getByRole('button',{name:'全部标为已读',exact:true}).click();
  await page.waitForFunction(()=>document.querySelectorAll('.notifications-sheet .unread').length===0);
  assert.equal(await page.locator('.notice-row.failed').count(),1);
  await page.reload();await page.locator('.notice-row').first().waitFor();assert.equal(await page.locator('.unread').count(),0);
  await page.evaluate(()=>window.setPreviewActor(false));
  await page.waitForFunction(()=>!Array.from(document.querySelectorAll('button')).some(b=>b.textContent==='发布公告'));
  failure=true;await page.getByRole('button',{name:'刷新',exact:true}).click();await page.locator('[role=alert]').first().waitFor();
  assert.equal(await page.getByText('暂无新通知',{exact:true}).count(),0);
  failure=false;notices.splice(0);await page.getByRole('button',{name:'重试加载',exact:true}).click();await page.getByText('暂无新通知',{exact:true}).waitFor();
  for(const width of [1440,1680,1920]){await page.setViewportSize({width,height:950});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);}
  assert.deepEqual(errors,[]);
  console.log('PASS: actual Vue components, popup/Escape, publish/withdraw/plain text, persisted read refresh, failure retained, employee controls, error/empty, desktop sizes. Synthetic API only.');
} catch(error) {
  if(page){await page.screenshot({path:resolve(out,'failure.png'),fullPage:true});console.error((await page.locator('body').innerText()).slice(0,1200));}
  throw error;
} finally {await browser?.close();await server.close();}
