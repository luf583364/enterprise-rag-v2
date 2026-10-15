/** Real components/parser/history adapter; synthetic records and intercepted APIs only. */
import assert from "node:assert/strict";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "../apps/web/node_modules/@playwright/test/index.mjs";
import { createServer } from "../apps/web/node_modules/vite/dist/node/index.js";

const root = fileURLToPath(new URL("../", import.meta.url));
const output = path.join(root, "logs/footer-20261015");
mkdirSync(output, { recursive: true });
const entryId = "\0source-capsule-fixture";
const entry = `
import { createApp, h, ref } from 'vue';
import { createPinia } from 'pinia';
import ChatContainer from '/src/components/ChatContainer.vue';
import SourceCapsule from '/src/components/SourceCapsule.vue';
import { useAuthStore } from '/src/stores/auth';
import { useChatStore } from '/src/stores/chat';
import { SseParser } from '/src/utils/sseParser';
import { structuredResultFromMessage } from '/src/utils/messageStructuredResult';
import '/src/styles/tokens.css';
import '/src/styles/themes.css';
const app = createApp({ setup() {
  const auth = useAuthStore();
  auth.user = {user_id:'fixture', display_name:'张三', username:'fixture', status:'ACTIVE'};
  const store = useChatStore();
  const concepts = ref({});
  const edge = ref(false);
  const date = '2026-10-15T04:00:00Z';
  const binding = {claim_ids:[],data_view_ids:[],comparison_matrix_ids:[],calculation_ids:[],limitation_ids:[],evidence_ids:[]};
  const docs = ['员工考勤管理办法（2025年修订正式版）.pdf', '考勤6.png', 'Employee Attendance Policy Revision 2025 Final Approved Document.docx', '销售数据汇总.xlsx']
    .map((name, i) => ({citation_id:'citation-'+i, source_type:'chunk', file_id:'file-'+i, file_name:name, page:i+1, preview_text:'合成引用原文，仅用于引用详情。'}));
  let serial=0, parser;
  const wire = event => {
    const raw = ['event: '+event.type, 'data: '+JSON.stringify(event), '', ''].join('\\n');
    const middle = Math.floor(raw.length/2);
    for (const part of [raw.slice(0,middle), raw.slice(middle)]) parser.feed(part).forEach(e => store.applyEvent(e));
  };
  const start = () => {
    store.beginTurn('fixture-'+(++serial), '请核对合成资料中的考勤统计周期。', {persist:false});
    concepts.value={}; parser=new SseParser();
    wire({type:'start',session_id:store.sessionId,request_id:'request-'+serial,timestamp:date});
    wire({type:'answer_delta',content:'根据合成资料，考勤统计周期为每月第一日至最后一日。[1] [2]'});
  };
  const done = () => {wire({type:'done',request_id:'request-'+serial,latency_ms:10}); parser.finish();};
  const view = (citations, business=false) => {
    const model = {schema_version:business?'answer-view-model.v2':'answer-view-model.v1', view_model_id:'view-'+serial,
      revision:1, request_id:'request-'+serial, trace_id:'trace-fixture', status:'ready', locale:'zh-CN', timezone:'Asia/Shanghai',
      delivery_plan_ref:{artifact_id:'plan',revision:1,artifact_hash:'a'.repeat(64)}, data_as_of:'2026-10-14',
      blocks:[{block_id:'sources',kind:'citations',order:2,binding,citation_ids:citations.map(c=>c.citation_id),visibility:'secondary',display:'numbered_list'}],
      citations,artifacts:[],capabilities:[],reason_codes:[],created_at:date,content_hash:'a'.repeat(64)};
    if (business) {
      model.delivery_plan_ref={...model.delivery_plan_ref,schema_version:'versioned-artifact-ref.v1',artifact_schema_version:'delivery-plan.v2'};
      model.blocks.unshift({block_id:'metrics',kind:'metric_grid',order:1,binding,citation_ids:[],visibility:'primary',items:[{
        metric_id:'sales-amount',label:'metric.sales_amount_total',value_type:'decimal',value:'123.00',formatted_value:'123.00',trend:'unknown',calculation_id:'calculation-fixture',evidence_ids:['business-evidence'],
      }]});
    }
    else model.blocks.unshift({block_id:'summary',kind:'summary',order:1,binding,citation_ids:citations.map(c=>c.citation_id),visibility:'primary',body:'根据合成资料，统计周期为每月第一日至最后一日。[1] [2]'});
    return model;
  };
  window.fixture = {
    docs, opened:null, nextPrompt:'', reanalyzed:0, processing:0, historyMessages:[],
    legacy(count=4) { start(); wire({type:'citations',items:docs.slice(0,count)}); done(); },
    documents(attachment=false) {
      start(); const citations=docs.map((c,i)=>({...c,schema_version:'citation-item.v2',evidence_id:'evidence-'+i,source_type:attachment?'temporary_attachment':'chunk'}));
      wire({type:'answer_view',view_model:view(citations)});done();
    },
    web() { start(); wire({type:'citations',items:[{citation_id:'web',source_type:'public_web',file_name:'国家能源局（合成来源示例）',source_span:'https://www.nea.gov.cn/',preview_text:'示例摘要'}]});done(); },
    business() {
      start(); const model=view([{schema_version:'evidence-safe-citation.v2',citation_id:'business-citation',evidence_id:'business-evidence',source_type:'analytics',source_label_key:'sales_order_analytics'}],true);
      wire({type:'answer_view',view_model:model}); done();
    },
    plain(withConcepts=false) {
      start(); done(); if (withConcepts) concepts.value[store.messages.at(-1).id]=[{label:'惯性',prompt:'请解释惯性'},{label:'牛顿第一定律',prompt:'请解释牛顿第一定律'},{label:'力与运动',prompt:'请解释力与运动'}];
    },
    streaming() { start(); wire({type:'citations',items:docs}); },
    finish() { done(); },
    both() { window.fixture.legacy(); concepts.value[store.messages.at(-1).id]=[{label:'惯性',prompt:'请解释惯性'}]; },
    edge(value) { edge.value=value; },
    ids() { const m=store.messages.at(-1);return (m.answerView?.citations??m.citations).map(c=>c.citation_id); },
    restore() {
      window.fixture.historyMessages=store.messages.map((m,i)=>({message_id:'restored-'+i,session_id:'history-'+serial,
        role:m.role,content:m.content,citations:m.citations,structured_result:structuredResultFromMessage(m),
        request_id:m.requestId??null,ordinal:i+1,session_revision:2,idempotent_replay:false,delivery_status:'complete',error_code:null,created_at:date}));
      concepts.value={}; store.selectSession('history-'+serial);
    },
    sameCitation() { return window.fixture.opened?.citation === (store.messages.at(-1).answerView?.citations??store.messages.at(-1).citations)[0]; },
  };
  window.fixture.legacy();
  return () => h('main',{style:'height:100dvh;display:flex;flex-direction:column'},[
    h('header',{style:'padding:18px 28px;border-bottom:1px solid var(--c-border)'},'智能对话 · 来源胶囊（合成资料）'),
    h(ChatContainer,{key:store.sessionId,messages:store.messages,submitting:store.isStreaming,relatedConcepts:concepts.value,
      onOpenCitationSource:p=>{window.fixture.opened=p;},onBusinessPrompt:p=>{window.fixture.nextPrompt=p;},onReanalyzeAttachment:()=>{window.fixture.reanalyzed++;},onOpenProcessing:()=>{window.fixture.processing++;}}),
    edge.value?h('div',{style:'position:fixed;top:0;left:0;width:100px;height:28px;overflow:hidden'},h(SourceCapsule,{label:docs[0].file_name,kind:'pdf'})):null,
  ]);
} });
app.use(createPinia());app.mount('#fixture');
`;
const server = await createServer({
  root: path.join(root, "apps/web"), configFile: path.join(root, "apps/web/vite.config.ts"),
  logLevel: "error", server: { host: "127.0.0.1", port: 0, open: false },
  plugins: [{ name: "source-capsule-fixture",
    resolveId(id) { return id === "/__sources-entry.js" ? entryId : null; },
    load(id) { return id === entryId ? entry : null; },
    configureServer(vite) { vite.middlewares.use("/__sources-smoke", (_request, response) => {
      response.setHeader("Content-Type", "text/html; charset=utf-8");
      response.end('<!doctype html><html lang="zh-CN"><meta name="viewport" content="width=device-width,initial-scale=1"><title>来源胶囊验证</title><body><div id="fixture"></div><script type="module" src="/__sources-entry.js"></script></body></html>');
    }); },
  }],
});
let browser;
const checks = [];
try {
  await server.listen();
  const port=server.httpServer.address().port;
  browser=await chromium.launch({headless:true,executablePath:existsSync(chromium.executablePath())?chromium.executablePath():"C:/Program Files/Google/Chrome/Application/chrome.exe"});
  const page=await browser.newPage({viewport:{width:1440,height:900}});
  const errors=[], unexpected=[];
  page.on("pageerror",error=>errors.push(error.message));
  await page.route("**/*",async route=>{
    const url=new URL(route.request().url());
    if(url.hostname!=="127.0.0.1"||url.port!==String(port)){unexpected.push(url.href);return route.abort();}
    if(/^\/api\/sessions\/history-\d+\/messages$/.test(url.pathname)) return route.fulfill({json:await page.evaluate(()=>window.fixture.historyMessages)});
    if(url.pathname.startsWith("/api/")){unexpected.push(url.pathname);return route.abort();}
    return route.continue();
  });
  await page.addInitScript(()=>Object.defineProperty(navigator,"clipboard",{value:{writeText:async value=>{window.copied=value;}}}));
  await page.goto(`http://127.0.0.1:${port}/__sources-smoke`);
  const row=page.locator(".citation-badges");
  await row.waitFor();
  const footer=page.locator('.answer-footer');
  async function assertFooter() {
    assert.equal(await footer.count(),1);
    assert.equal(await page.locator('.message--assistant .message__actions').count(),0);
    assert.equal(await page.locator('.message--assistant > .citation-badges').count(),0);
    const layout=await footer.evaluate(el=>{
      const r=el.querySelector('.answer-footer__right').getBoundingClientRect(), f=el.getBoundingClientRect();
      const left=el.querySelector('.answer-footer__left')?.getBoundingClientRect();
      return {height:f.height,right:r.right,edge:f.right,leftRight:left?.right,
        sameLine:!left||Math.abs(left.top-r.top)<1,
        buttons:[...el.querySelectorAll('.answer-footer__right button')].map(b=>({y:b.getBoundingClientRect().top,w:b.offsetWidth,h:b.offsetHeight}))};
    });
    assert.equal(layout.height,28);assert.equal(layout.sameLine,true);
    assert.ok(Math.abs(layout.right-layout.edge)<1);
    if(layout.leftRight)assert.ok(layout.leftRight<=layout.right-130+1);
    assert.equal(layout.buttons.length,4);
    for(const button of layout.buttons){assert.equal(button.w,28);assert.equal(button.h,28);assert.equal(button.y,layout.buttons[0].y);}
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
    const onlyFold=footer.locator('.citation-badges .source-capsule');
    if(await onlyFold.count()===1){
      const box=await onlyFold.boundingBox(), left=await footer.locator('.answer-footer__left').boundingBox();
      if(left)assert.ok(box.x>=left.x && box.x+box.width<=left.x+left.width+1,'Collapsed source capsule must be fully visible');
    }
  }
  await assertFooter();
  assert.equal(await row.locator(".source-capsule").count(),3);
  const first=row.locator('[data-source-kind="pdf"]');
  const name=await page.evaluate(()=>window.fixture.docs[0].file_name);
  const ids=await page.evaluate(()=>window.fixture.ids());
  const size=await first.evaluate(el=>({height:el.offsetHeight,width:el.offsetWidth,labelClipped:el.querySelector('.source-capsule__label').scrollWidth>el.querySelector('.source-capsule__label').clientWidth}));
  assert.equal(size.height,28);assert.ok(size.width<=150);assert.equal(size.labelClipped,true);
  await first.hover();
  await page.waitForTimeout(80);
  assert.equal(await page.getByRole("tooltip").count(),0);
  await page.getByRole("tooltip").waitFor();
  assert.ok((await page.getByRole("tooltip").textContent()).includes(name));
  assert.equal(await page.getByRole("tooltip").evaluate(el=>el.parentElement===document.body),true);
  await page.screenshot({path:path.join(output,'tooltip-desktop.png'),fullPage:true,animations:'disabled'});
  await first.click();
  assert.equal(await page.evaluate(()=>window.fixture.sameCitation()),true);
  assert.deepEqual(await page.evaluate(()=>window.fixture.ids()),ids);
  await page.mouse.move(5,5);await first.blur();
  await page.getByRole("tooltip").waitFor({state:"hidden"});
  await first.focus();await page.getByRole("tooltip").waitFor();
  await page.keyboard.press("Escape");await page.getByRole("tooltip").waitFor({state:"hidden"});
  await row.getByRole("button",{name:/展开其余/}).click();
  assert.equal(await row.locator('[data-source-kind="word"]').count(),1);
  assert.equal(await row.locator('[data-source-kind="sheet"]').count(),1);
  await row.getByRole("button",{name:/收起其余/}).click();
  assert.equal(await row.locator('[data-source-kind="word"]').count(),0);
  await page.getByRole("button",{name:"复制助手回答"}).click();
  assert.equal(await page.evaluate(()=>window.copied.includes('[1] [2]')),true);
  const like=page.getByRole('button',{name:'赞同（仅本页，不提交后台）',exact:true});
  const dislike=page.getByRole('button',{name:'反对（仅本页，不提交后台）',exact:true});
  await like.click();assert.equal(await like.getAttribute('aria-pressed'),'true');
  assert.ok((await footer.getByRole('status').textContent()).includes('不会提交到后台'));
  await dislike.click();assert.equal(await like.getAttribute('aria-pressed'),'false');assert.equal(await dislike.getAttribute('aria-pressed'),'true');
  await dislike.click();assert.equal(await dislike.getAttribute('aria-pressed'),'false');
  await page.getByRole('button',{name:'更多回答操作',exact:true}).click();
  assert.equal(await page.getByRole('menu').evaluate(el=>el.parentElement===document.body),true);
  await page.keyboard.press('Escape');assert.equal(await page.getByRole('menu').count(),0);
  await page.keyboard.press('ArrowDown');await page.getByRole('menuitem',{name:'查看处理详情',exact:true}).click();
  assert.equal(await page.evaluate(()=>window.fixture.processing),1);
  checks.push('One Footer, four 28px actions on one row; reversible mutually exclusive page-only feedback, no API; keyboard/portal More menu and processing action');
  checks.push("Single/multiple files, exact size, ellipsis, +N, hover delay, keyboard/Escape, body Teleport, original citation identity, copy");

  await page.evaluate(()=>window.fixture.restore());
  await page.locator('.message-anchor').last().locator('.citation-badges').waitFor();
  assert.equal(await row.locator('.source-capsule').count(),3);
  assert.deepEqual(await page.evaluate(()=>window.fixture.ids()),ids);
  for(const attachment of [false,true]){
    await page.evaluate(value=>window.fixture.documents(value),attachment);
    await footer.locator('.citation-badges').waitFor();await assertFooter();
    assert.equal(await page.locator('.answer-view .citation-list').count(),0);
    await page.evaluate(()=>window.fixture.restore());
    await footer.locator('.citation-badges').waitFor();await assertFooter();
    if(attachment){await page.getByRole('button',{name:'更多回答操作',exact:true}).click();await page.getByRole('menuitem',{name:'重新分析',exact:true}).click();assert.equal(await page.evaluate(()=>window.fixture.reanalyzed),1);}
  }
  checks.push("Split SSE frames and actual session-list hydration preserve legacy/AnswerView V1/attachment sources, IDs and reanalysis action");
  await page.evaluate(()=>window.fixture.web());
  await row.locator('a').waitFor();
  await assertFooter();
  assert.equal(await row.locator('a').getAttribute('href'),'https://www.nea.gov.cn/');
  assert.equal(await row.locator('a').getAttribute('rel'),'noopener noreferrer');
  await page.evaluate(()=>window.fixture.business());
  await page.locator('[data-source-kind="data"]').waitFor();
  await assertFooter();
  assert.ok((await row.textContent()).includes('销售订单数据'));
  assert.ok((await row.locator('[data-source-kind="metric"]').textContent()).includes('销售总额'));
  assert.ok(!(await row.textContent()).includes('sales_order_analytics'));
  await page.evaluate(()=>window.fixture.restore());
  await page.locator('[data-source-kind="data"]').waitFor();
  await page.evaluate(()=>window.fixture.plain());
  await row.waitFor({state:'hidden'});
  assert.equal(await page.locator('.related-concepts').count(),0);
  assert.equal(await footer.locator('.answer-footer__left').count(),0);await assertFooter();
  await page.evaluate(()=>window.fixture.plain(true));
  await page.locator('.related-concepts').waitFor();
  await assertFooter();
  assert.equal(await row.count(),0);
  await page.getByRole('button',{name:'惯性',exact:true}).click();
  assert.equal(await page.evaluate(()=>window.fixture.nextPrompt),'请解释惯性');
  await page.screenshot({path:path.join(output,'concepts-desktop.png'),fullPage:true});
  await page.evaluate(()=>window.fixture.both());
  await assertFooter();assert.equal(await footer.locator('.related-concepts').count(),1);
  await page.evaluate(()=>window.fixture.streaming());
  assert.equal(await footer.count(),0);assert.equal(await row.count(),0);
  await page.evaluate(()=>window.fixture.finish());await footer.waitFor();await assertFooter();
  checks.push("Real safe web URL, analytics V2/hydration, no invented sources/concepts, optional concept prompts remain separate");

  await page.evaluate(()=>window.fixture.legacy(1));
  assert.equal(await row.locator('.source-capsule').count(),1);
  await page.evaluate(()=>window.fixture.legacy(4));
  const spacing=await row.locator('.source-capsule').evaluateAll(items=>items[1].getBoundingClientRect().left-items[0].getBoundingClientRect().right);
  assert.equal(spacing,6);
  for(const theme of ['original','slate','apricot','violet','dark-host']){
    await page.evaluate(theme=>{
      document.documentElement.dataset.colorTheme=theme;
      const dark=theme==='dark-host', style=document.documentElement.style;
      for(const [key,value] of Object.entries({'--c-bg':'#191c22','--c-surface':'#242832','--c-surface-soft':'#242832','--c-surface-2':'#2b313c','--c-surface-hover':'#344050','--c-text':'#f3f4f6','--c-text-sub':'#c5cbd7','--c-brand-soft':'#263a52','--c-border':'#39424e'})){
        if(dark)style.setProperty(key,value);else style.removeProperty(key);
      }
    },theme);
    for(const width of [1440,390,320]){
      await page.setViewportSize({width,height:900});
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
      await assertFooter();
      if(theme==='original'||theme==='dark-host') await page.screenshot({path:path.join(output,`${theme}-${width}.png`),fullPage:true});
    }
  }
  await page.setViewportSize({width:390,height:900});
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  const narrowCount=await row.locator('.source-capsule').count();assert.ok(narrowCount<=2);
  await row.getByRole('button',{name:/展开其余/}).click();await assertFooter();
  await row.getByRole('button',{name:/收起其余/}).click();await assertFooter();
  await page.evaluate(()=>window.fixture.edge(true));
  const edge=page.locator('main > div > .source-capsule-anchor').last();
  await edge.hover();await page.getByRole('tooltip').waitFor();
  const box=await page.getByRole('tooltip').boundingBox();
  assert.ok(box.x>=8&&box.x+box.width<=390-8);assert.ok(box.y>=28);
  await page.emulateMedia({reducedMotion:'reduce'});
  assert.equal(await page.getByRole('tooltip').evaluate(el=>getComputedStyle(el).animationName),'none');
  checks.push("Four existing palettes, simulated dark host, 1440/390/320px single row, responsive source folding, expanded left-only scroll, viewport-edge tooltip, reduced motion");
  assert.deepEqual(errors,[]);assert.deepEqual(unexpected,[]);
  writeFileSync(path.join(output,'visual-checks.json'),JSON.stringify({checks,size,errors,unexpected},null,2));
  console.log(checks.join('\n'));
}finally{if(browser)await browser.close();await server.close();}
