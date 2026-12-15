// Real chat components with synthetic local fixtures; no model or business data calls.
import assert from 'node:assert/strict';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const root = fileURLToPath(new URL('../../', import.meta.url));
const output = path.join(root, '.tmp/verification/answer-presentation/20261111/ui');
mkdirSync(output, { recursive: true });
const harness = readFileSync(path.join(root, 'scripts/verify_theme_suite.mjs'), 'utf8');
const boundary = harness.indexOf('const checks = [];');
assert(boundary > 0, 'Existing isolated AppShell harness must be available');
const base = harness.slice(0, boundary)
  .replaceAll("'../apps/web/node_modules/", "'" + pathToFileURL(path.join(root, 'apps/web/node_modules/')).href)
  .replace("'./fixtures/theme-suite-api.mjs'", JSON.stringify(pathToFileURL(path.join(root, 'scripts/fixtures/theme-suite-api.mjs')).href))
  .replace("fileURLToPath(new URL('../', import.meta.url))", JSON.stringify(root))
  .replace("path.join(root, 'logs/theme-suite-ui-20260911')", JSON.stringify(output));
const body = String.raw`
const checks = [], errors = [], external = [];
let history = null, nextReply = null;
const submitted = [];
try {
  await server.listen();
  const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
  browser = await chromium.launch({headless:true, ...(existsSync('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')
    ? {executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'} : {})});
  const page = await browser.newPage({viewport:{width:1440,height:1100},reducedMotion:'reduce'});
  page.on('pageerror', error => errors.push(error.message));
  await page.addInitScript(() => {
    Object.defineProperty(navigator, 'clipboard', {configurable:true,value:{writeText:async text=>{window.copiedAnswer=text;}}});
  });
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.protocol === 'data:') return route.continue();
    if (url.origin !== origin) {external.push(url.href); return route.abort();}
    if (!url.pathname.startsWith('/api/')) return route.continue();
    if (url.pathname==='/api/chat' && route.request().method()==='POST' && nextReply) {
      const request=route.request().postDataJSON();
      submitted.push(request);
      const events=[{type:'start',request_id:'presentation-request',session_id:request.session_id,timestamp:'2026-11-11T01:00:00Z'},
        {type:'route',route:'doc',reason:'presentation_fixture',flags:{}},
        {type:'answer_delta',content:nextReply.text}];
      if(nextReply.complete) events.push({type:'done',request_id:'presentation-request',latency_ms:1200});
      return route.fulfill({contentType:'text/event-stream',body:events.map(event=>'event: '+event.type+'\ndata: '+JSON.stringify(event)+'\n\n').join('')});
    }
    if (/\/api\/sessions\/[^/]+\/messages$/.test(url.pathname) && route.request().method()==='POST') {
      const request=route.request().postDataJSON();
      return route.fulfill({json:{...request,message_id:'synthetic-'+request.role,delivery_status:'complete',created_at:'2026-11-11T01:00:00Z'}});
    }
    if (history && /\/api\/sessions\/[^/]+\/messages$/.test(url.pathname)) return route.fulfill({json:history});
    if (url.pathname.endsWith('/pending-task')) return route.fulfill({json:{schema_version:'pending-task-view.v1',enabled:false,status:'none',task:null}});
    if (url.pathname==='/api/chat/agent-runs' || url.pathname.endsWith('/report-tasks')) return route.fulfill({json:[]});
    if (url.pathname==='/api/model-access/v1/availability') return route.fulfill({status:503,json:{detail:'feature disabled: FF_V2_MODEL_ACCESS_V1'}});
    const fixture = fixtureFor(url.pathname + url.search, route.request().method());
    await route.fulfill({status:fixture === undefined ? 503 : 200,json:fixture ?? {detail:'Synthetic UI fixture'}});
  });
  await page.goto(origin + '/__theme-suite?route=/dialogue');
  await page.locator('.message--assistant').first().waitFor();
  const fence=String.fromCharCode(96).repeat(3);
  const content = ['**先看结论：**按问题选择表达方式，文字、表格和流程图可以在同一条回答中自然组合。',
    '', '## 三种内容怎样呈现', '', '| 用户需要 | 正文形式 | 保留什么 |', '| --- | --- | --- |',
    '| 快速了解 | 一段直接回答 | 关键条件 |', '| 对比方案 | 按同一维度列成表格 | 差异与适用范围 |',
    '| 理解流程 | 步骤说明与流程图 | 顺序与判断分支 |', '', '## 处理流程', '',
    fence+'mermaid', 'flowchart LR', 'A[明确问题] --> B[核对依据]', 'B --> C[组织回答]', 'C --> D[正文呈现]', fence,
    '', '> 这是界面验收的合成示例，展示表达方式，不代表真实业务执行结果。'].join('\n');
  async function setMessage(text, status='complete', extra={}) {
    await page.evaluate(({text,status,extra}) => {
      const d=window.themeTest.dialogue;
      d.messagesBySession[d.sessionId]=[
        {id:'question',role:'user',status:'complete',content:'怎样让企业助手的回答更容易理解？',citations:[]},
        {id:'answer',role:'assistant',status,content:text,citations:[],...extra}];
    },{text,status,extra});
  }
  await setMessage(content);
  await page.locator('.safe-diagram img').waitFor();
  await page.waitForFunction(() => [...document.querySelectorAll('.safe-diagram img')].every(img=>img.complete && img.naturalWidth>0));
  const diagram=await page.locator('.safe-diagram img').evaluate(img=>({
    svg:decodeURIComponent(img.src.split(',').slice(1).join(',')),width:img.width,height:img.height,
    naturalWidth:img.naturalWidth,naturalHeight:img.naturalHeight}));
  writeFileSync(path.join(output,'diagram.svg'),diagram.svg);
  writeFileSync(path.join(output,'diagram-geometry.json'),JSON.stringify(diagram,null,2));
  assert.equal(await page.locator('.safe-markdown table').count(),1);
  const bold=await page.locator('.safe-markdown strong').first().evaluate(el=>getComputedStyle(el).fontWeight);
  assert(Number(bold)>=600,'Emphasis must remain visible');
  checks.push('One reply combines paragraphs, emphasis, a table and a rendered flowchart');
  for (const width of [1440]) {
    await page.setViewportSize({width,height:1100});
    const toggle=page.locator('.directory-toggle');
    if(width<1100 && await toggle.count() && await toggle.getAttribute('aria-expanded')==='true') await toggle.click();
    await page.evaluate(()=>{document.querySelector('.chat-scroll').scrollTop=0;});
    await page.waitForTimeout(180);
    const geometry=await page.evaluate(()=>{
      const chat=document.querySelector('.chat-scroll');
      return {width:innerWidth,document:document.documentElement.scrollWidth,chat:chat.clientWidth,content:chat.scrollWidth};
    });
    assert(geometry.document<=width+1 && geometry.content<=geometry.chat+1,JSON.stringify(geometry));
    await page.screenshot({path:path.join(output,'rich-answer-'+width+'.png')});
    await page.locator('.safe-diagram').scrollIntoViewIfNeeded();
    await page.locator('.safe-diagram').screenshot({path:path.join(output,'diagram-'+width+'.png')});
    await page.locator('.message--assistant .safe-markdown').screenshot({path:path.join(output,'answer-body-desktop.png')});
  }
  await page.locator('.answer-footer').hover();
  await page.getByRole('button',{name:'复制助手回答',exact:true}).click();
  assert.equal(await page.evaluate(()=>window.copiedAnswer),content);
  checks.push('Desktop reading width and local overflow are correct; copy retains the complete Markdown');
  await setMessage(content.replace('\n'+fence+'\n','\n'),'streaming');
  assert.equal(await page.locator('.safe-diagram').count(),0);
  checks.push('An unfinished diagram stays inert until the closing fence arrives');
  await setMessage(content+'\n','streaming');
  await page.locator('.safe-diagram img').waitFor();
  const streaming=await page.locator('.safe-markdown').first().innerText();
  await setMessage(content+'\n','complete');
  await page.locator('.safe-diagram img').waitFor();
  assert.equal(await page.locator('.safe-markdown').first().innerText(),streaming);
  const sessionId=await page.evaluate(()=>window.themeTest.dialogue.sessionId);
  history=[{message_id:'saved-answer',session_id:sessionId,role:'assistant',content:content+'\n',citations:[],
    request_id:null,structured_result:null,delivery_status:'complete',created_at:'2026-11-11T01:00:00Z'}];
  await page.reload();
  await page.locator('.safe-diagram img').waitFor();
  assert.equal(await page.locator('.safe-markdown table tbody tr').count(),3);
  checks.push('Streaming, completion and historical hydration share table and diagram semantics');
  nextReply={text:content,complete:true};
  await page.evaluate(async()=>{await window.themeTest.dialogue.sendMessage('说明表格和流程图的用法');});
  await page.locator('.message--assistant').last().locator('.safe-diagram img').waitFor();
  assert.equal(submitted.length,1);
  assert.equal(await page.evaluate(()=>window.themeTest.dialogue.messages.at(-1).content),content);
  assert.equal(submitted[0].delivery_stream_version,'delivery-stream.v2');
  nextReply={text:'来自真实前端传输入口的部分正文。',complete:false};
  await page.evaluate(async()=>{await window.themeTest.dialogue.sendMessage('继续说明');});
  const partial=await page.evaluate(()=>{
    const message=window.themeTest.dialogue.messages.at(-1);
    return {content:message.content,status:message.status,code:message.business?.diagnostics.error_code};
  });
  assert.deepEqual(partial,{content:nextReply.text,status:'error',code:'stream_incomplete'});
  assert.equal(submitted.length,2,'An interrupted task must not be resubmitted');
  assert.equal(await page.locator('.message--assistant').last().locator('.message__failure-help').count(),1);
  checks.push('Real frontend POST → SSE parser → dialogue store → Bubble preserves rich content and handles EOF without resubmission');
  for (const source of ['flowchart LR\nA -->', 'flowchart LR\n%%{init: {"securityLevel":"loose"}}%%\nA-->B',
    'flowchart LR\nA[<img src="https://invalid.example/probe">] --> B', 'flowchart LR\nA --> B\nclick A "https://invalid.example/probe"']) {
    await setMessage(fence+'mermaid\n'+source+'\n'+fence);
    await page.getByText('图示暂无法排版，已保留原文。',{exact:true}).waitFor();
    assert.equal(await page.locator('.safe-diagram img').count(),0);
    assert.equal(await page.locator('.safe-diagram code').textContent(),source);
  }
  checks.push('Invalid syntax and model configuration, HTML and link instructions fall back to escaped text');
  await setMessage(fence+'mermaid\nsequenceDiagram\nparticipant U as 用户\nparticipant S as 系统\nU->>S: 提出问题\nS-->>U: 展示结果\n'+fence);
  await page.locator('.safe-diagram img').waitFor();
  await page.waitForFunction(()=>document.querySelector('.safe-diagram img')?.naturalWidth>0);
  checks.push('A basic sequence diagram is also rendered through the same safe boundary');
  await setMessage('已经收到的正文保留。','error',{transportError:'stream_timeout'});
  assert.equal(await page.locator('.message__failure-help').count(),1);
  assert.equal(await page.locator('.message--assistant').getByText('已经收到的正文保留。',{exact:true}).count(),1);
  assert.equal(await page.getByText('处理失败',{exact:true}).count(),0);
  assert.equal(await page.getByText('暂无可展示文本。',{exact:true}).count(),0);
  await page.locator('.answer-footer').hover();
  await page.getByRole('button',{name:'复制助手回答',exact:true}).click();
  const copied=await page.evaluate(()=>window.copiedAnswer);
  assert(copied.includes('结果待确认') && !copied.includes('查看处理详情'));
  await page.screenshot({path:path.join(output,'interrupted-desktop.png')});
  checks.push('Interruption is shown once and partial-answer copy accurately marks the unknown result');
  assert.deepEqual(external,[],'Rendering must make no external requests');
  assert.deepEqual(errors,[],'No uncaught page errors');
  writeFileSync(path.join(output,'checks.json'),JSON.stringify({checks,errors,external},null,2));
  console.log(JSON.stringify({checks,output},null,2));
} finally {await browser?.close(); await server.close();}
`;
const script=path.join(output,'run.mjs');
writeFileSync(script,base+body);
await import(pathToFileURL(script).href);

