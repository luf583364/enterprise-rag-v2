// UI acceptance only: mounts real Vue pages against local, explicitly synthetic fixtures.
// No production authentication, business service, upload or data mutation is performed.
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from '../apps/web/node_modules/@playwright/test/index.mjs';
import { createServer } from '../apps/web/node_modules/vite/dist/node/index.js';
import { fixtureFor } from './fixtures/theme-suite-api.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = path.join(root, 'logs/theme-suite-ui-20260911');
const capabilities = [...readFileSync(path.join(root, 'apps/web/src/types/identity.ts'), 'utf8')
  .matchAll(/\| "([a-z_.]+)"/g)].map(match => match[1]);
const entry = `
import { createApp } from 'vue';
import { createPinia } from 'pinia';
import { createRouter, createMemoryHistory } from 'vue-router';
import AppShell from '/src/components/AppShell.vue';
import AppSelect from '/src/components/ui/AppSelect.vue';
import { consoleRoutes } from '/src/modules/console/routes.ts';
import { useAuthStore } from '/src/stores/auth.ts';
import { useSessionsStore } from '/src/stores/sessions.ts';
import { useDialogueStore } from '/src/stores/dialogue.ts';
import { initializeColorTheme } from '/src/composables/useColorTheme.ts';
import '/src/styles/tokens.css';
import '/src/styles/themes.css';
const router = createRouter({history:createMemoryHistory(), routes:[
 {path:'/',component:()=>import('/src/views/HomeView.vue')},
 {path:'/login',meta:{layout:'auth'},component:()=>import('/src/views/LoginView.vue')},
 {path:'/change-password',meta:{layout:'auth'},component:()=>import('/src/views/ChangePasswordView.vue')},
 {path:'/knowledge',component:()=>import('/src/views/KnowledgeView.vue')},
 {path:'/attachments',component:()=>import('/src/views/MyAttachmentsView.vue')},
 {path:'/business',component:()=>import('/src/views/BusinessView.vue')},
 {path:'/dialogue',name:'dialogue',component:()=>import('/src/views/DialogueView.vue')},
 ...consoleRoutes]});
const pinia = createPinia();
const auth = useAuthStore(pinia);
auth.user={user_id:'theme-fixture-user',username:'ui-preview',display_name:'示例管理员',status:'ACTIVE',role:'admin',roles:[],must_change_password:false};
auth.initialized=true;
auth.accessContext={user_id:'theme-fixture-user',status:'ACTIVE',roles:[],capabilities:${JSON.stringify(capabilities)},authorization_revision:1};
initializeColorTheme();
await router.push(new URLSearchParams(location.search).get('route') || '/');
window.themeTest={router,auth,sessions:useSessionsStore(pinia),dialogue:useDialogueStore(pinia)};
createApp(AppShell).use(pinia).use(router).component('AppSelect',AppSelect).mount('#app');
`;
const server = await createServer({
  root: path.join(root, 'apps/web'), mode:'test',
  define:{'import.meta.env.VITE_AI_CONSOLE_MOCK':'"true"'},
  server:{host:'127.0.0.1',port:0,open:false},
  plugins:[{
    name:'theme-suite-verification',
    resolveId(id){if(id==='virtual:theme-suite')return '\0theme-suite';},
    load(id){if(id==='\0theme-suite')return entry;},
    configureServer(vite){
      vite.middlewares.use('/__theme-suite',async(_req,res)=>{
        res.setHeader('Content-Type','text/html; charset=utf-8');
        res.end(await vite.transformIndexHtml('/__theme-suite',`<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>界面验收 · 示例数据</title><div id="app"></div><div style="position:fixed;top:14px;left:50%;transform:translateX(-50%);pointer-events:none;z-index:50;font:11px sans-serif;color:#686675">界面验收 · 示例数据 · 未连接业务服务</div><script type="module" src="/@id/virtual:theme-suite"></script></html>`));
      });
    },
  }],
});
let browser;
const checks = [];
const failures = [];
try {
  await server.listen();
  const origin = 'http://127.0.0.1:'+server.httpServer.address().port;
  browser = await chromium.launch({headless:true,...(existsSync('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')?{executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'}:{})});
  const page = await browser.newPage({viewport:{width:1680,height:1050}});
  const pageErrors=[];
  page.on('pageerror',error=>pageErrors.push(error.message));
  const unexpectedWrites=[];
  await page.route('**/*',async route=>{
    const url=new URL(route.request().url());
    if(url.origin!==origin)return route.abort();
    if(url.pathname.startsWith('/api/')){
      const method=route.request().method();
      if(!['GET','HEAD'].includes(method))unexpectedWrites.push(method+' '+url.pathname);
      const fixture=fixtureFor(url.pathname+url.search,method);
      return route.fulfill({status:fixture===undefined?503:200,contentType:'application/json',body:JSON.stringify(fixture??{detail:'UI verification: unavailable test service'})});
    }
    return route.continue();
  });
  mkdirSync(output,{recursive:true});
  async function go(route){
    await page.evaluate(async route=>{await window.themeTest.router.push(route);},route);
    await page.waitForTimeout(400);
  }
  async function choose(id){
    const ids=['original','slate','apricot','violet'];
    await page.locator('.theme-picker__trigger').click();
    await page.locator('.theme-picker__option').nth(ids.indexOf(id)).click();
    await page.waitForFunction(id=>document.documentElement.dataset.colorTheme===id,id);
    await page.waitForTimeout(240); // Let the existing button color transition settle before snapshots.
  }
  async function check(name,run){
    try {await run();checks.push(name);console.log('PASS',name);}
    catch(error){failures.push({name,error:String(error)});console.error('FAIL',name,String(error));}
  }
  async function bounded(){
    const sizes=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth,stage:document.querySelector('.route-stage')&&{width:document.querySelector('.route-stage').clientWidth,scroll:document.querySelector('.route-stage').scrollWidth}}));
    assert(sizes.scroll<=sizes.width+1,JSON.stringify(sizes));
    if(sizes.stage)assert(sizes.stage.scroll<=sizes.stage.width+1,JSON.stringify(sizes));
  }
  async function alignedHomeColumns(){
    const [work,knowledge]=await Promise.all([
      page.locator('.work-column').boundingBox(),page.locator('.knowledge-card').boundingBox(),
    ]);
    assert(work&&knowledge,'The authorized home layout must retain both columns');
    const difference=Math.abs(work.y+work.height-knowledge.y-knowledge.height);
    assert(difference<=1,JSON.stringify({work,knowledge,bottomDifference:difference}));
  }
  await page.goto(origin+'/__theme-suite?route=/login');
  await page.locator('.auth-card').waitFor();
  await check('Login: four palettes, form draft and original decoration persist',async()=>{
    assert.equal(await page.locator('.background-toggle').getAttribute('aria-pressed'),'false');
    assert.equal(await page.locator('.login-background').count(),1);
    await page.locator('.background-toggle').click();
    await page.getByPlaceholder('请输入账号').fill('theme-preview');
    await page.getByPlaceholder('请输入密码').fill('not-a-real-password');
    for(const id of ['original','slate','apricot','violet']){
      await choose(id);
      assert.equal(await page.getByPlaceholder('请输入账号').inputValue(),'theme-preview');
      assert.equal(await page.getByPlaceholder('请输入密码').inputValue(),'not-a-real-password');
      assert.equal(await page.locator('.signal-node').count(),3);
      assert.equal(await page.locator('.signal-line').count(),3);
      await bounded();
      await page.screenshot({path:path.join(output,'login-'+id+'.png')});
    }
    await page.getByRole('button',{name:'显示密码',exact:true}).click();
    assert.equal(await page.getByPlaceholder('请输入密码').getAttribute('type'),'text');
    await page.getByRole('button',{name:'隐藏密码',exact:true}).click();
  });
  await check('Picker keyboard, Escape, outside click and reload persistence',async()=>{
    const trigger=page.locator('.theme-picker__trigger');
    await trigger.focus();await page.keyboard.press('ArrowDown');
    const paletteCount = await page.evaluate(async () => (await import('/src/composables/useColorTheme.ts')).COLOR_THEMES.length);
    assert.equal(await page.locator('.theme-picker__option').count(),paletteCount);
    await page.keyboard.press('Home');await page.keyboard.press('ArrowDown');await page.keyboard.press('Enter');
    assert.equal(await page.evaluate(()=>document.documentElement.dataset.colorTheme),'slate');
    assert(await trigger.evaluate(el=>el===document.activeElement));
    await trigger.click();await page.keyboard.press('Escape');
    assert.equal(await page.getByRole('dialog', { name: '选择配色' }).count(),0);
    await trigger.click();await page.locator('h2').click();
    assert.equal(await page.getByRole('dialog', { name: '选择配色' }).count(),0);
    await page.reload();await page.locator('.auth-card').waitFor();
    assert.equal(await page.evaluate(()=>document.documentElement.dataset.colorTheme),'slate');
  });
  await check('Login honors reduced-motion preference',async()=>{
    await page.emulateMedia({reducedMotion:'reduce'});
    assert.equal(await page.locator('.signal-node').first().evaluate(el=>getComputedStyle(el).animationName),'none');
  });
  await go('/');
  await check('Home themes preserve draft, actual menu geometry and input affordances',async()=>{
    await page.getByRole('textbox',{name:'输入问题',exact:true}).fill('这是换肤时需要保留的草稿');
    const geometry=await page.locator('.sidebar').boundingBox();
    for(const id of ['original','slate','apricot','violet']){
      await choose(id);
      assert.deepEqual(await page.locator('.sidebar').boundingBox(),geometry);
      assert.equal(await page.getByRole('textbox',{name:'输入问题',exact:true}).inputValue(),'这是换肤时需要保留的草稿');
      await bounded();
      await page.screenshot({path:path.join(output,'home-'+id+'.png')});
    }
  });
  await check('Recent work emphasis follows hover and keyboard without moving rows',async()=>{
    await page.setViewportSize({width:1680,height:1300});
    await page.emulateMedia({reducedMotion:'no-preference'});
    const rows=page.locator('.recent-card .list-row');
    assert.equal(await rows.count(),3);
    await page.locator('h1').hover();
    const geometry=await rows.evaluateAll(elements=>elements.map(el=>el.getBoundingClientRect().toJSON()));
    // Chromium may retain the interpolated RGB channels at alpha zero after a
    // transition; both are visually transparent, so compare normalized values.
    const normalizeBackground=color=>/^rgba\(.*?,\s*0\)$/.test(color)?'transparent':color;
    const backgrounds=(await rows.evaluateAll(elements=>elements.map(el=>getComputedStyle(el).backgroundColor)))
      .map(normalizeBackground);
    async function emphasis(index){
      await page.waitForFunction(index=>[...document.querySelectorAll('.recent-card .list-row')]
        .every((el,i)=>Number(getComputedStyle(el,'::before').opacity)===(i===index?1:0)),index);
      const state=await rows.evaluateAll(elements=>elements.map(el=>({
        background:getComputedStyle(el).backgroundColor,
        focusVisible:el.matches(':focus-visible'),
      })));
      for(let i=0;i<state.length;i++){
        if(i===index)assert.notEqual(normalizeBackground(state[i].background),backgrounds[i]);
        else assert.equal(normalizeBackground(state[i].background),backgrounds[i]);
      }
      assert.deepEqual(await rows.evaluateAll(elements=>elements.map(el=>el.getBoundingClientRect().toJSON())),geometry);
      return state;
    }
    await emphasis(-1); // No permanent first-row highlight.
    await rows.nth(1).hover();await emphasis(1);
    await rows.nth(2).hover();await emphasis(2);
    await page.locator('h1').hover();await emphasis(-1);
    await rows.first().focus();await page.keyboard.press('Tab');
    assert((await emphasis(1))[1].focusVisible);
    await page.keyboard.press('Tab');
    assert((await emphasis(2))[2].focusVisible);
    await page.emulateMedia({reducedMotion:'reduce'});
    const motion=await rows.last().evaluate(el=>[getComputedStyle(el),getComputedStyle(el,'::before')]
      .map(style=>({transition:style.transitionDuration,animation:style.animationName})));
    // Shared accessibility tokens use 0.01ms !important instead of zero, to
    // preserve transition-end semantics without perceptible animation.
    assert(motion.every(style=>style.transition.split(',').every(duration=>parseFloat(duration)<=0.00001)
      &&style.animation==='none'),JSON.stringify(motion));
    await page.evaluate(()=>document.activeElement?.blur());
    await page.emulateMedia({reducedMotion:'no-preference'});
    await page.setViewportSize({width:1680,height:1050});
  });
  await check('Home shows at most five authorized spaces, aligned at every desktop width',async()=>{
    await go('/login');
    const catalog=fixtureFor('/api/knowledge-bases/accessible');
    const names=['示例产品资料','示例制度资料','示例技术规范','示例操作手册','示例培训资料','示例质量管理资料','示例设备维护资料'];
    // This page-scoped fixture represents explicit accessible-catalog grants.
    // It never changes the shared three-space fixture or a production response.
    const authorized=names.map((name,index)=>({
      ...catalog.knowledge_bases[0],kb_id:`example-authorized-${index+1}`,name,
      description:'仅用于界面验收的已授权示例资料，展示文件索引与内容范围。',
      active_release_id:`example-authorized-${index+1}-release-1`,
      published_document_count:index+1,
    }));
    let count=5;
    const matcher=origin+'/api/knowledge-bases/accessible';
    const handler=async route=>{
      if(route.request().method()!=='GET')return route.fallback();
      return route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({
        ...catalog,knowledge_bases:authorized.slice(0,count),
      })});
    };
    const catalogRequests=[];
    const recordRequest=request=>{
      const pathname=new URL(request.url()).pathname;
      if(['/api/knowledge-bases','/api/admin/kb','/api/knowledge-bases/accessible'].includes(pathname))catalogRequests.push(pathname);
    };
    page.on('request',recordRequest);
    await page.route(matcher,handler);
    try {
      for(count of [5,7]){
        await go('/');
        await page.locator('.kb-row').nth(4).waitFor();
        assert.equal(await page.locator('.kb-row').count(),5);
        assert.deepEqual(await page.locator('.kb-row .row-copy strong').allTextContents(),names.slice(0,5));
        assert((await page.locator('.knowledge-footer').innerText()).includes(`已展示 5 / ${count} 个`));
        for(const width of [1440,1680,1920,2560,3840]){
          await page.setViewportSize({width,height:width>=2560?1440:1080});
          await alignedHomeColumns();await bounded();
        }
        if(count===5){
          await page.setViewportSize({width:1680,height:1440});await choose('slate');
          await page.locator('.recent-card .list-row').nth(1).hover();await page.waitForTimeout(250);
          await page.screenshot({path:path.join(output,'home-five-slate.png')});
          const knowledgeRows=page.locator('.knowledge-card .kb-row');
          const knowledgeGeometry=await knowledgeRows.evaluateAll(elements=>elements.map(el=>{
            const {width,height,top,bottom}=el.getBoundingClientRect();return {width,height,top,bottom};
          }));
          const resting=await knowledgeRows.nth(1).evaluate(el=>({
            background:getComputedStyle(el).backgroundColor,
            shadow:getComputedStyle(el).boxShadow,
            transform:getComputedStyle(el).transform,
          }));
          await knowledgeRows.nth(1).hover();await page.waitForTimeout(250);
          const emphasized=await knowledgeRows.nth(1).evaluate(el=>({
            background:getComputedStyle(el).backgroundColor,
            shadow:getComputedStyle(el).boxShadow,
            transform:getComputedStyle(el).transform,
            bookTransform:getComputedStyle(el.querySelector('.book-cover')).transform,
          }));
          assert.notEqual(emphasized.background,resting.background);
          assert.notEqual(emphasized.shadow,resting.shadow);
          assert.notEqual(emphasized.transform,resting.transform);
          assert.notEqual(emphasized.bookTransform,'none');
          assert.deepEqual(await knowledgeRows.evaluateAll(elements=>elements.map(el=>{
            const {width,height,top,bottom}=el.getBoundingClientRect();return {width,height,top,bottom};
          })),knowledgeGeometry);
          await page.screenshot({path:path.join(output,'home-five-slate-kb-hover.png')});
        }
        await go('/login');
      }
      assert(catalogRequests.length>=2);
      assert(catalogRequests.every(pathname=>pathname==='/api/knowledge-bases/accessible'),JSON.stringify(catalogRequests));
    } finally {
      await page.unroute(matcher,handler);page.off('request',recordRequest);
      await page.setViewportSize({width:1680,height:1050});await go('/');await choose('violet');
    }
    assert.equal(await page.locator('.kb-row').count(),3,'Page-scoped overrides must not leak into other checks');
  });
  await check('Knowledge spaces stay cards and open their existing detail',async()=>{
    await go('/knowledge');
    await page.locator('.space-card:not(.add-card)').first().waitFor();
    assert.equal(await page.locator('.knowledge-page .navigation-submenu').count(),0);
    await bounded();
    await page.screenshot({path:path.join(output,'knowledge-violet.png')});
    await page.locator('.space-card:not(.add-card)').first().click();
    await page.waitForTimeout(450);
    assert(await page.locator('.knowledge-page').innerText().then(text=>text.includes('文件')));
    await page.screenshot({path:path.join(output,'knowledge-detail-violet.png')});
  });
  await check('Conversation: switch palette without losing draft, session or upload control',async()=>{
    await go('/dialogue');
    const textbox=page.getByRole('textbox',{name:'输入对话问题',exact:true});
    await textbox.fill('不要丢失当前对话草稿');
    const session=await page.evaluate(()=>window.themeTest.sessions.activeDialogueSessionId);
    const rail=await page.locator('.session-rail').boundingBox();
    for(const id of ['apricot','violet']){
      await choose(id);
      assert.equal(await textbox.inputValue(),'不要丢失当前对话草稿');
      assert.equal(await page.evaluate(()=>window.themeTest.sessions.activeDialogueSessionId),session);
      assert.deepEqual(await page.locator('.session-rail').boundingBox(),rail);
      assert(await page.getByRole('button',{name:'上传图片或文件',exact:true}).isEnabled());
    }
    const chooser=page.waitForEvent('filechooser');
    await page.getByRole('button',{name:'上传图片或文件',exact:true}).click();
    assert((await chooser).isMultiple()); // No file is selected or uploaded.
    await bounded();
    await page.screenshot({path:path.join(output,'conversation-violet.png')});
  });
  await check('Console preserves expandable primary/secondary menus across palettes',async()=>{
    await go('/admin/overview');
    const before=await page.locator('.navigation-submenu').boundingBox();
    assert(before);
    await choose('slate');
    assert.deepEqual(await page.locator('.navigation-submenu').boundingBox(),before);
    await choose('violet');
    await bounded();
    await page.waitForTimeout(1600); // ECharts animates the initial series independently of CSS motion.
    await page.screenshot({path:path.join(output,'operations-violet.png')});
    await go('/admin/users');await bounded();
    await page.screenshot({path:path.join(output,'people-violet.png')});
  });
  await check('Weak workspace motion honors reduced motion; grid stays static',async()=>{
    assert.equal(await page.locator('.workspace-atmosphere').count(),0);
    await page.locator('.theme-picker__trigger').click();
    await page.getByRole('button',{name:'经典渐变',exact:true}).click();
    await page.keyboard.press('Escape');
    await page.emulateMedia({reducedMotion:'reduce'});
    assert.equal(await page.locator('.workspace-orbit-a').evaluate(el=>getComputedStyle(el).animationName),'none');
    await page.emulateMedia({reducedMotion:'no-preference'});
    assert.equal(await page.locator('.workspace-orbit-a').evaluate(el=>getComputedStyle(el).animationDuration),'56s');
    assert.equal(await page.locator('.workspace-grid').evaluate(el=>getComputedStyle(el).animationName),'none');
    await page.locator('.theme-picker__trigger').click();
    await page.getByRole('button',{name:'纯白（默认）',exact:true}).click();
    await page.keyboard.press('Escape');
  });
  // Owner scope: desktop product only; no mobile adaptation or mobile acceptance gate.
  for(const width of [1440,1680,1920,2560,3840]){
    await page.setViewportSize({width,height:width>=2560?1440:1080});
    for(const route of ['/','/knowledge','/dialogue','/admin/overview','/admin/users','/attachments','/business']){
      await check(`Responsive ${width} ${route}`,async()=>{
        await go(route);await bounded();if(route==='/')await alignedHomeColumns();
      });
    }
  }
  await check('Read-only account retains authorized cards without management actions',async()=>{
    await go('/');
    await page.evaluate(()=>{
      const auth=window.themeTest.auth;
      auth.user={...auth.user,role:'viewer',display_name:'示例只读用户'};
      auth.accessContext={...auth.accessContext,capabilities:['knowledge.kb.read','knowledge.query.execute']};
    });
    await go('/knowledge');
    await page.locator('.readable-space-card').first().waitFor();
    assert.equal(await page.locator('.readable-space-card').count(),3);
    assert.equal(await page.locator('.create-space-card').count(),0);
    assert.equal(await page.getByRole('button',{name:'新建知识库',exact:true}).count(),0);
    await bounded();
  });
  await check('No uncaught browser errors',async()=>assert.deepEqual(pageErrors,[]));
  await check('No real or simulated business writes during UI checks',async()=>assert.deepEqual(unexpectedWrites,[]));
  writeFileSync(path.join(output,'checks.json'),JSON.stringify({fixtureOnly:true,checks,failures,pageErrors},null,2));
  assert.equal(failures.length,0,JSON.stringify(failures));
} finally {await browser?.close();await server.close();}
