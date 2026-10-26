// Real Vue views and stores, with isolated state and intercepted API calls.
import assert from 'node:assert/strict';
import { mkdirSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { chromium, expect } from '@playwright/test';
import { createServer } from 'vite';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = process.argv[2] ?? path.join(root, '.audit/dialogue-workspace');
mkdirSync(output, { recursive: true });
const entry = `
import { createApp } from 'vue'; import { createPinia } from 'pinia';
import { createRouter, createWebHistory } from 'vue-router';
import AppShell from '/src/components/AppShell.vue'; import DialogueView from '/src/views/DialogueView.vue';
import AppSelect from '/src/components/ui/AppSelect.vue';
import { useAuthStore } from '/src/stores/auth.ts'; import { useSessionsStore } from '/src/stores/sessions.ts';
import { useDialogueStore } from '/src/stores/dialogue.ts';
import { initializeColorTheme } from '/src/composables/useColorTheme.ts';
import '/src/styles/tokens.css'; import '/src/styles/themes.css';
const pinia = createPinia(); const auth = useAuthStore(pinia);
auth.user = { user_id:'fixture-user',username:'admin',display_name:'admin',role:'admin',status:'ACTIVE',is_active:true };
auth.accessContext = { user_id:'fixture-user',status:'ACTIVE',roles:[{key:'super_admin',name:'超级管理员',type:'BUILTIN'}], capabilities:['knowledge.query.execute','business.analytics.execute','knowledge.kb.manage','report.read','system.runtime.read','system.platform.manage'], authorization_revision:48 }; auth.initialized = true;
const sessions = useSessionsStore(pinia), dialogue = useDialogueStore(pinia);
const binding = {answer_method:'cloud',answer_model_entry_id:'fixture-model',binding_revision:1};
const titles = ['年休假制度与适用范围核对','第三季度销售趋势分析','采购合同条款解读','产品资料的关键参数整理','物流异常订单汇总','供应商对账材料与办理流程'];
sessions.sessions = titles.map((title,i) => ({id:'session-'+i,title,type:'dialogue',createdAt:new Date(Date.now()-i*86400000).toISOString(),networkBinding:binding}));
sessions.ensureHydrated = async () => false; sessions.isPersistedSession = () => true;
dialogue.selectSession = id => { dialogue.sessionId=id; return true; };
dialogue.loadNetworkAvailability = async () => {};
dialogue.networkState='ready'; dialogue.networkAvailability={methods:[{answer_method:'cloud',available:true,recipients:[{display_name:'示例云模型'}],model_summary:[],answer_model_options:[{model_entry_id:'fixture-model',display_name:'示例模型',available:true}]}]};
const question = '截至今天，公司的现行年休假制度是什么？';
const message = (id,role,content) => ({id,role,content,citations:[],status:'complete',createdAt:new Date().toISOString()});
dialogue.messagesBySession = Object.fromEntries(sessions.sessions.map(s => [s.id,[message(s.id+'-q','user',question),message(s.id+'-a','assistant','请先确认制度适用的公司。\\n\\n为了核对资料中的主体与您的提问是否一致，请补充公司全称，或指定需要查询的制度文件。\\n\\n这是隔离验证内容，不代表真实业务结果。')]]));
if(location.search.includes('welcome')) dialogue.messagesBySession['session-0']=[];
dialogue.unreadSessionIds=['session-2'];
sessions.selectSession('session-0'); dialogue.sessionId='session-0';
let newId=0;
dialogue.createConversation=async()=>{const id='new-'+(++newId); sessions.sessions.unshift({id,title:'新对话',type:'dialogue',createdAt:new Date().toISOString(),networkBinding:binding}); dialogue.messagesBySession[id]=[]; sessions.selectSession(id); dialogue.sessionId=id;return true;};
window.sent=[]; dialogue.sendMessage=async content=>{window.sent.push(content);dialogue.messagesBySession[dialogue.sessionId]=[message('new-q','user',content),message('new-a','assistant','隔离验证回答。')];return true;};
window.fixture={sessions,dialogue,auth};
const router=createRouter({history:createWebHistory(),routes:[{path:'/dialogue',name:'dialogue',component:DialogueView}]});
initializeColorTheme();createApp(AppShell).component('AppSelect',AppSelect).use(pinia).use(router).mount('#app');
`;
const server = await createServer({ root, mode: 'test', cacheDir:path.join(output,'vite-cache'),
  server:{host:'127.0.0.1',port:0,open:false},
  plugins:[{name:'isolated-dialogue-workspace',
    resolveId(id){if(id==='virtual:dialogue-review')return '\0'+id;},
    load(id){if(id==='\0virtual:dialogue-review')return entry;},
    configureServer(vite){vite.middlewares.use(async(req,res,next)=>{
      if(req.url?.split('?')[0]!=='/dialogue')return next();
      res.setHeader('Content-Type','text/html');
      res.end(await vite.transformIndexHtml(req.url,'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head><body><div id="app"></div><script type="module" src="/@id/virtual:dialogue-review"></script></body></html>'));
    });},
  }],
});
let browser;
const errors=[], checks=[];
try {
  await server.listen();const origin='http://127.0.0.1:'+server.httpServer.address().port;
  browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
  const page=await browser.newPage({viewport:{width:1440,height:1000},reducedMotion:'reduce'});
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{localStorage.setItem('app_primary_sidebar_collapsed','false');localStorage.setItem('app_workspace_sidebar_width','272');localStorage.setItem('dhe.color-theme','rose');});
  await page.route('**/*',route=>{
    const url=new URL(route.request().url());if(url.origin!==origin)return route.abort();
    if(!url.pathname.startsWith('/api/'))return route.continue();
    const json=body=>route.fulfill({json:body});
    if(url.pathname==='/api/chat/attachments' && url.searchParams.get('session_id')?.startsWith('new-'))return json([]);
    if(url.pathname==='/api/chat/attachments')return json([{attachment_ref:'fixture-'+url.searchParams.get('session_id'),file_name:url.searchParams.get('session_id')+'-制度.pdf',content_type:'application/pdf',size_bytes:1024,source_type:'document',content_truncated:false,created_at:new Date().toISOString()}]);
    if(url.pathname==='/api/chat/skills')return json({contractVersion:'chat-skill-shortcuts.v1',entries:[{skillId:'summary',displayName:'归纳资料要点',safeDescription:'根据获授权的资料整理要点',prompt:'请整理这份资料的关键要点。',available:true,reasonCode:null}]});
    if(url.pathname.includes('available'))return json({contractVersion:'available-managed-skills.v1',entries:[]});
    return route.fulfill({status:503,json:{detail:'isolated preview: unavailable'}});
  });
  await page.goto(origin+'/dialogue');await expect(page.locator('.message-list')).toBeVisible();
  for(const width of [1440,1680,1920]){
    await page.setViewportSize({width,height:1000});
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    await expect(page.locator('.composer-card')).toBeVisible();
    const geometry=await page.evaluate(()=>{
      const rect=s=>{const r=document.querySelector(s).getBoundingClientRect();return {x:r.x,right:r.right,y:r.y,bottom:r.bottom};};
      return {messages:rect('.message-list'),composer:rect('.composer-card'),files:rect('.session-attachment-trigger'),directory:rect('.directory-toggle'),overflow:document.documentElement.scrollWidth>innerWidth};
    });
    assert(!geometry.overflow,`page overflow ${width}`);
    for(const edge of ['x','right'])assert(Math.abs(geometry.messages[edge]-geometry.composer[edge])<2,`message alignment ${width} ${JSON.stringify(geometry)}`);
    for(const edge of ['y','bottom'])assert(Math.abs(geometry.files[edge]-geometry.directory[edge])<2,`toolbar alignment ${width}`);
    checks.push({width,geometry});
    await page.screenshot({path:path.join(output,`chat-${width}.png`)});
  }
  await page.getByRole('button',{name:'查看本会话附件',exact:true}).click();
  await expect(page.getByText('session-0-制度.pdf',{exact:true})).toBeVisible();await page.keyboard.press('Escape');
  await page.getByLabel('搜索已加载的对话',{exact:true}).fill('合同');await expect(page.locator('.session-item')).toHaveCount(1);
  const delayedHistory=await page.evaluate(()=>{
    const dialogue=window.fixture.dialogue, messages=dialogue.messagesBySession['session-2'];
    delete dialogue.messagesBySession['session-2'];
    return messages;
  });
  await page.locator('.session-main').click();
  await expect(page.locator('.welcome-title')).toBeVisible();
  await expect(page.locator('.session-rail')).not.toHaveClass(/is-collapsed/);
  await expect(page.locator('.sidebar')).not.toHaveClass(/collapsed/);
  await page.evaluate(messages=>{window.fixture.dialogue.messagesBySession['session-2']=messages;},delayedHistory);
  await expect(page.locator('.conversation-title')).toHaveCount(1);
  await expect(page.locator('.conversation-title')).toHaveText('采购合同条款解读');
  await expect(page.locator('.session-rail')).not.toHaveClass(/is-collapsed/);
  await page.getByRole('button',{name:'查看本会话附件',exact:true}).click();
  await expect(page.getByText('session-2-制度.pdf',{exact:true})).toBeVisible();await expect(page.getByText('session-0-制度.pdf',{exact:true})).toHaveCount(0);await page.keyboard.press('Escape');
  await page.getByLabel('搜索已加载的对话',{exact:true}).fill('');
  await page.getByRole('button',{name:'进行中',exact:true}).click();await expect(page.locator('.rail-empty')).toBeVisible();
  await page.getByRole('button',{name:'未读',exact:true}).click();await expect(page.locator('.session-item')).toHaveCount(1);
  await page.getByRole('button',{name:'全部',exact:true}).click();
  await page.getByRole('button',{name:'新建对话',exact:true}).click();await expect(page.locator('.welcome-title')).toBeVisible();
  await expect(page.locator('.sidebar')).toHaveClass(/collapsed/);
  await expect(page.locator('.session-rail')).toHaveClass(/is-collapsed/);
  await expect(page.locator('.conversation-header')).toHaveCount(0);
  const createBounds=await page.locator('.rail-create').boundingBox();assert(createBounds.width===30 && createBounds.height===30);
  for(const width of [1440,1680,1920]){await page.setViewportSize({width,height:1000});await page.screenshot({path:path.join(output,`welcome-${width}.png`)});}
  await page.locator('.welcome-starters button').first().click();await expect(page.locator('.composer-input')).not.toHaveValue('');
  assert.equal(await page.evaluate(()=>window.sent.length),0);
  await expect(page.getByRole('button',{name:'查看可用技能',exact:true})).toHaveCount(0);
  await page.locator('.composer-input').fill('/');
  await expect(page.locator('.skill-option').first()).toBeVisible();
  await expect(page.getByRole('button',{name:'发送消息',exact:true})).toBeDisabled();
  await page.keyboard.press('Escape');await expect(page.locator('.skill-menu')).toHaveCount(0);
  await page.locator('.composer-input').fill('/归纳');
  await expect(page.locator('.skill-option')).toHaveCount(1);
  await page.keyboard.press('Enter');
  await expect(page.locator('.skill-menu')).toHaveCount(0);
  await expect(page.locator('.composer-input')).toHaveValue('请整理这份资料的关键要点。');
  assert.equal(await page.evaluate(()=>window.sent.length),0);
  await page.getByRole('button',{name:'发送消息',exact:true}).click();await expect(page.locator('.message-list')).toBeVisible();
  assert.equal(await page.evaluate(()=>window.sent.length),1);
  await page.getByRole('button',{name:'展开对话历史',exact:true}).click();
  await page.getByRole('button',{name:'收起对话历史',exact:true}).click();await expect(page.locator('.session-rail')).toHaveClass(/is-collapsed/);
  await page.getByRole('button',{name:'展开对话历史',exact:true}).click();
  await page.evaluate(()=>window.fixture.sessions.hydrationError='隔离验证：历史会话暂不可用');
  await expect(page.locator('.history-sync-notice')).toContainText('历史会话未加载');await expect(page.getByRole('button',{name:'查看本会话附件',exact:true})).toBeDisabled();
  await page.goto(origin+'/dialogue?welcome');
  await expect(page.locator('.welcome-title')).toBeVisible();
  await expect(page.locator('.sidebar')).toHaveClass(/collapsed/);
  await expect(page.locator('.session-rail')).toHaveClass(/is-collapsed/);
  await page.emulateMedia({reducedMotion:'no-preference'});
  const motion=await page.evaluate(async()=>{
    const rail=document.querySelector('.session-rail'), workspace=document.querySelector('.dialogue-page');
    const primary=getComputedStyle(document.querySelector('.sidebar')), secondary=getComputedStyle(workspace);
    const result={primaryDuration:primary.transitionDuration,secondaryDuration:secondary.transitionDuration,primaryEasing:primary.transitionTimingFunction,secondaryEasing:secondary.transitionTimingFunction};
    document.querySelector('[aria-label="展开对话历史"]').click();
    await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
    const animation=workspace.getAnimations().find(a=>a.transitionProperty==='grid-template-columns');
    if(!animation)throw new Error('Missing secondary sidebar transition');
    animation.pause();animation.currentTime=90;
    await new Promise(resolve=>requestAnimationFrame(resolve));
    result.middleWidth=rail.getBoundingClientRect().width;
    animation.finish();
    return result;
  });
  assert(motion.primaryDuration.split(',').every(x=>x.trim()===motion.secondaryDuration));
  assert(motion.primaryEasing.split(',').every(x=>x.trim()===motion.secondaryEasing));
  assert(motion.middleWidth>64 && motion.middleWidth<272,JSON.stringify(motion));
  await page.getByRole('button',{name:'展开侧边栏',exact:true}).click();
  await page.locator('.composer-input').fill('草稿不触发自动收起');
  await expect(page.locator('.sidebar')).not.toHaveClass(/collapsed/);
  await expect(page.locator('.session-rail')).not.toHaveClass(/is-collapsed/);
  await page.getByRole('button',{name:'新建对话',exact:true}).click();
  await expect(page.locator('.sidebar')).toHaveClass(/collapsed/);
  await expect(page.locator('.session-rail')).toHaveClass(/is-collapsed/);
  await page.emulateMedia({reducedMotion:'reduce'});
  assert(await page.locator('.dialogue-page').evaluate(el=>parseFloat(getComputedStyle(el).transitionDuration)<=0.001));
  checks.push({motion});
  assert.deepEqual(errors,[]);
  writeFileSync(path.join(output,'checks.json'),JSON.stringify({checks,errors,interactions:['search','empty filter','unread filter','sidebar preserved during delayed history load','session attachment isolation','new conversation','starter drafts only','slash skill selection without send','welcome default collapse','manual expansion retained','matching sidebar motion','reduced motion','send','collapse','history error']},null,2));
  console.log(JSON.stringify({output,checks:checks.length,errors}));
} finally {await browser?.close();await server.close();}
