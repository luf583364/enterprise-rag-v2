/** Actual Vue component + native browser, synthetic data only; no business API. */
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from '../apps/web/node_modules/@playwright/test/index.mjs';
import { createServer } from '../apps/web/node_modules/vite/dist/node/index.js';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = path.join(root, 'artifacts/history-routing-20261012/subject-clarification-visual');
const moduleId = '\0subject-choice-fixture';
const entry = `
import { createApp, h, reactive } from 'vue';
import { createPinia } from 'pinia';
import Bubble from '/src/components/MessageBubble.vue';
import '/src/styles/tokens.css';
const choice = { schema_version: 'subject-choice.v1', question: '你指的是哪家公司？',
  pendingId: 'synthetic-pending', expiresAt: new Date(Date.now()+60000).toISOString(),
  options: [{option_id:'one',label:'样本科技有限公司'},{option_id:'two',label:'样本材料有限公司'}], all_option_id:'all' };
const state = reactive({ submitting:false, subjectChoice:choice });
window.resetChoice = (expired=false) => { state.submitting=false; state.subjectChoice={...choice, expiresAt:new Date(Date.now()+(expired?-1:60000)).toISOString()}; };
createApp({ render:()=>h(Bubble, {...state, message:{ id:'synthetic-assistant',role:'assistant',status:'complete',
  content:'你指的是哪家公司？请选择，或补充完整公司名称。',citations:[]},
  onSubjectChoice: value=>{window.lastChoice=value; state.submitting=true;} }) }).use(createPinia()).mount('#app');`;
const server = await createServer({ root:path.join(root,'apps/web'), configFile:path.join(root,'apps/web/vite.config.ts'),
  logLevel:'error', server:{host:'127.0.0.1',port:0,open:false}, plugins:[{
    name:'subject-choice-fixture', resolveId:id=>id==='/__subject-entry.js'?moduleId:null,
    load:id=>id===moduleId?entry:null,
    configureServer(vite) { vite.middlewares.use('/subject-choice-fixture', (_req,res)=>{
      res.setHeader('Content-Type','text/html; charset=utf-8');
      res.end('<!doctype html><html lang="zh-CN"><meta name="viewport" content="width=device-width,initial-scale=1"><title>主体澄清组件验收（合成数据）</title><body><main id="app" style="max-width:900px;margin:30px auto;padding:12px"></main><script type="module" src="/__subject-entry.js"></script></body></html>');
    }); },
  }] });
let browser;
try {
  await server.listen();
  const port=server.httpServer.address().port;
  const chrome='C:/Program Files/Google/Chrome/Application/chrome.exe';
  browser=await chromium.launch({headless:true,...(!existsSync(chromium.executablePath())&&existsSync(chrome)?{executablePath:chrome}:{})});
  const page=await browser.newPage();
  await page.route('**/*',route=>{
    const url=new URL(route.request().url());
    return url.origin===`http://127.0.0.1:${port}`&&!url.pathname.startsWith('/api/')?route.continue():route.abort();
  });
  const errors=[]; page.on('pageerror',e=>errors.push(e.message));
  mkdirSync(output,{recursive:true});
  for(const width of [1440,390]) {
    await page.setViewportSize({width,height:700});
    await page.goto(`http://127.0.0.1:${port}/subject-choice-fixture`,{waitUntil:'networkidle'});
    const choices=page.getByRole('group',{name:'确认查询主体'});
    await choices.getByRole('button',{name:'样本科技有限公司'}).focus();
    await page.keyboard.press('Enter');
    assert.equal((await page.evaluate(()=>window.lastChoice)).optionId,'one');
    assert.equal(await choices.locator('button:disabled').count(),3);
    await page.evaluate(()=>window.resetChoice());
    await choices.getByRole('button',{name:'都看一下'}).click();
    assert.equal((await page.evaluate(()=>window.lastChoice)).optionId,'all');
    await page.evaluate(()=>window.resetChoice());
    await page.screenshot({path:path.join(output,`choices-${width}.png`)});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'no horizontal overflow');
    await page.evaluate(()=>window.resetChoice(true));
    await choices.getByText(/过期/).waitFor();
    assert.equal(await choices.getByRole('button').count(),0);
  }
  assert.deepEqual(errors,[]);
  writeFileSync(path.join(output,'result.json'),JSON.stringify({kind:'synthetic-browser',widths:[1440,390],keyboard:true,all:true,disabled:true,expiry:true,errors},null,2));
  console.log('Subject choices: keyboard, click, all, disabled, expiry and responsive checks passed.');
} finally { await browser?.close(); await server.close(); }
