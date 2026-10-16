// Design evidence only: real Vue routes, existing synthetic GET fixtures, no live fallback.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync, unlinkSync } from 'node:fs';
const original = readFileSync(new URL('./verify_theme_suite.mjs', import.meta.url), 'utf8');
const boundary = original.indexOf('const checks = [];');
assert(boundary > 0);
const temporary = new URL('./.ui-systematic-evidence-20261016.mjs', import.meta.url);
const prefix = original.slice(0, boundary).replace('logs/theme-suite-ui-20260911', 'logs/ui-systematic-20261016/baseline');
writeFileSync(temporary, prefix + String.raw`
const observations=[], errors=[], writes=[], unsupported=new Set(), interactions=[];
const at='2026-10-16T00:00:00Z';
const roles=['示例管理员','示例分析人员','示例只读人员'].map((name,index)=>({id:'example-role-'+index,key:['admin','analyst','viewer'][index],name,
 description:'界面检查的合成角色说明。',type:'BUILTIN',status:'ACTIVE',protected:true,version:1,capability_count:3,member_count:index+1,
 created_by:'example-operator',created_at:at,updated_at:at,actions:Object.fromEntries(['edit','activate','deactivate','set_capabilities'].map(k=>[k,{allowed:false,reason:'示例内置角色'}]))}));
const catalog=capabilities.slice(0,3).map(key=>({key,module:'identity',name:'示例权限',description:'仅用于界面检查',risk_level:'LOW',builtin:true}));
try {
 await server.listen(); const origin='http://127.0.0.1:'+server.httpServer.address().port;
 browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
 const page=await browser.newPage({viewport:{width:1680,height:1050},reducedMotion:'reduce'});
 page.on('pageerror',e=>errors.push({route:page.url(),message:e.message}));
 await page.route('**/*',async route=>{
  const u=new URL(route.request().url()),method=route.request().method();
  if(u.origin!==origin)return route.abort();
  if(!u.pathname.startsWith('/api/'))return route.continue();
  if(!['GET','HEAD'].includes(method)){writes.push(method+' '+u.pathname);return route.fulfill({status:403,json:{detail:'UI design audit forbids writes'}});}
  let body=fixtureFor(u.pathname+u.search,method);
  if(u.pathname==='/api/admin/roles')body={items:roles};
  if(u.pathname==='/api/admin/capabilities')body=catalog;
  const match=u.pathname.match(/^\/api\/admin\/roles\/(example-role-\d+)(?:\/(capabilities|users))?$/);
  if(match){const item=roles.find(x=>x.id===match[1]);body=match[2]==='capabilities'?{role:item,capabilities:catalog}:match[2]==='users'?{items:[],total:0}:item;}
  if(body===undefined)unsupported.add(u.pathname);
  return route.fulfill({status:body===undefined?503:200,json:body??{detail:'未提供此接口的合成响应，用于检查不可用状态。'}});
 });
 mkdirSync(output,{recursive:true});
 const routes=['/','/knowledge','/knowledge?kb=example-policy','/dialogue','/business','/attachments',
 ...[...readFileSync(path.join(root,'apps/web/src/modules/console/routes.ts'),'utf8').matchAll(/"(\/admin\/[^\"]+)":\s*(?:\(\)|\n)/g)].map(m=>m[1]),'/admin/profile','/login','/change-password'];
 await page.goto(origin+'/__theme-suite?route=/');await page.locator('.app-shell').waitFor();
 for(const width of [1440,1680,1920]){
  await page.setViewportSize({width,height:width===1440?900:width===1920?1080:1050});
  for(const route of routes){
   await page.evaluate(async route=>{await window.themeTest.router.push(route)},route);
   await page.waitForTimeout(300);
   const data=await page.evaluate(()=>{
    const visible=e=>!!e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden';
    const rect=e=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height}};
    const small=[...document.querySelectorAll('h1,h2,h3,p,small,td,th,button,label')].filter(visible).filter(e=>parseFloat(getComputedStyle(e).fontSize)<12);
    return {width:innerWidth,scrollWidth:document.documentElement.scrollWidth,
     headings:[...document.querySelectorAll('h1,h2,h3')].filter(visible).map(e=>({text:e.textContent.trim(),...rect(e)})),
     unnamedButtons:[...document.querySelectorAll('button')].filter(visible).filter(e=>!(e.innerText.trim()||e.getAttribute('aria-label')||e.getAttribute('title'))).map(e=>({html:e.outerHTML.slice(0,300),...rect(e)})),
     smallText:small.slice(0,16).map(e=>({text:e.textContent.trim().slice(0,80),size:getComputedStyle(e).fontSize})),
     alerts:[...document.querySelectorAll('[role=alert],.error,.state-panel')].filter(visible).map(e=>e.textContent.trim().slice(0,180)),
     dialogs:[...document.querySelectorAll('[role=dialog],.modal')].filter(visible).map(e=>({role:e.getAttribute('role'),label:e.getAttribute('aria-label')}))};
   });
   const name=route.replace(/[^a-z0-9]+/gi,'-').replace(/^-|-$/g,'')||'home';
   await page.screenshot({path:path.join(output,name+'-'+width+'.png')});
   observations.push({route,...data});
  }
 }
 await page.setViewportSize({width:1680,height:1050});
 await page.evaluate(async()=>{await window.themeTest.router.push('/admin/users')});
 await page.getByRole('button',{name:'编辑',exact:true}).first().waitFor();
 await page.getByRole('button',{name:'编辑',exact:true}).first().click();
 await page.locator('.modal').waitFor();
 const modal=await page.locator('.modal').evaluate(e=>({role:e.getAttribute('role'),ariaModal:e.getAttribute('aria-modal'),
  focusInside:e.contains(document.activeElement),unnamedCloseButtons:[...e.querySelectorAll('header button')].filter(b=>!(b.innerText||b.getAttribute('aria-label')||b.getAttribute('title'))).length}));
 await page.screenshot({path:path.join(output,'user-edit-dialog.png')});
 await page.keyboard.press('Escape');
 interactions.push({flow:'打开人员编辑→检查焦点与语义→Escape',...modal,escapeClosed:await page.locator('.modal').count()===0});
 if(await page.locator('.modal').count())await page.getByRole('button',{name:'取消',exact:true}).click();
 await page.getByPlaceholder('搜索姓名、账号、部门或邮箱').fill('no-matching-synthetic-user');
 await page.waitForTimeout(600);
 interactions.push({flow:'人员搜索无结果',text:await page.locator('.directory').innerText()});
 await page.screenshot({path:path.join(output,'user-search-empty.png')});
 const report={observations,interactions,errors,writes,unsupported:[...unsupported],evidenceMode:'real Vue / synthetic API / no live services'};
 writeFileSync(path.join(output,'observations.json'),JSON.stringify(report,null,2));
 console.log(JSON.stringify({pages:routes.length,viewportPasses:observations.length,interactions,errors:errors.length,writes:writes.length,unsupported:unsupported.size,output}));
 assert.equal(writes.length,0,'Audit must not issue business writes');
} finally {if(browser)await browser.close();await server.close();}
`);
try { await import(temporary.href); } finally { unlinkSync(temporary); }
