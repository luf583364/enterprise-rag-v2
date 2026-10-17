// Real AppShell/DialogueView/components; synthetic fixtures, no model or business calls.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync, unlinkSync } from 'node:fs';

const harness = readFileSync(new URL('./verify_theme_suite.mjs', import.meta.url), 'utf8');
const boundary = harness.indexOf('const checks = [];');
assert(boundary > 0, 'The shared isolated UI harness must exist');
const temporary = new URL('./.chat-reading-ui-check.mjs', import.meta.url);
writeFileSync(temporary, harness.slice(0, boundary)
  .replace('logs/theme-suite-ui-20260911', 'artifacts/chat-reading-ui-20261015') + String.raw`
const errors = [], writes = [], checks = [];
try {
  await server.listen();
  const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
  const executablePath = process.env.UI_BROWSER_PATH || (process.platform === 'darwin'
    ? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' : chromium.executablePath());
  browser = await chromium.launch({headless:true, executablePath});
  const context = await browser.newContext({viewport:{width:1680,height:1050},reducedMotion:'reduce'});
  const page = await context.newPage();
  page.on('pageerror', error => errors.push(error.message));
  await page.addInitScript(() => {
    window.copiedTable = '';
    Object.defineProperty(navigator, 'clipboard', {configurable:true, value:{
      writeText: async text => { window.copiedTable = text; },
    }});
  });
  await page.route('**/*', async route => {
    const url = new URL(route.request().url()), method = route.request().method();
    if(url.origin !== origin) return route.abort();
    if(!url.pathname.startsWith('/api/')) return route.continue();
    if(!['GET','HEAD'].includes(method)) writes.push(method+' '+url.pathname);
    const fixture = fixtureFor(url.pathname+url.search, method);
    return route.fulfill({status:fixture===undefined?503:200,json:fixture??{detail:'UI fixture: service unavailable'}});
  });
  mkdirSync(output,{recursive:true});
  await page.goto(origin+'/__theme-suite?route=/dialogue');
  await page.locator('.message--assistant').first().waitFor();
  await page.evaluate(() => {
    const dialogue = window.themeTest.dialogue;
    const trace = {requestId:'preview',workspaceTraceId:'',sessionId:dialogue.sessionId,startedAt:null,
      context:null,route:{type:'route',route:'clarify',reason:'',flags:{}},retrieval:null,warnings:[],error:'',latencyMs:null};
    const message = (id,role,content,extra={}) => ({id,role,content,citations:[],status:'complete',createdAt:'2026-10-15T06:33:00Z',...extra});
    dialogue.messagesBySession[dialogue.sessionId] = [
      message('request','user','查询牌号 T03 的订单/销售记录，输出成交方式、数量、销售单价、销售总额、采购单价、采购总额、交期。'),
      message('clarify','assistant','你想查询哪个时间范围的数据？\n\n已保留 T03 订单/销售记录及你要求的字段。',{traceSnapshot:trace}),
      message('period','user','2026年9月1日至9月30日。'),
      message('result','assistant','## T03 订单 / 销售记录\n\n2026.09.01 — 2026.09.30 · 以下仅为演示数据。\n\n已按要求整理字段；未提供的采购字段保留为空。',{
        traceSnapshot:{...trace,route:null,context:{type:'context',dialogue_act:'clarify',standalone_query:'查询2026年9月 T03 订单',inherits_previous_turn:true}},
        table:{type:'table',table_name:'订单明细 · 演示数据',columns:['成交方式','数量','销售单价','销售总额','采购单价','采购总额','交期'],rows:[
          ['现款','30.00','7,200.00','216,000.00','6,950.00','208,500.00','2026.09.08'],
          ['现款','20.00','7,250.00','145,000.00','6,980.00','139,600.00','2026.09.16'],
          ['承兑','50.00','7,180.00','359,000.00',null,null,'2026.09.25'],
        ]},
        citations:[{citation_id:'preview-only',source_type:'chunk',file_name:'演示记录.pdf',page:1}],
        executionProgress:{schema_version:'execution-task-progress.v2',request_id:'preview',agent_run_id:null,sequence:3,plan_revision:1,phase:'delivery',status:'completed',nodes:[{node_id:'preview-node',ordinal:1,status:'completed'}]},
      }),
    ];
  });
  await page.locator('.message--assistant h2').getByText('T03 订单 / 销售记录',{exact:true}).waitFor();
  for(const theme of ['original','slate','apricot','violet']) {
    await page.evaluate(async theme => {
      const {useColorTheme}=await import('/src/composables/useColorTheme.ts');
      useColorTheme().setColorTheme(theme);
    },theme);
    const surfaces=await page.evaluate(() => ({
      canvas:getComputedStyle(document.querySelector('.main-panel')).backgroundImage,
      layers:['.route-stage','.dialogue-page','.dialogue-main','.chat-scroll'].map(selector=>{
        const style=getComputedStyle(document.querySelector(selector));
        return {selector,color:style.backgroundColor,image:style.backgroundImage};
      }),
    }));
    await page.screenshot({path:path.join(output,'background-'+theme+'.png')});
    assert(surfaces.canvas.includes('radial-gradient')&&surfaces.canvas.includes('linear-gradient'),'Shared theme gradient must remain present');
    for(const layer of surfaces.layers) {
      assert.equal(layer.color,'rgba(0, 0, 0, 0)',theme+': '+layer.selector+' must reveal the shared canvas');
      assert.equal(layer.image,'none',theme+': '+layer.selector+' must not repaint the shared canvas');
    }
  }
  await page.evaluate(async()=>{const {useColorTheme}=await import('/src/composables/useColorTheme.ts');useColorTheme().setColorTheme('original');});
  checks.push('All four themes reveal the shared workspace gradient through the dialogue layers');
  const table = page.locator('.chat-scroll .result-table').first();
  for(const width of [1440,1680,1920,390,320]) {
    await page.setViewportSize({width,height:width<600?960:1050});
    const toggle=page.locator('.directory-toggle');
    if(width<1100 && await toggle.getAttribute('aria-expanded')==='true')await toggle.click();
    await page.waitForTimeout(160);
    const geometry = await page.evaluate(() => ({width:innerWidth,scroll:document.documentElement.scrollWidth,
      chat:document.querySelector('.chat-scroll').clientWidth,chatScroll:document.querySelector('.chat-scroll').scrollWidth}));
    assert(geometry.scroll<=width+1,JSON.stringify(geometry));
    assert(geometry.chatScroll<=geometry.chat+1,JSON.stringify(geometry));
    const composer = page.locator('.composer-bottom');
    const controls = await composer.evaluate(el => {
      const box=el.getBoundingClientRect();
      return [...el.querySelectorAll('button, summary')].filter(item=>item.getClientRects().length).every(item=>{
        const r=item.getBoundingClientRect();return r.left>=box.left-1 && r.right<=box.right+1;
      });
    });
    assert(controls,'Composer controls must fit without covering each other');
    const style = await page.locator('.message--assistant').last().evaluate(el => ({
      border:getComputedStyle(el).borderWidth,shadow:getComputedStyle(el).boxShadow,minWidth:getComputedStyle(el).minWidth,
    }));
    assert.equal(style.border,'0px');assert.equal(style.shadow,'none');assert.equal(style.minWidth,'0px');
    const scroll = table.locator('.result-table__scroll');
    const sizes = await scroll.evaluate(el => ({width:el.clientWidth,total:el.scrollWidth}));
    if(sizes.total>sizes.width+1) {
      let previous=0;await scroll.evaluate(el=>{el.scrollLeft=0;});
      for(let n=0;n<20;n++) {
        await table.getByRole('button',{name:'查看后续列',exact:true}).click();
        const position = await scroll.evaluate(el=>el.scrollLeft);
        assert(position<=previous+sizes.width,'No middle column may be skipped');previous=position;
        if(position+sizes.width>=sizes.total-1)break;
      }
      assert(previous+sizes.width>=sizes.total-1,'Reached the final column');
      await table.getByRole('button',{name:'返回首列',exact:true}).click();
    }
    if([1680,390].includes(width))await page.screenshot({path:path.join(output,'reading-'+width+'.png')});
    checks.push(width+'px: bounded layout and continuous table access');
  }
  await page.setViewportSize({width:1680,height:1050});
  const directoryToggle=page.locator('.directory-toggle');
  if(await directoryToggle.getAttribute('aria-expanded')!=='true')await directoryToggle.click();
  assert.equal(await page.locator('.conversation-navigator__entry').count(),1);
  assert.equal(await page.locator('.conversation-navigator__children button').count(),1);
  await table.getByRole('button',{name:'复制表格',exact:true}).click();
  assert((await page.evaluate(()=>window.copiedTable)).includes('2026.09.25'));
  assert((await page.evaluate(()=>window.copiedTable)).includes('采购单价'));
  await table.getByRole('button',{name:'展开表格',exact:true}).click();
  await page.getByRole('dialog',{name:'订单明细 · 演示数据',exact:true}).waitFor();
  assert.equal(await page.getByRole('dialog').locator('tbody tr').count(),3);
  await page.keyboard.press('Escape');
  await page.getByRole('dialog').waitFor({state:'detached'});
  assert(await table.getByRole('button',{name:'展开表格',exact:true}).evaluate(el=>el===document.activeElement));
  await page.locator('.execution-progress summary').click();
  assert(await page.getByText('步骤 1',{exact:true}).isVisible());
  checks.push('Server-confirmed directory group, copy, native dialog/Escape/focus, process disclosure');
  await page.evaluate(() => {const d=window.themeTest.dialogue;d.messagesBySession[d.sessionId].at(-1).status='streaming';});
  assert.equal(await page.locator('.message--assistant').last().locator('.answer-footer').count(),0);
  await page.evaluate(() => {const d=window.themeTest.dialogue;d.messagesBySession[d.sessionId].at(-1).status='error';});
  await page.getByText('处理失败',{exact:true}).waitFor();
  assert(await page.getByText('查看处理详情',{exact:true}).first().isVisible());
  checks.push('Streaming hides final actions; errors retain recovery information');
  assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
  writeFileSync(path.join(output,'checks.json'),JSON.stringify({checks,errors,writes,scope:'synthetic UI only'},null,2));
  console.log(JSON.stringify({checks,errors,writes,output},null,2));
} finally {if(browser)await browser.close();await server.close();}
`);
try { await import(temporary.href); } finally { unlinkSync(temporary); }
