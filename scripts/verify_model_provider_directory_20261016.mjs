// Real Vue on an isolated fixture server. No production credentials or provider calls.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync, unlinkSync } from 'node:fs';

const shared = readFileSync(new URL('./verify_theme_suite.mjs', import.meta.url), 'utf8');
const boundary = shared.indexOf('const checks = [];');
assert(boundary > 0);
const temporary = new URL('./.model-directory-check.mjs', import.meta.url);
const fixtures = String.raw`
const writes = [], errors = [], observations = [];
const directory = [['glm','智谱 AI','glm'],['openai','OpenAI','openai_compatible'],['ollama','Ollama','ollama'],
  ['deepseek','DeepSeek','openai_compatible'],['qwen','通义千问 · 百炼','openai_compatible'],['doubao','豆包 · 火山方舟','openai_compatible'],
  ['moonshot','Kimi · Moonshot','openai_compatible'],['minimax','MiniMax','openai_compatible'],['siliconflow','硅基流动','openai_compatible'],
  ['gemini','Google Gemini','openai_compatible'],['openrouter','OpenRouter','openai_compatible'],['custom','自定义兼容服务','openai_compatible'],['jina','Jina AI','jina_rerank']]
  .map(([provider_key,display_name,adapter])=>({provider_key,display_name,adapter_ids:[adapter],catalog_discovery:'unsupported'}));
const modelDraft = {draft_id:'synthetic-draft',revision:1,validation_state:'draft',updated_at:'2026-10-16T00:00:00Z',
  connections:[{connection_id:'synthetic-glm',revision:1,display_name:'智谱 AI',provider_key:'glm',adapter_id:'glm',service_kind:'model',base_url:'https://model.invalid/v1',destination_id:'synthetic-destination',destination_revision:1,credential_configured:true,credential_source:'encrypted',state:'ready'}],
  models:[{model_entry_id:'synthetic-model',revision:1,connection_id:'synthetic-glm',model_id:'sample-chat',display_name:'示例对话模型',model_kind:'chat',capabilities:{context_tokens:32000,max_output_tokens:4096},metadata_provenance:{source:'admin_confirmed'},catalog_presence:'manual',validation_state:'ready'}],
  purpose_bindings:[{purpose_id:'answer',network_mode:'connected',model_entry_id:'synthetic-model',model_revision:1,timeout_seconds:30,max_output_tokens:4096}],search_service:null};
function modelFixture(url) {
  if(!url.pathname.startsWith('/api/model-access/v1/')) return fixtureFor(url.pathname+url.search,'GET');
  const endpoint=url.pathname.split('/').at(-1);
  return {draft:modelDraft,state:{activation_revision:0,disabled_connection_ids:[]},providers:directory,
    destinations:[{destination_id:'synthetic-destination',destination_revision:1,display_name:'合成验证接收方',network_mode:'connected',base_url:'https://model.invalid/v1'}],
    releases:{items:[],next_cursor:null},availability:{contract_version:'model-access.v1',availability_revision:'synthetic',methods:[]},
    catalog:{catalog_version:'synthetic-v1',entries:[],refresh_state:'unsupported'}}[endpoint];
}
`;
let prefix = shared.slice(0, boundary)
  .replace('logs/theme-suite-ui-20260911', 'logs/model-provider-directory-20261016/browser')
  .replace('const server = await createServer', fixtures + '\nconst server = await createServer')
  .replace('initializeColorTheme();', "localStorage.setItem('dhe.color-theme','slate'); initializeColorTheme();")
  .replace(/<div style="position:fixed;[^]*?未连接业务服务<\/div>/, '')
  .replace('configureServer(vite){', String.raw`configureServer(vite){
      vite.middlewares.use('/api', (req,res) => {
        if(!['GET','HEAD'].includes(req.method)) { writes.push(req.method+' '+req.url); res.statusCode=403; res.end(); return; }
        const fixture=modelFixture(new URL('/api'+req.url,'http://fixture.invalid'));
        res.setHeader('Content-Type','application/json'); res.statusCode=fixture===undefined?503:200;
        res.end(JSON.stringify(fixture??{detail:'Synthetic service unavailable'}));
      });`);
writeFileSync(temporary, prefix + String.raw`
try {
  await server.listen();
  const origin='http://127.0.0.1:'+server.httpServer.address().port;
  browser=await chromium.launch({headless:true,executablePath:process.env.UI_BROWSER_PATH||'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
  const page=await browser.newPage({viewport:{width:1600,height:1050},reducedMotion:'reduce'});
  page.on('pageerror', error=>errors.push(error.message));
  mkdirSync(output,{recursive:true});
  await page.goto(origin+'/__theme-suite?route=/admin/model-config');
  await page.locator('.provider-row').first().waitFor();
  for(const width of [1280,1600,1920,2560]) {
    await page.setViewportSize({width,height:1050}); await page.waitForTimeout(150);
    const geometry=await page.evaluate(()=>{
      const box=selector=>{const r=document.querySelector(selector).getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height};};
      return {width:innerWidth,scroll:document.documentElement.scrollWidth,purpose:box('.purpose-panel'),service:box('.service-panel'),
        columns:getComputedStyle(document.querySelector('.provider-grid')).gridTemplateColumns.split(' ').length,
        row:box('.provider-row'),rows:document.querySelectorAll('.provider-row').length,
        brokenImages:[...document.querySelectorAll('.provider-icon img')].filter(el=>!el.complete||el.naturalWidth===0).length};
    });
    assert(geometry.scroll<=width+1,JSON.stringify(geometry));
    assert(geometry.purpose.height<=90,JSON.stringify(geometry));
    assert(geometry.row.height<=80,JSON.stringify(geometry));
    assert.equal(geometry.rows,12); assert.equal(geometry.brokenImages,0);
    assert(geometry.columns>=2&&geometry.columns<=3,JSON.stringify(geometry));
    await page.screenshot({path:path.join(output,'directory-'+width+'.png')}); observations.push(geometry);
  }
  const search=page.getByRole('textbox',{name:'搜索模型服务'});
  await search.fill('deepseek'); assert.equal(await page.locator('.provider-row').count(),1);
  const opener=page.getByRole('button',{name:'配置 DeepSeek',exact:true}); await opener.click();
  assert.equal(await page.getByRole('combobox',{name:'供应商',exact:true}).textContent().then(text=>text.trim()),'DeepSeek');
  assert.equal(await page.getByLabel('模型 ID 1',{exact:true}).inputValue(),'');
  assert.equal(writes.length,0);
  await page.getByLabel('API Key',{exact:true}).fill('synthetic-unsaved');
  await page.keyboard.press('Escape');
  assert.equal(await page.getByRole('region',{name:'添加模型连接'}).count(),0);
  assert(await opener.evaluate(el=>el===document.activeElement));
  await search.fill('unknown'); assert.equal(await page.locator('.provider-row').count(),0);
  assert(await page.getByRole('status').last().isVisible());
  await search.fill('');
  await page.evaluate(()=>{window.themeTest.auth.accessContext.capabilities=['model_access.read'];});
  assert.equal(await page.getByRole('button',{name:'配置 DeepSeek',exact:true}).isDisabled(),true);
  assert.equal(writes.length,0); assert.deepEqual(errors,[]);
  writeFileSync(path.join(output,'observations.json'),JSON.stringify({observations,errors,writes},null,2));
  console.log(JSON.stringify({screens:observations.length,errors,writes,output}));
  if(process.env.TASTE_INSPECT==='1') {
    const {spawn}=await import('node:child_process');
    const inspector='C:/Users/19161/.codex/skills/design-taste-frontend/scripts/inspect.mjs';
    const stdout=[];
    const exitCode=await new Promise((resolve,reject)=>{
      const child=spawn(process.execPath,[inspector,origin+'/__theme-suite?route=/admin/model-config','--widths','1280,1600,1920','--out',path.join(output,'taste'),'--json'],{env:{...process.env,CHROME_PATH:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'}});
      child.stdout.on('data',data=>stdout.push(data)); child.stderr.on('data',data=>process.stderr.write(data)); child.on('error',reject); child.on('close',resolve);
    });
    writeFileSync(path.join(output,'taste-output.json'),Buffer.concat(stdout));
    console.log('Taste inspector exit:',exitCode);
  }
} finally { if(browser) await browser.close(); await server.close(); }
`);
try { await import(temporary.href); } finally { unlinkSync(temporary); }
