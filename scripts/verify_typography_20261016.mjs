// Real Vue surfaces, isolated synthetic fixtures; no login or business writes.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync, unlinkSync } from 'node:fs';

const shared = readFileSync(new URL('./verify_theme_suite.mjs', import.meta.url), 'utf8');
const boundary = shared.indexOf('const checks = [];');
assert(boundary > 0);
const temporary = new URL('./.typography-check.mjs', import.meta.url);
writeFileSync(temporary, shared.slice(0, boundary)
  .replace('logs/theme-suite-ui-20260911', 'logs/typography-20261016/browser') + String.raw`
const observations = [], errors = [], writes = [], findings = [];
const modelDraft = {draft_id:'synthetic-draft',revision:1,validation_state:'draft',updated_at:'2026-10-16T00:00:00Z',
  connections:[{connection_id:'synthetic-service',revision:1,display_name:'示例模型服务',provider_key:'compatible',adapter_id:'openai_compatible',service_kind:'model',base_url:'https://model.invalid/v1',destination_id:'synthetic-destination',destination_revision:1,credential_configured:true,credential_source:'encrypted',state:'ready'}],
  models:[{model_entry_id:'synthetic-model',revision:1,connection_id:'synthetic-service',model_id:'sample-chat',display_name:'示例对话模型',model_kind:'chat',capabilities:{context_tokens:32000,max_output_tokens:4096},metadata_provenance:{source:'admin_confirmed'},catalog_presence:'manual',validation_state:'ready'}],
  purpose_bindings:[{purpose_id:'answer',network_mode:'connected',model_entry_id:'synthetic-model',model_revision:1,timeout_seconds:30,max_output_tokens:4096}],search_service:null};
function extraFixture(url) {
  if(url.pathname.startsWith('/api/model-access/v1/')) {
    const endpoint=url.pathname.split('/').at(-1);
    return {draft:modelDraft,state:{activation_revision:0,disabled_connection_ids:[]},providers:[],destinations:[],releases:{items:[],next_cursor:null},availability:{methods:[]}}[endpoint];
  }
  if(/^\/api\/admin\/operations\/requests\/[^/]+$/.test(url.pathname)) {
    const id=url.pathname.split('/').at(-1);
    return {schema_version:'operation-snapshot.v1',request_id:id,trace_id:id,generated_at:'2026-10-16T00:00:00Z',overall_status:'partial',
      runtime:{release_id:'synthetic-release',configuration_version:'synthetic-v1',capability_registry_version:null,data_profile_version:null,source_binding_version:null,policy_snapshot_version:null,index_versions:[]},
      stages:['query_routing','execution','evidence','analysis','delivery'].map((layer,index)=>({layer,status:index?'not_recorded':'succeeded',authority:index?'none':'primary',source_kinds:index?[]:['runtime_span'],duration_ms:index?null:10,artifact_refs:[],metrics:[],reason_codes:[index?'SOURCE_NOT_RECORDED':'ROUTING_RUNTIME_SPAN_RECORDED']})),
      metrics:[],availability:[{source_kind:'query_log',status:'available',reason_codes:['QUERY_LOG_AVAILABLE']}],
      audit_summary:{record_count:0,allowed_count:0,denied_count:0,failed_count:0,reason_codes:[]}};
  }
}
try {
  await server.listen();
  const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
  browser = await chromium.launch({headless:true, executablePath:process.env.UI_BROWSER_PATH || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
  const page = await browser.newPage({viewport:{width:1680,height:1050},reducedMotion:'reduce'});
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', async route => {
    const url = new URL(route.request().url()), method = route.request().method();
    if(url.origin !== origin) return route.abort();
    if(!url.pathname.startsWith('/api/')) return route.continue();
    if(!['GET','HEAD'].includes(method)) {
      writes.push(method+' '+url.pathname);
      return route.fulfill({status:403,json:{detail:'Visual verification forbids writes'}});
    }
    const data = extraFixture(url) ?? fixtureFor(url.pathname+url.search, method);
    return route.fulfill({status:data===undefined?503:200,json:data??{detail:'Synthetic service unavailable'}});
  });
  mkdirSync(output,{recursive:true});
  await page.goto(origin+'/__theme-suite?route=/dialogue');
  await page.locator('.app-shell').waitFor();
  await page.waitForTimeout(500);
  await page.evaluate(() => {
    const store = window.themeTest.dialogue;
    store.messagesBySession[store.sessionId] = [
      {id:'type-question',role:'user',content:'介绍一下示例材料公司的产品优势。',citations:[],status:'complete',createdAt:'2026-10-16T00:00:00Z'},
      {id:'type-answer',role:'assistant',content:'## 示例材料公司\n\n这是一段用于检查中文阅读效果的合成回答，不代表真实企业事实。正文应当清楚、安静，标题只强调结构，不与内容争抢注意力。\n\n### 产品优势\n\n- **工艺能力**：同一段文字中的中文、English 与 2026 年数据保持协调。\n- **资料边界**：没有依据的结论需要明确说明，引用和限制信息保持可读。\n\n| 指标 | 示例值 |\n| --- | --- |\n| 示例数量 | 1,280.00 |\n| 示例单价 | 7,250.00 |\n\n以上内容仅用于界面排版验收。',citations:[],status:'complete',createdAt:'2026-10-16T00:00:00Z'},
    ];
  });
  const routes = ['/dialogue','/admin/traces','/admin/users','/admin/roles','/admin/model-config','/admin/query-catalog','/admin/dictionaries','/knowledge','/'];
  async function inspect(route,width,scale=1) {
    await page.evaluate(async route => window.themeTest.router.push(route), route);
    await page.waitForTimeout(700);
    await page.evaluate(scale => document.documentElement.style.setProperty('font-size',(16*scale)+'px','important'),scale);
    await page.waitForTimeout(100);
    const reading = await page.evaluate(() => {
      const visible = el => el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden';
      const sample = selector => [...document.querySelectorAll(selector)].filter(visible).slice(0,8).map(el => {
        const css=getComputedStyle(el);
        return {text:el.textContent.trim().slice(0,64),size:css.fontSize,weight:css.fontWeight,family:css.fontFamily,lineHeight:css.lineHeight,width:el.getBoundingClientRect().width};
      });
      const small = [...document.querySelectorAll('p,small,code,dt,dd,label,button,th,td,span')].filter(visible)
        .filter(el=>el.textContent.trim() && !el.closest('.katex,[aria-hidden="true"],.book-cover') && parseFloat(getComputedStyle(el).fontSize)<12);
      return {viewport:innerWidth,scrollWidth:document.documentElement.scrollWidth,rootSize:getComputedStyle(document.documentElement).fontSize,
        headings:sample('h1,h2,h3'),body:sample('.safe-markdown p,.message__content,.summary-copy'),
        metadata:sample('.request-row span,.stage-rail code,.runtime-meta dt,.runtime-meta dd'),
        small:small.slice(0,8).map(el=>({text:el.textContent.trim().slice(0,50),size:getComputedStyle(el).fontSize})),
        clipping:[...document.querySelectorAll('h1,h2,h3,button')].filter(visible).filter(el=>{
          const css=getComputedStyle(el); return el.scrollHeight>el.clientHeight+2 && ['hidden','clip'].includes(css.overflowY);
        }).map(el=>el.textContent.trim().slice(0,50))};
    });
    const id=(route==='/'?'home':route.replaceAll('/','-').slice(1))+'-'+width+(scale===1?'':'-text200');
    await page.screenshot({path:path.join(output,id+'.png'),fullPage:route==='/admin/traces'});
    observations.push({route,scale,...reading});
    if(route==='/admin/model-config') {
      const card=page.locator('.service-panel');
      await card.waitFor();
      const geometry=await card.evaluate(el=>({width:el.clientWidth,parent:el.closest('.model-page').clientWidth,radius:getComputedStyle(el).borderRadius,token:getComputedStyle(el).getPropertyValue('--console-card-radius')}));
      assert(Math.abs(geometry.width+2-geometry.parent)<2,'Model cards must fill the shared workspace');
      assert.equal(geometry.radius,geometry.token.trim(),'Model cards must use the shared radius');
    }
    if(reading.scrollWidth>width+1) findings.push({id,type:'viewport overflow',width:reading.scrollWidth});
    if(reading.small.length) findings.push({id,type:'small text',items:reading.small});
    if(reading.clipping.length) findings.push({id,type:'clipped labels',items:reading.clipping});
    if(route==='/dialogue' && !reading.body.every(item=>parseFloat(item.size)===16*scale)) findings.push({id,type:'chat body scale',items:reading.body});
  }
  for(const width of [1680,390]) {
    await page.setViewportSize({width,height:width===390?844:1050});
    for(const route of routes) await inspect(route,width);
  }
  await page.setViewportSize({width:1280,height:1000});
  for(const route of ['/dialogue','/admin/traces','/admin/users']) await inspect(route,1280,2);
  writeFileSync(path.join(output,'observations.json'),JSON.stringify({observations,errors,writes,findings,evidence:'Real Vue and synthetic API; text scaling emulates 200% preferred font size.'},null,2));
  assert.equal(errors.length,0,JSON.stringify(errors));
  assert.equal(writes.length,0,'No business writes are allowed');
  console.log(JSON.stringify({screens:observations.length,errors,writes,findings,output}));
  assert.equal(findings.length,0,'Resolve the findings saved in observations.json');
} finally { if(browser) await browser.close(); await server.close(); }
`);
try { await import(temporary.href); } finally { unlinkSync(temporary); }
