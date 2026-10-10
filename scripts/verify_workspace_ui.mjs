// Reuse the existing isolated Vue preview; no real authentication or business writes.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync, unlinkSync } from 'node:fs';

const harness = readFileSync(new URL('./verify_theme_suite.mjs', import.meta.url), 'utf8');
const boundary = harness.indexOf('const checks = [];');
assert(boundary > 0, 'Shared UI preview setup must exist');
const temporary = new URL('./.workspace-ui-preview.mjs', import.meta.url);
writeFileSync(temporary, harness.slice(0, boundary)
  .replace('logs/theme-suite-ui-20260911', 'artifacts/workspace-ui-20261008') + String.raw`
const errors = [], writes = [], requests = [], checks = [], observations = [];
try {
  await server.listen();
  const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
  browser = await chromium.launch({headless:true, executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
  const page = await browser.newPage({viewport:{width:1366,height:768}});
  page.on('pageerror', error => errors.push(error.message));
  let accessFailure = false;
  await page.route('**/*', async route => {
    const url = new URL(route.request().url()), method = route.request().method();
    if (url.origin !== origin) return route.abort();
    if (!url.pathname.startsWith('/api/')) return route.continue();
    requests.push(url.pathname);
    if (method !== 'GET') {
      writes.push(method + ' ' + url.pathname);
      return route.fulfill({status:403,json:{detail:'UI preview forbids writes'}});
    }
    let body = fixtureFor(url.pathname + url.search, method);
    if (url.pathname === '/api/model-access/v1/availability') body = {
      contract_version:'model-access.v1',availability_revision:'example-1',default_answer_method:'intranet',
      methods:['intranet','cloud','web_search'].map(answer_method=>({answer_method,available:true,recipients:[],model_summary:[]}))
    };
    if (url.pathname === '/api/sessions') body = body.map(item=>({...item,network_binding:{
      session_id:item.session_id,actor_id:'theme-fixture-user',workspace_id:'example-workspace',
      data_profile_version:'example-1',answer_method:'intranet',recipient_set_hash:'example-hash',revision:1,created_at:item.created_at
    }}));
    if (/^\/api\/admin\/knowledge-bases\/[^/]+\/access-control$/.test(url.pathname) && !accessFailure) {
      const kb_id = url.pathname.split('/')[4];
      body = {knowledge_base:{kb_id,name:'示例资料',owner_department_id:'example-department-1',classification_status:'CONFIRMED',governance_revision:1},grants:[]};
    }
    return route.fulfill({status:body===undefined?503:200,contentType:'application/json',body:JSON.stringify(body??{detail:'示例服务不可用，仅用于错误提示验收'})});
  });
  mkdirSync(output,{recursive:true});
  async function go(route) {
    await page.evaluate(async route=>{await window.themeTest.router.push(route);},route);
    await page.waitForTimeout(350);
  }
  async function capture(name) {
    await page.waitForTimeout(400); // Allow the existing page, drawer and color transitions to settle.
    const size = await page.evaluate(()=>({width:innerWidth,height:innerHeight,scrollWidth:document.documentElement.scrollWidth}));
    assert(size.scrollWidth<=size.width+1, name+' horizontal overflow');
    observations.push({name,...size});
    await page.screenshot({path:path.join(output,name+'.png')});
  }
  await page.goto(origin+'/__theme-suite');
  await page.locator('.recent-card .list-row').nth(2).waitFor();
  const recent = await page.locator('.recent-card .list-row').first().boundingBox();
  assert(recent.y+recent.height<768,'First recent work row must fit the laptop first screen');
  const draft = page.getByRole('textbox',{name:'输入问题',exact:true});
  const short = (await draft.boundingBox()).height;
  await draft.fill(Array(8).fill('输入较长问题时，输入框应随内容增长。').join('\n'));
  assert((await draft.boundingBox()).height>short,'Home input must grow with content');
  await draft.fill('');
  await draft.blur();
  await capture('home-laptop');
  await page.locator('.recent-card .list-row').nth(1).click();
  await page.locator('.message--assistant').waitFor();
  assert.equal(await page.evaluate(()=>window.themeTest.sessions.activeDialogueSessionId),'example-session-2');
  assert.equal(await page.evaluate(()=>window.themeTest.dialogue.sessionId),'example-session-2');
  checks.push('Home opens the chosen saved session');
  await capture('dialogue-laptop');
  await go('/');
  await page.locator('.kb-row').nth(1).click();
  await page.locator('.detail-title h1').waitFor();
  assert.equal(await page.evaluate(()=>window.themeTest.router.currentRoute.value.query.kb),'example-policy');
  assert.match(await page.locator('.detail-title h1').innerText(),/制度资料/);
  assert.equal(await page.locator('.access-settings').getAttribute('open'),null);
  const fileRow = await page.locator('.file-card tbody tr').first().boundingBox();
  assert(fileRow && fileRow.y+fileRow.height<768,'A file row must fit the laptop first screen');
  await capture('knowledge-detail-laptop');
  await page.locator('.access-settings > summary').click();
  await page.getByRole('button',{name:'企业全员',exact:false}).waitFor();
  await page.locator('.access-settings > summary').click();
  accessFailure = true;
  await page.locator('.access-card .refresh-btn').click();
  await page.locator('.access-error').waitFor();
  assert.equal(await page.locator('.access-settings').getAttribute('open'),null);
  assert(await page.locator('.access-error').isVisible(),'Governance errors remain visible while folded');
  accessFailure = false;
  checks.push('Knowledge target, first file row, native details and visible errors');
  await go('/');
  await go('/knowledge?kb=unknown-example');
  assert.equal(await page.locator('.detail-title').count(),0,'Unknown target must not show a previously selected knowledge base');
  await go('/');
  await go('/knowledge');
  const card = page.locator('.space-card').first();
  const trigger = card.locator('.action-menu__trigger');
  await trigger.click();
  assert.equal(await page.locator('.detail-title').count(),0,'Card menu must not open the card');
  assert(await page.getByRole('menuitem',{name:'删除知识库',exact:true}).isVisible());
  await page.keyboard.press('Escape');
  assert(await trigger.evaluate(el=>el===document.activeElement),'Escape restores trigger focus');
  await trigger.focus(); await page.keyboard.press('ArrowDown');
  assert(await page.getByRole('menuitem',{name:'删除知识库',exact:true}).evaluate(el=>el===document.activeElement));
  await page.keyboard.press('Tab');
  assert.equal(await page.getByRole('menu').count(),0);
  await capture('knowledge-laptop');
  await go('/admin/users');
  await page.locator('tbody .text-action').first().waitFor();
  const person = page.locator('tbody tr').first();
  assert.equal(await person.locator('.text-action').count(),1,'Keep only edit inline');
  const more = person.locator('.action-menu__trigger');
  await more.click();
  assert(await page.getByRole('menuitem',{name:'重置密码',exact:true}).isVisible());
  await page.keyboard.press('End');
  assert(!(await page.evaluate(()=>document.activeElement.disabled)),'Keyboard skips disabled items');
  await page.keyboard.press('Home');
  assert.equal(await page.evaluate(()=>document.activeElement.innerText),'重置密码');
  const menu = await page.getByRole('menu').boundingBox();
  assert(menu.y>=0 && menu.y+menu.height<=768 && menu.x+menu.width<=1366,'Menu is not clipped by table or viewport');
  await page.setViewportSize({width:1440,height:900});
  await page.waitForFunction(()=>!document.querySelector('.action-menu__panel'));
  assert.equal(await page.getByRole('menu').count(),0,'Resize closes menu safely');
  await more.click(); await page.locator('.page-head h1').click();
  assert.equal(await page.getByRole('menu').count(),0,'Outside click closes menu');
  await page.setViewportSize({width:1366,height:768});
  const typeSizes=await page.evaluate(()=>Object.fromEntries(['.page-head h1','tbody td','tbody .text-action'].map(selector=>[selector,parseFloat(getComputedStyle(document.querySelector(selector)).fontSize)])));
  assert(typeSizes['.page-head h1']<=32 && typeSizes['tbody td']>=13 && typeSizes['tbody .text-action']>=13,JSON.stringify(typeSizes));
  await capture('users-laptop');
  checks.push('Shared action menu isolation, keyboard, disabled items, viewport and outside click');
  await go('/dialogue');
  await page.evaluate(()=>{
    const d=window.themeTest.dialogue;
    d.messagesBySession[d.sessionId]=[{id:'example-thinking',role:'assistant',content:'',citations:[],status:'streaming',requestId:'example-request',
      traceSnapshot:{requestId:'example-request',workspaceTraceId:'example-trace',sessionId:d.sessionId,startedAt:Date.now(),context:null,route:null,retrieval:null,warnings:[],error:'',latencyMs:null},
      executionProgress:{schema_version:'execution-task-progress.v2',request_id:'example-request',agent_run_id:'example-run',sequence:4,plan_revision:1,phase:'analysis',status:'running',nodes:[{node_id:'example-step',ordinal:1,status:'completed'}]}
    }];
  });
  const orb=page.locator('canvas.thinking-orb');
  await orb.waitFor();
  assert.equal(await orb.count(),1);
  assert.equal(await orb.getAttribute('data-orb-state'),'solving');
  assert.equal(await page.locator('.assistant-thinking [role=status]').count(),1);
  assert.equal(await page.locator('.assistant-thinking').innerText(),'助手');
  assert.equal(await page.locator('.message--assistant').count(),0,'Waiting row must sit outside a message bubble');
  assert.equal(await page.locator('.execution-progress').count(),0,'No progress card while waiting');
  await capture('dialogue-thinking-laptop');
  const thinking=page.getByRole('button',{name:'查看本次处理过程',exact:true});
  await thinking.click();
  await page.locator('.evidence-column.drawer-open').waitFor();
  assert.equal(await page.locator('#evidence-drawer-title').innerText(),'处理过程');
  await page.locator('.technical-details summary').click();
  assert(await page.getByText('example-request',{exact:true}).isVisible());
  await capture('dialogue-thinking-processing-laptop');
  await page.locator('.technical-details summary').click();
  await page.keyboard.press('Escape');
  assert(await thinking.evaluate(el=>document.activeElement===el),'Drawer restores focus to the waiting button');
  await thinking.press('Enter');
  await page.locator('.evidence-column.drawer-open').waitFor();
  await page.keyboard.press('Escape');
  await thinking.press('Space');
  await page.locator('.evidence-column.drawer-open').waitFor();
  await page.keyboard.press('Escape');
  await page.evaluate(()=>{
    const d=window.themeTest.dialogue,m=d.messagesBySession[d.sessionId][0];
    m.status='error';m.content='示例：当前请求未通过路由校验。';m.executionProgress.status='failed';
    m.traceSnapshot={requestId:'example-request',workspaceTraceId:'example-trace',sessionId:d.sessionId,startedAt:Date.now()-2500,context:null,route:null,retrieval:null,warnings:[],error:'example_route_error',latencyMs:2500};
  });
  await page.locator('.message__failure-help').waitFor();
  assert.equal(await orb.count(),0,'Terminal error stops the orb');
  assert((await page.locator('.message--assistant').innerText()).includes('当前请求未通过路由校验'));
  await page.getByRole('button',{name:'查看处理详情',exact:true}).click();
  const technical=page.locator('.technical-details');
  await technical.waitFor();
  assert.equal(await technical.getAttribute('open'),null);
  assert.equal(await page.getByText('example-request',{exact:true}).isVisible(),false);
  await capture('dialogue-processing-laptop');
  await technical.locator('summary').click();
  assert(await page.getByText('example-request',{exact:true}).isVisible());
  checks.push('Waiting orb opens the current processing drawer by click, Enter and Space; Escape restores focus; terminal failure preserves server message and request ID');
  await go('/');
  for (const id of ['original','slate','apricot','violet']) {
    await page.locator('.theme-picker__trigger').click();
    await page.getByRole('menuitemradio').nth(['original','slate','apricot','violet'].indexOf(id)).click();
    await page.waitForFunction(id=>document.documentElement.dataset.colorTheme===id,id);
    const colors=await page.evaluate(()=>{
      const s=getComputedStyle(document.documentElement);
      return ['--c-text-muted','--c-bg','--c-surface','--c-surface-soft'].map(v=>s.getPropertyValue(v).trim());
    });
    const luminance=hex=>hex.slice(1).match(/../g).map(v=>parseInt(v,16)/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((sum,v,i)=>sum+v*[.2126,.7152,.0722][i],0);
    const ratios=colors.slice(1).map(color=>(luminance(color)+.05)/(luminance(colors[0])+.05));
    assert(ratios.every(r=>r>=4.5),id+' muted text contrast '+ratios);
    observations.push({theme:id,colors,contrast:ratios});
    await capture('home-'+id);
  }
  checks.push('All four themes meet 4.5:1 for muted text on common opaque surfaces');
  await page.locator('.theme-picker__trigger').click();
  await page.getByRole('menuitemradio').first().click();
  await page.setViewportSize({width:1680,height:1050});
  await capture('home-desktop');
  await go('/login');
  await capture('login-desktop');
  await page.evaluate(()=>{
    const auth=window.themeTest.auth;
    auth.accessContext={...auth.accessContext,capabilities:auth.accessContext.capabilities.filter(c=>c!=='knowledge.kb.manage')};
  });
  const readerStart=requests.length;
  await go('/');
  await page.locator('.kb-row').nth(1).click();
  await page.locator('.readable-space-card.is-linked').waitFor();
  assert.equal(await page.locator('.readable-space-card.is-linked').getAttribute('id'),'knowledge-example-policy');
  assert(await page.locator('.readable-space-card.is-linked').evaluate(el=>el===document.activeElement));
  assert(!requests.slice(readerStart).some(url=>url.startsWith('/api/admin/')),'Reader navigation must not call management APIs');
  await capture('knowledge-reader-desktop');
  checks.push('Reader entry focuses only its authorized knowledge card without management requests');
  assert(!requests.some(url=>url.includes('/unknown-example/')),'Unknown links must not fetch a target');
  assert.deepEqual(errors,[]); assert.deepEqual(writes,[]);
  writeFileSync(path.join(output,'browser-checks.json'),JSON.stringify({checks,observations,errors,writes},null,2));
  console.log('PASS: '+checks.join('; '));
  console.log(output);
} finally {
  await browser?.close(); await server.close();
}
`);
try {
  await import(temporary.href);
} finally {
  unlinkSync(temporary);
}
