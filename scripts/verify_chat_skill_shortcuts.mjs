// Real Vue/Edge interaction with synthetic, read-only API fixtures; no model/tool calls.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync, unlinkSync } from 'node:fs';

const harness = readFileSync(new URL('./verify_theme_suite.mjs', import.meta.url), 'utf8');
const boundary = harness.indexOf('const checks = [];');
assert(boundary > 0);
const temporary = new URL('./.chat-skill-shortcuts-preview.mjs', import.meta.url);
writeFileSync(temporary, harness.slice(0, boundary)
  .replace('logs/theme-suite-ui-20260911', 'artifacts/chat-skill-shortcuts-20261008') + String.raw`
const errors = [], writes = [], checks = [];
const shortcut = {skillId:'knowledge.answer-policy',displayName:'授权知识问答',
  safeDescription:'在已授权的知识范围内检索并回答问题。',prompt:'请根据我有权限访问的知识库回答：',available:true,reasonCode:null};
let menuState = 'ready', listRequests = 0;
try {
  await server.listen();
  const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
  browser = await chromium.launch({headless:true, executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
  const page = await browser.newPage({viewport:{width:1366,height:768}});
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', async route => {
    const url = new URL(route.request().url()), method = route.request().method();
    if (url.origin !== origin) return route.abort();
    if (!url.pathname.startsWith('/api/')) return route.continue();
    if (method !== 'GET') { writes.push(method+' '+url.pathname); return route.fulfill({status:403,json:{detail:'Writes forbidden in preview'}}); }
    if (url.pathname === '/api/chat/skills') {
      listRequests++;
      if (menuState === 'error') return route.fulfill({status:503,json:{detail:{code:'skill_shortcuts_unavailable'}}});
      const entries = menuState === 'empty' ? [] : menuState === 'disabled' ? [{...shortcut,available:false,reasonCode:'knowledge_scope_empty'}] :
        menuState === 'navigation' ? [shortcut,{...shortcut,skillId:'synthetic.disabled',available:false,reasonCode:'skill_chat_path_unavailable'},
          {...shortcut,skillId:'synthetic.second',displayName:'第二个合成入口',prompt:'第二个合成提问：'}] : [shortcut];
      return route.fulfill({json:{contractVersion:'chat-skill-shortcuts.v1',entries}});
    }
    let body = fixtureFor(url.pathname+url.search, method);
    if (url.pathname === '/api/model-access/v1/availability') body = {
      contract_version:'model-access.v1',availability_revision:'example-1',default_answer_method:'intranet',
      methods:['intranet','cloud','web_search'].map(answer_method=>({answer_method,available:true,recipients:[],model_summary:[]}))
    };
    if (url.pathname === '/api/sessions') body = body.map(item=>({...item,network_binding:{
      session_id:item.session_id,actor_id:'theme-fixture-user',workspace_id:'example-workspace',
      data_profile_version:'example-1',answer_method:'intranet',recipient_set_hash:'example-hash',revision:1,created_at:item.created_at
    }}));
    return route.fulfill({status:body===undefined?503:200,json:body??{detail:'Synthetic service unavailable'}});
  });
  await page.goto(origin+'/__theme-suite?route=/dialogue');
  const input = page.getByRole('combobox',{name:'输入对话问题',exact:true});
  await input.waitFor();
  await page.waitForFunction(()=>!document.querySelector('textarea[aria-label="输入对话问题"]')?.disabled);
  assert(await input.isEnabled());
  const options = page.getByRole('option');
  const send = page.getByRole('button',{name:'发送消息',exact:true});
  await input.fill('/');
  await options.first().waitFor();
  assert.equal(await input.getAttribute('aria-expanded'),'true');
  assert(await send.isDisabled(), 'Slash lookup must not be sent as a chat/attachment request');
  assert.equal(await options.first().getAttribute('aria-selected'),'true');
  mkdirSync(output,{recursive:true});
  await page.screenshot({path:path.join(output,'menu-desktop.png')});
  await input.press('Enter');
  assert.equal(await input.inputValue(),shortcut.prompt);
  assert.equal(await options.count(),0);
  assert.equal(writes.length,0,'Selecting a Skill must not send a message or invoke a tool');
  checks.push('Slash opens an authorized menu; Enter only fills the prompt');

  await input.fill('/知识'); await options.first().waitFor();
  assert.equal(await options.count(),1);
  await input.fill('/nonexistent'); await page.getByText('没有匹配的技能',{exact:true}).waitFor();
  await input.press('Enter'); assert.equal(await input.inputValue(),'/nonexistent');
  await input.press('Escape'); assert.equal(await input.getAttribute('aria-expanded'),'false');
  assert(await send.isDisabled());
  for (const value of ['https://example.com/a','/api/example','说明 / 斜杠']) {
    await input.fill(value); assert.equal(await options.count(),0);
  }
  checks.push('Search, empty match, Escape and ordinary URL/path input');

  menuState = 'navigation'; await input.fill(''); await input.fill('/'); await options.nth(2).waitFor();
  await input.press('ArrowDown'); assert.equal(await options.nth(2).getAttribute('aria-selected'),'true');
  await input.press('ArrowUp'); assert.equal(await options.first().getAttribute('aria-selected'),'true');
  await input.dispatchEvent('keydown',{key:'Enter',isComposing:true}); assert.equal(await input.inputValue(),'/');
  await options.nth(2).click(); assert.equal(await input.inputValue(),'第二个合成提问：');
  checks.push('Arrow navigation skips unavailable rows; IME Enter is preserved; mouse selection works');

  menuState = 'disabled'; await input.fill('/'); await options.first().waitFor();
  assert.equal(await options.first().getAttribute('aria-disabled'),'true');
  await input.press('Enter'); await options.first().dispatchEvent('click'); assert.equal(await input.inputValue(),'/');
  checks.push('Unavailable Skill cannot be selected');

  menuState = 'empty'; await input.fill(''); await input.fill('/');
  await page.getByText('暂无可用 Skill',{exact:true}).waitFor();
  menuState = 'error'; await input.fill(''); await input.fill('/');
  await page.getByText('技能列表暂不可用，请重试',{exact:true}).waitFor();
  assert.equal(await options.count(),0);
  menuState = 'ready'; await page.getByRole('button',{name:'重试',exact:true}).click(); await options.first().waitFor();
  assert(listRequests >= 7,'Reopened menus must refresh rather than reuse stale authorization');
  checks.push('Explicit empty/failure state and retry without static fallback');

  await page.setViewportSize({width:390,height:844});
  const box = await page.locator('.skill-menu').boundingBox();
  assert(box && box.x >= 0 && box.x+box.width <= 391);
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  await page.screenshot({path:path.join(output,'menu-mobile.png')});
  checks.push('Mobile menu fits without horizontal overflow');
  assert.deepEqual(errors,[]); assert.deepEqual(writes,[]);
  const result = {checks,listRequests,pageErrors:errors,writes,modelCalls:0,toolCalls:0,source:'synthetic API fixtures'};
  writeFileSync(path.join(output,'result.json'),JSON.stringify(result,null,2));
  process.stdout.write(JSON.stringify(result)+'\n');
} finally { await browser?.close(); await server.close(); }
`);
try { await import(temporary.href); } finally { unlinkSync(temporary); }
