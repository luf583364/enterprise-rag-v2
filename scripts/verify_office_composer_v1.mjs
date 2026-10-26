/** Actual Vue SFC in an isolated browser; synthetic parent state, no API or model calls. */
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { createServer as createSocketServer } from 'node:net';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium, expect } from '../apps/web/node_modules/@playwright/test/index.mjs';
import { createServer } from '../apps/web/node_modules/vite/dist/node/index.js';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = path.join(root, 'artifacts/office-composer-20261023');
const files = ['apps/web/src/components/dialogue/DialogueComposer.vue', 'apps/web/src/views/DialogueView.vue',
  'apps/web/src/components/dialogue/DialogueComposer.test.ts', 'apps/web/src/views/DialogueView.lifecycle.test.ts',
  'scripts/verify_office_composer_v1.mjs', 'apps/web/src/components/dialogue/WorkbookPlanEditor.vue'];
const fingerprint = () => Object.fromEntries(files.map(file => [file, createHash('sha256').update(readFileSync(path.join(root, file))).digest('hex')]));
const before = fingerprint();
const head = execFileSync('git', ['rev-parse', 'HEAD'], { cwd: root, encoding: 'utf8' }).trim();
const dirtyDiffSha256 = createHash('sha256').update(execFileSync('git', ['diff', 'HEAD', '--', ...files], { cwd: root })).digest('hex');
const entry = `
import { createApp, reactive } from 'vue';
import DialogueComposer from '/src/components/dialogue/DialogueComposer.vue';
import '/src/styles/tokens.css'; import '/src/styles/themes.css';
const skill = {skillPin:{skill_id:'synthetic.minutes',revision:1,skill_version:'test',content_hash:'a'.repeat(64)},displayName:'合成会议纪要',safeDescription:'仅用于浏览器交互',adapterKind:'meeting_minutes',available:true,reasonCodes:[]};
const state = reactive({draft:'',selected:null,sent:[],selections:0,loading:false,skills:[skill],attachments:[]});
window.composerState=state;
createApp({components:{DialogueComposer},setup(){return {state,
  choose(skill){state.selected=skill;state.selections++;},
  send(payload){state.sent.push(payload);state.selected=null;}
};},template:\`<main><h1>办公输入框隔离验证</h1><p>真实组件 · 合成父状态 · 不连接业务服务</p>
<DialogueComposer v-model="state.draft" skills-enabled :managed-skills="state.skills" :skills-loading="state.loading"
 :selected-skill="state.selected" :attachments="state.attachments" @select-skill="choose" @send-message="send" /></main>\`}).mount('#app');
`;
const server = await createServer({
  root: path.join(root, 'apps/web'),
  cacheDir: path.join(root, `apps/web/node_modules/.vite-fixtures/office-composer-${process.pid}`),
  resolve: { alias: { vue: path.join(root, 'apps/web/node_modules/vue/dist/vue.esm-bundler.js') } },
  server: { host: '127.0.0.1', port: 0, strictPort: true, open: false },
  plugins: [{ name: 'office-composer-fixture',
    resolveId(id) { if(id === 'virtual:office-composer') return '\0office-composer'; },
    load(id) { if(id === '\0office-composer') return entry; },
    configureServer(vite) { vite.middlewares.use('/__office-composer', async (_req,res) => {
      res.setHeader('Content-Type','text/html');
      res.end(await vite.transformIndexHtml('/__office-composer', '<!doctype html><html lang="zh-CN"><head><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{background:var(--app-canvas)}main{max-width:1000px;margin:160px auto}p{color:var(--c-text-sub)}</style></head><body><div id="app"></div><script type="module" src="/@id/virtual:office-composer"></script></body></html>'));
    }); },
  }],
});
let browser;
try {
  // Vite treats port zero as its default; allocate an ephemeral port explicitly.
  const reservation = createSocketServer();
  await new Promise((resolve,reject) => { reservation.once('error',reject); reservation.listen(0,'127.0.0.1',resolve); });
  const port = reservation.address().port;
  await new Promise((resolve,reject) => reservation.close(error => error ? reject(error) : resolve()));
  await server.listen(port);
  const origin = `http://127.0.0.1:${server.httpServer.address().port}`;
  const executablePath = [chromium.executablePath(), 'C:/Program Files/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].find(existsSync);
  browser = await chromium.launch({headless:true,...(executablePath ? {executablePath} : {})});
  const context = await browser.newContext({viewport:{width:1440,height:1000}});
  const blocked = [], errors = [], checks = [];
  await context.route('**/*', route => {
    const url = new URL(route.request().url());
    if(url.origin === origin && !url.pathname.startsWith('/api/')) return route.continue();
    blocked.push(url.href); return route.abort();
  });
  const page = await context.newPage();
  page.on('pageerror',error => errors.push(error.message));
  await page.goto(origin+'/__office-composer');
  const input = page.getByRole('combobox',{name:'输入对话问题',exact:true});
  const send = page.getByRole('button',{name:'发送消息',exact:true});
  const option = page.getByRole('option');
  await input.fill('/workspace'); await expect(send).toBeEnabled();
  await input.press('Enter');
  assert.equal(await page.evaluate(()=>window.composerState.sent[0].message),'/workspace');
  checks.push('Unmatched single-segment path sends as ordinary text');
  for(const value of ['https://example.test/a','/workspace/a','普通 / 文本']) {
    await input.fill(value); await expect(option).toHaveCount(0); await expect(send).toBeEnabled();
  }
  await input.fill('/会议'); await expect(option).toHaveCount(1); await expect(send).toBeDisabled();
  await input.press('Escape'); await expect(option).toHaveCount(0); await expect(send).toBeEnabled();
  await input.press('Enter');
  assert.equal(await page.evaluate(()=>window.composerState.sent[1].message),'/会议');
  checks.push('URL/path/text stay ordinary; Escape restores matching query as plain text');
  await input.fill('/'); await expect(option).toHaveCount(1);
  await input.dispatchEvent('compositionstart');
  await input.dispatchEvent('keydown',{key:'Enter',isComposing:true});
  assert.equal(await input.inputValue(),'/');
  assert.equal(await page.evaluate(()=>window.composerState.selections),0);
  assert.equal(await page.evaluate(()=>window.composerState.sent.length),2);
  await input.dispatchEvent('compositionend');
  await input.press('ArrowDown'); await input.press('Enter');
  await expect(page.getByLabel('本次任务技能',{exact:true})).toBeVisible();
  assert.equal(await page.evaluate(()=>window.composerState.selections),1);
  assert.equal(await page.evaluate(()=>window.composerState.sent.length),2);
  mkdirSync(output,{recursive:true});
  await page.screenshot({path:path.join(output,'selected-skill.png')});
  await input.fill('整理合成记录'); await input.press('Enter');
  const selectedPayload = await page.evaluate(()=>window.composerState.sent[2]);
  assert.equal(selectedPayload.skillSelection.pin.skill_id,'synthetic.minutes');
  await expect(page.getByLabel('本次任务技能',{exact:true})).toHaveCount(0);
  await input.fill('下一条普通问题'); await input.press('Enter');
  assert.equal(await page.evaluate(()=>window.composerState.sent[3].skillSelection),undefined);
  checks.push('Synthetic IME Enter inert; keyboard selection emits once without submitting; cleared parent selection does not leak into next payload');
  await page.evaluate(()=>{window.composerState.loading=true;});
  await input.fill('/workspace'); await expect(send).toBeDisabled();
  await input.press('Escape'); await expect(send).toBeEnabled();
  await page.evaluate(()=>{window.composerState.loading=false;});
  await page.screenshot({path:path.join(output,'plain-path-after-escape.png')});
  checks.push('Loading does not accidentally submit lookup; explicit Escape releases plain text');
  await page.evaluate(()=>{
    const state=window.composerState;
    state.selected={...state.skills[0],adapterKind:'table_processing',displayName:'合成表格处理'};
    state.attachments=[{id:'base',name:'基准.xlsx',attachmentRef:'base-ref',size:10,status:'ready',progress:100},
      {id:'source',name:'来源.csv',attachmentRef:'source-ref',size:10,status:'ready',progress:100}];
  });
  await input.fill('使用合成表格按订单号补列');
  await expect(send).toBeDisabled();
  await page.getByRole('combobox',{name:'表格处理操作',exact:true}).click();
  await page.getByRole('option',{name:'按键补列（可多来源）',exact:true}).click();
  await page.getByRole('combobox',{name:'基准文件',exact:true}).click();
  await page.getByRole('option',{name:'基准.xlsx',exact:true}).click();
  await page.getByLabel('文件 1 工作表',{exact:true}).fill('数据');
  for (const index of [1,2]) for(const [name,value] of [['表头行','1'],['数据首行','2'],['数据末行','8'],['首列序号','1'],['末列序号','4']]) {
    await page.getByLabel(`文件 ${index} ${name}`,{exact:true}).fill(value);
  }
  await expect(send).toBeDisabled();
  await page.getByRole('button',{name:'添加匹配键',exact:true}).click();
  await page.getByLabel('基准匹配列',{exact:true}).fill('订单号');
  await page.getByRole('combobox',{name:'匹配来源文件',exact:true}).click();
  await page.getByRole('option',{name:'来源.csv',exact:true}).click();
  await page.getByLabel('来源匹配列',{exact:true}).fill('订单编号');
  await page.getByRole('button',{name:'添加列映射',exact:true}).click();
  await page.getByRole('combobox',{name:'映射来源文件',exact:true}).click();
  await page.getByRole('option',{name:'来源.csv',exact:true}).click();
  await page.getByLabel('来源列名',{exact:true}).fill('金额');
  await page.getByLabel('输出列名',{exact:true}).fill('来源金额');
  await expect(send).toBeEnabled();
  await page.getByLabel('文件 2 数据末行',{exact:true}).fill(''); await expect(send).toBeDisabled();
  await page.getByLabel('文件 2 数据末行',{exact:true}).fill('8'); await expect(send).toBeEnabled();
  await page.screenshot({path:path.join(output,'workbook-enrich.png'),fullPage:true});
  await send.click();
  const tablePayload = await page.evaluate(()=>window.composerState.sent.at(-1));
  assert.equal(tablePayload.skillSelection.output_format,'xlsx');
  assert.equal(tablePayload.skillSelection.workbook_plan.operation,'enrich');
  assert.equal(tablePayload.skillSelection.workbook_plan.write_mode,'append');
  assert.deepEqual(tablePayload.attachmentRefs,['base-ref','source-ref']);
  assert.deepEqual(tablePayload.skillSelection.workbook_plan.keys,[{baseline_column:'订单号',source_id:'source-ref',source_column:'订单编号'}]);
  assert.deepEqual(tablePayload.skillSelection.workbook_plan.inputs[1].csv_options,{encoding:'utf-8-sig',delimiter:'comma'});
  checks.push('Real table form blocks incomplete ranges/mappings, restores disabled state when range cleared, emits exact authorized-ref-shaped plan with XLSX and append defaults');
  assert.deepEqual(errors,[]); assert.deepEqual(blocked,[]); assert.deepEqual(fingerprint(),before,'Source changed during verification');
  const result={checkedAt:new Date().toISOString(),head,dirtyDiffSha256,sourceSha256:before,
    environment:{platform:process.platform,node:process.version,browser:browser.version(),executablePath,origin},
    checks,browserErrors:errors,blockedRequests:blocked,apiCalls:0,modelCalls:0,
    scope:'Real DialogueComposer.vue; synthetic parent lifecycle. Not full DialogueView/backend/Agent acceptance.',output};
  writeFileSync(path.join(output,'result.json'),JSON.stringify(result,null,2));
  console.log(JSON.stringify(result,null,2));
} finally { await browser?.close(); await server.close(); }
