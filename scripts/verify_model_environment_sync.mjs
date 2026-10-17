// Real model page; synthetic metadata only, no business/model service calls.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync, unlinkSync } from 'node:fs';

const harness = readFileSync(new URL('./verify_theme_suite.mjs', import.meta.url), 'utf8');
const boundary = harness.indexOf('const checks = [];');
assert(boundary > 0, 'Shared isolated browser harness must exist');
const temporary = new URL('./.model-environment-sync-check.mjs', import.meta.url);
writeFileSync(temporary, harness.slice(0, boundary)
  .replace('logs/theme-suite-ui-20260911', 'artifacts/model-environment-sync-20261016') + String.raw`
const errors = [], writes = [];
let mode = 'compatibility', model = 'glm-example', enabled = true, fail = false;
try {
  await server.listen();
  const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
  browser = await chromium.launch({headless:true, executablePath: process.env.UI_BROWSER_PATH ||
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'});
  const page = await browser.newPage({viewport:{width:1440,height:1000},reducedMotion:'reduce'});
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', async route => {
    const url = new URL(route.request().url()), method = route.request().method();
    if (url.origin !== origin) return route.abort();
    if (!url.pathname.startsWith('/api/')) return route.continue();
    if (method !== 'GET') { writes.push(method + ' ' + url.pathname); return route.abort(); }
    const endpoint = url.pathname.replace('/api/model-access/v1', '');
    const fixtures = {
      '/environment': {schema_version:'environment-models.v1',enabled,runtime_mode:enabled?mode:null,
        models:enabled&&model?[{provider_key:'glm',model_id:model,role:'primary',credential_configured:true}]:[]},
      '/draft': {draft_id:'unpublished',revision:0,connections:[],models:[],purpose_bindings:[],validation_state:'draft',updated_at:'2026-10-16T00:00:00Z'},
      '/state': {activation_revision:0,disabled_connection_ids:[]},
      '/providers': [], '/destinations': [], '/releases': {items:[],next_cursor:null},
    };
    const fixture = url.pathname.startsWith('/api/model-access/v1') ? fixtures[endpoint] : fixtureFor(url.pathname+url.search,method);
    const failed = fail && endpoint === '/environment';
    return route.fulfill({status:failed?503:fixture===undefined?404:200,contentType:'application/json',
      body:JSON.stringify(failed?{detail:{message:'示例同步失败'}}:fixture??{})});
  });
  mkdirSync(output,{recursive:true});
  await page.goto(origin+'/__theme-suite?route=/admin/model-config');
  const cards=page.locator('.environment-card');
  await cards.first().waitFor();
  assert.equal(await cards.count(),1);
  assert.equal(await cards.getByRole('button').count(),0);
  await page.getByText('环境配置已识别',{exact:true}).waitFor();
  for (const width of [1440,390]) {
    await page.setViewportSize({width,height:1000});
    await page.screenshot({path:path.join(output,'environment-'+width+'.png'),fullPage:true});
    const scroll=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth}));
    assert(scroll.scroll<=scroll.width+1,JSON.stringify(scroll));
  }
  const reload=async()=>{await page.getByRole('button',{name:'重新加载',exact:true}).click();
    await page.getByRole('button',{name:'重新加载',exact:true}).waitFor({state:'visible'});
    await page.waitForFunction(()=>!document.querySelector('.model-page button').disabled);};
  model='glm-example-after-restart'; await reload();
  await cards.getByText(model,{exact:true}).waitFor(); assert.equal(await cards.count(),1);
  mode='managed'; await reload();
  await page.getByText('发布配置管理中',{exact:true}).waitFor();
  fail=true; await reload(); await page.getByRole('alert').filter({hasText:'环境配置同步失败'}).waitFor();
  assert.equal(await cards.count(),0);
  assert.equal(await page.getByRole('button',{name:'添加模型服务',exact:true}).first().isEnabled(),true);
  fail=false; enabled=false; await reload(); assert.equal(await cards.count(),0);
  await page.getByText('草稿尚未发布',{exact:true}).waitFor();
  enabled=true; model=''; await reload(); assert.equal(await cards.count(),0);
  assert.deepEqual(errors,[]); assert.deepEqual(writes,[]);
  console.log(JSON.stringify({checked:['desktop','mobile','reload','managed','failure','disabled','missing-key'],errors,writes,output}));
} finally { if(browser)await browser.close(); await server.close(); }
`);
try { await import(temporary.href); } finally { unlinkSync(temporary); }
