// Real AppShell/ChatContainer/MessageBubble, synthetic messages only; no business or model requests.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync, unlinkSync } from "node:fs";

const harness = readFileSync(new URL("./verify_theme_suite.mjs", import.meta.url), "utf8");
const boundary = harness.indexOf("const checks = [];");
assert(boundary > 0);
const temporary = new URL("./.chat-math-ui-check.mjs", import.meta.url);
const formula = String.raw`$$ \iiint_{\Omega} (\nabla \cdot \mathbf{F})\,dV = \require{enclose}\mathop{\vcenter{\hbox{$\oiint_{\Sigma}$}}} \mathbf{F}\cdot\mathbf{n}\,dS $$`;
const fixture = `
const mathMessages = ref([]), mathRunning = ref(false);
window.mathFixture = { messages: mathMessages, running: mathRunning, opened: 0 };
router.addRoute({path:'/math-check', component:{setup(){return () => h(ChatContainer, {
  messages:mathMessages.value, submitting:mathRunning.value,
  onOpenProcessing:()=>window.mathFixture.opened++,
});}}});
`;
writeFileSync(temporary, harness.slice(0, boundary)
  .replace("logs/theme-suite-ui-20260911", process.env.UI_READING_OUTPUT || "logs/chat-reading-width-20261016")
  .replace("import { createApp } from 'vue';", "import { createApp, h, ref } from 'vue';\nimport ChatContainer from '/src/components/ChatContainer.vue';")
  .replace("await router.push(", fixture + "\nawait router.push(") + "\nconst formula = " + JSON.stringify(formula) + ";\n" + String.raw`
const checks = [], errors = [], unexpected = [];
try {
  await server.listen();
  const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
  browser = await chromium.launch({headless:true, executablePath:process.env.UI_BROWSER_PATH || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
  const page = await browser.newPage({viewport:{width:1440,height:1000},reducedMotion:'reduce'});
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if(url.origin !== origin) {
      unexpected.push(route.request().method()+' '+url.href); return route.abort();
    }
    if(url.pathname.startsWith('/api/')) {
      const method=route.request().method();
      if(!['GET','HEAD'].includes(method))unexpected.push(method+' '+url.pathname);
      const data=fixtureFor(url.pathname+url.search,method);
      return route.fulfill({status:data===undefined?503:200,json:data??{detail:'Synthetic UI fixture: unavailable'}});
    }
    return route.continue();
  });
  mkdirSync(output,{recursive:true});
  await page.goto(origin+'/__theme-suite?route=/math-check');
  await page.locator('.app-shell').waitFor();
  await page.evaluate(formula => {
    const f=window.mathFixture;
    f.messages.value=[
      {id:'question',role:'user',status:'complete',content:'介绍一下高斯公式',citations:[]},
      {id:'answer',role:'assistant',status:'complete',content:'## 高斯公式：散度定理\n\n高斯公式，在数学中通常被称为散度定理（Divergence Theorem），是向量微积分中的一个核心定理。它建立了空间区域上的三重积分与其边界曲面上的曲面积分之间的联系，是微积分基本定理在三维空间中的推广。\n\n区域 $\\Omega$ 的边界为 $\\Sigma$，$\\mathbf{n}$ 是单位外法向量。\n\n'+formula+'\n\n### 如何理解\n\n区域内部的净流出量，等于穿过整个边界的净通量。\n\n行内示例：$F=ma$；散度的一项：$\\frac{\\partial P}{\\partial x}$；普通金额：$100 到 $200。\n\n\\[\\begin{aligned}F &= ma \\\\ E &= mc^2\\end{aligned}\\]\n\n### 主要应用\n\n- **简化曲面积分计算**：当直接计算曲面积分比较困难时，可以将其转化为该曲面所包围区域的三重积分；也可以反过来使用，从不同的积分形式理解同一个物理量。\n- **推导物理方程**：在电磁学和流体力学中，它是推导许多守恒定律的基础，把区域内部的分布与整个边界上的通量联系起来。',citations:[]},
      {id:'question-next',role:'user',status:'complete',content:'再举一个例子',citations:[]},
      {id:'pending',role:'assistant',status:'streaming',content:'',citations:[]},
    ];
    const binding={claim_ids:[],data_view_ids:[],comparison_matrix_ids:[],calculation_ids:[],limitation_ids:[],evidence_ids:[]};
    const copy='这是一段用于阅读列验收的合成介绍，不代表企业事实。正文、规则列表和公式应由同一消息容器决定宽度，不能在各自内部再单独限制行长。'.repeat(3);
    for(const documentMode of [false,true])f.messages.value.splice(2,0,{
      id:'governed-'+documentMode,role:'assistant',status:'complete',content:copy,citations:[],
      answerView:{schema_version:'answer-view-model.v1',view_model_id:'width-'+documentMode,
        delivery_plan_ref:{artifact_id:'fixture-plan',revision:1,artifact_hash:'sha256:fixture'},
        request_id:'fixture-request',trace_id:'fixture-trace',status:'ready',locale:'zh-CN',timezone:'Asia/Shanghai',
        data_as_of:null,created_at:'2026-10-16T00:00:00Z',content_hash:'sha256:fixture',artifacts:[],capabilities:[],reason_codes:[],
        citations:documentMode?[{schema_version:'citation-item.v2',citation_id:'fixture-citation',evidence_id:'fixture-evidence',source_type:'temporary_attachment',file_name:'合成验收资料.txt'}]:[],
        blocks:[
          {block_id:'summary',kind:'summary',order:1,binding,citation_ids:[],visibility:'primary',headline:'介绍示例（合成数据）',body:copy},
          {block_id:'findings',kind:'key_findings',order:2,binding,citation_ids:[],visibility:'primary',items:[
            {finding_id:'finding',claim_id:'fixture-claim',text:'阅读规则：'+copy,statement_kind:'fact',evidence_ids:[],citation_ids:[]}]},
          {block_id:'limits',kind:'limitations',order:3,binding,citation_ids:[],visibility:'secondary',items:[
            {limitation_id:'limit',code:'SYNTHETIC_ONLY',message:copy,severity:'warning'}]},
        ]},
    });
    f.running.value=true;
  },formula);
  await page.locator('.assistant-thinking').waitFor();
  await page.waitForFunction(()=>document.querySelectorAll('.katex').length===7);
  await page.evaluate(()=>document.fonts.ready);
  // This product is desktop-only; include the owner's 4K viewport.
  for(const theme of ['original','slate','apricot','violet']) for(const width of [1440,1680,1920,2560,3840]) {
    await page.evaluate(theme=>{document.documentElement.dataset.colorTheme=theme;},theme);
    await page.setViewportSize({width,height:1100});
    for(const activity of [undefined,'retrieving']) {
      await page.evaluate(activity=>{window.mathFixture.messages.value.at(-1).activity=activity;},activity);
      await page.waitForTimeout(60);
      const centers=await page.locator('.message-row--thinking').evaluate(row=>{
        const selectors=['.assistant-avatar','.assistant-thinking [role="status"]','.thinking-orb'];
        return selectors.map(selector=>{const r=row.querySelector(selector).getBoundingClientRect();return r.top+r.height/2;});
      });
      assert(Math.max(...centers)-Math.min(...centers)<1,JSON.stringify({width,activity,centers}));
    }
    const bounds=await page.evaluate(()=>({page:document.documentElement.scrollWidth,width:innerWidth,
      chat:document.querySelector('.chat-scroll').clientWidth,total:document.querySelector('.chat-scroll').scrollWidth}));
    assert(bounds.page<=width+1 && bounds.total<=bounds.chat+1,JSON.stringify(bounds));
    const reading=await page.locator('.message--assistant .safe-markdown').first().evaluate(root=>{
      const right=root.getBoundingClientRect().right;
      return {
        blocks:[...root.querySelectorAll(':scope > p,:scope > ul,:scope > .math-expression--display')]
          .map(el=>({tag:el.tagName,rightDelta:Math.abs(right-el.getBoundingClientRect().right)})),
        inline:[...root.querySelectorAll('p .math-expression:not(.math-expression--display)')].map(el=>{
          const box=el.getBoundingClientRect(),style=getComputedStyle(el);
          const bases=[...el.querySelectorAll('.katex-html .base')].map(base=>base.getBoundingClientRect());
          return {overflowY:style.overflowY,clipped:bases.some(base=>base.top<box.top-1||base.bottom>box.bottom+1)};
        }),
      };
    });
    await page.locator('.message--assistant').first().scrollIntoViewIfNeeded();
    if([1440,1920,3840].includes(width))await page.screenshot({path:path.join(output,'math-and-thinking-'+theme+'-'+width+'.png')});
    writeFileSync(path.join(output,'latest-reading.json'),JSON.stringify({theme,width,reading},null,2));
    assert(reading.blocks.length>=6&&reading.inline.length>=4,'The long prose/list/math fixture must render');
    for(const block of reading.blocks)assert(block.rightDelta<1,JSON.stringify({width,block}));
    for(const math of reading.inline){assert.equal(math.overflowY,'hidden');assert.equal(math.clipped,false,'Inline formula must remain fully visible');}
    await page.locator('.limitation-details').evaluateAll(elements=>elements.forEach(el=>{el.open=true;}));
    const narratives=await page.locator('.narrative-block').evaluateAll(sections=>sections.flatMap(section=>{
      const selectors='.summary-copy,.finding-copy,.limitation-list p';
      return [...section.querySelectorAll(selectors)].map(el=>{
        const parent=el.parentElement,box=parent.getBoundingClientRect(),style=getComputedStyle(parent);
        return {kind:el.className||'limitation',rightDelta:Math.abs(box.right-parseFloat(style.paddingRight)-parseFloat(style.borderRightWidth)-el.getBoundingClientRect().right)};
      });
    }));
    assert.equal(narratives.length,6,'Both governed and attachment summaries/findings/limits must render');
    for(const block of narratives)assert(block.rightDelta<1,JSON.stringify({width,block}));
    checks.push({theme,width,alignment:'avatar/text/orb centers within 1px',bounds,reading,narratives});
  }
  await page.locator('.assistant-thinking').click();
  assert.equal(await page.evaluate(()=>window.mathFixture.opened),1);
  await page.evaluate(()=>{
    const m=window.mathFixture.messages.value.at(-1);
    m.content='正在输出公式：\n\n$$\n\\frac{x}{';
  });
  await page.locator('.message--assistant').last().locator('pre').waitFor();
  assert.equal(await page.locator('.message--assistant').last().locator('.katex').count(),0);
  await page.evaluate(()=>{window.mathFixture.messages.value.at(-1).content+='y}\n$$';});
  await page.locator('.message--assistant').last().locator('.katex').waitFor();
  await page.evaluate(()=>{window.mathFixture.messages.value.at(-1).content='$$ '+Array.from({length:160},(_,i)=>'x_'+i).join('+')+' $$';});
  const long=page.locator('.message--assistant').last().locator('.math-expression--display');
  await page.waitForFunction(()=>{const el=[...document.querySelectorAll('.math-expression--display')].at(-1);return el && el.scrollWidth>el.clientWidth;});
  await long.focus(); await page.keyboard.press('ArrowRight');
  await page.waitForFunction(()=>[...document.querySelectorAll('.math-expression--display')].at(-1).scrollLeft>0);
  const finalBounds=await page.evaluate(()=>({width:innerWidth,total:document.documentElement.scrollWidth}));
  assert(finalBounds.total<=finalBounds.width+1);
  checks.push('Processing click works; incomplete stream stays literal, completed delimiter renders; long formula scrolls with keyboard');
  assert.deepEqual(errors,[]);assert.deepEqual(unexpected,[]);
  writeFileSync(path.join(output,'checks.json'),JSON.stringify({checks,errors,unexpected,scope:'synthetic UI, no model/business calls'},null,2));
  console.log(JSON.stringify({checks,errors,unexpected,output},null,2));
} finally {if(browser)await browser.close();await server.close();}
`);
try { await import(temporary.href); } finally { unlinkSync(temporary); }
