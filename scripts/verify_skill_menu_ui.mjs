/** Real composer with synthetic catalog props; no shared service, API or model calls. */
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, writeFileSync } from 'node:fs';
import { createServer as createSocketServer } from 'node:net';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { chromium, expect } from '../apps/web/node_modules/@playwright/test/index.mjs';
import { createServer } from '../apps/web/node_modules/vite/dist/node/index.js';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = path.join(root, 'artifacts', `skill-menu-ui-${Date.now()}`);
const entry = `
import { createApp, reactive } from 'vue';
import DialogueComposer from '/src/components/dialogue/DialogueComposer.vue';
import {runBusinessTurn} from '/src/api/business';
import '/src/styles/tokens.css'; import '/src/styles/themes.css';
const examples = [
 ['table_processing','处理表格','按订单号匹配两张表，补充字段或核对差异'],
 ['meeting_minutes','整理会议','从会议资料中整理议题、决策和待办事项'],
 ['policy_comparison','对比审阅','对照两份资料，列出差异与需要确认的内容'],
 ['source_report','制作报告','依据提供的资料整理报告草稿'],
 ['verified_report','分析报告','使用已验证的分析结果制作报告'],
 ['instruction','写作方法','按团队方法整理本次输入的文字']
];
const skills = examples.map(([adapterKind,displayName,safeDescription],i)=>({
 skillPin:{skill_id:'synthetic.'+i,revision:1,skill_version:'preview',content_hash:'a'.repeat(64)},
 displayName,safeDescription,adapterKind,available:i!==4,reasonCodes:i===4?['skill_execution_unavailable']:[]
}));
const shortcut = {skillId:'knowledge.answer',displayName:'授权知识问答',safeDescription:'在已授权的企业知识范围内查找答案',prompt:'请查询企业知识：',available:true,reasonCode:null};
const state = reactive({draft:'',skills,shortcuts:[shortcut],selected:null,loading:false,error:'',selections:0,sends:0,manage:0,payload:null,attachments:[]});
window.fixture=state;
window.instructionFixture=skills[5];
async function submit(payload){state.sends++;state.payload=payload;state.result=await runBusinessTurn({...payload,sessionId:'instruction-fixture-session',history:[]});}
createApp({components:{DialogueComposer},setup(){return {state,submit};},template:\`
<main><div class="fixture-label">技能菜单 · 界面示例</div><p class="fixture-note">以下为合成目录，用于检查排版与交互，不代表已开通能力。</p>
<DialogueComposer v-model="state.draft" skills-enabled can-manage-skills
 :managed-skills="state.skills" :selected-skill="state.selected" :attachments="state.attachments" :skills="state.shortcuts" :skills-loading="state.loading" :skills-error="state.error"
 @select-skill="state.selected=$event;state.selections++" @send-message="submit" @manage-skills="state.manage++" />
</main>\`}).mount('#app');`;
const server = await createServer({
 root:path.join(root,'apps/web'), cacheDir:path.join(root,`apps/web/node_modules/.vite-fixtures/skill-menu-${process.pid}`),
 resolve:{alias:{vue:path.join(root,'apps/web/node_modules/vue/dist/vue.esm-bundler.js')}},
 server:{host:'127.0.0.1',port:0,strictPort:true,open:false},
 plugins:[{name:'skill-menu-ui-fixture',
  resolveId(id){if(id==='virtual:skill-menu-ui')return '\0skill-menu-ui';},
  load(id){if(id==='\0skill-menu-ui')return entry;},
  configureServer(vite){vite.middlewares.use('/__skill-menu-ui',async(_req,res)=>{
   res.setHeader('Content-Type','text/html');
   res.end(await vite.transformIndexHtml('/__skill-menu-ui','<!doctype html><html lang="zh-CN"><head><meta name="viewport" content="width=device-width,initial-scale=1"><style>*{box-sizing:border-box}body{margin:0;background:var(--app-canvas);font-family:var(--font-body),sans-serif;color:var(--c-text)}main{max-width:920px;margin:auto;padding:610px 24px 36px}.fixture-label{position:absolute;top:80px;font-size:24px;font-weight:600}.fixture-note{position:absolute;top:120px;color:var(--c-text-muted);font-size:14px;max-width:calc(100% - 48px)}@media(max-width:700px){main{padding:570px 12px 24px}.fixture-label{top:28px}.fixture-note{top:66px}}</style></head><body><div id="app"></div><script type="module" src="/@id/virtual:skill-menu-ui"></script></body></html>'));
  });},
 }],
});
let browser;
try {
 const reservation=createSocketServer();
 await new Promise((resolve,reject)=>{reservation.once('error',reject);reservation.listen(0,'127.0.0.1',resolve);});
 const port=reservation.address().port;
 await new Promise((resolve,reject)=>reservation.close(error=>error?reject(error):resolve()));
 await server.listen(port);
 const origin=`http://127.0.0.1:${port}`;
 const executablePath=[chromium.executablePath(),'C:/Program Files/Google/Chrome/Application/chrome.exe','C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].find(existsSync);
 browser=await chromium.launch({headless:true,...(executablePath?{executablePath}:{})});
 const context=await browser.newContext({viewport:{width:1280,height:900}});
 const blocked=[],errors=[],checks=[],chatBodies=[];
 await context.route('**/*',route=>{
  const url=new URL(route.request().url());
  if(url.origin===origin&&url.pathname==='/api/chat'){
   chatBodies.push(route.request().postDataJSON());
   return route.fulfill({status:200,contentType:'text/event-stream',body:'data: '+JSON.stringify({type:'error',code:'fixture_only',message:'Synthetic transport validation; no model invoked'})+'\n\n'});
  }
  if(url.origin===origin&&!url.pathname.startsWith('/api/'))return route.continue();
  blocked.push(url.href);return route.abort();
 });
 const page=await context.newPage();page.on('pageerror',error=>errors.push(error.message));
 await page.goto(origin+'/__skill-menu-ui');
 const input=page.getByRole('combobox',{name:'输入对话问题',exact:true});
 const options=page.getByRole('option');
 await input.fill('/');await expect(options).toHaveCount(7);
 const geometry=await page.locator('.skill-option').evaluateAll(rows=>rows.map(row=>{
  const rect=selector=>{const r=row.querySelector(selector).getBoundingClientRect();return {x:r.x,y:r.y,height:r.height};};
  return {name:rect('.skill-option-name'),description:rect('.skill-option-description'),kind:rect('.skill-option-kind'),height:row.getBoundingClientRect().height};
 }));
 for(const row of geometry){assert.equal(row.name.x,geometry[0].name.x);assert.equal(row.description.x,geometry[0].description.x);assert.equal(row.kind.x,geometry[0].kind.x);}
 assert.equal(geometry[0].height,geometry[1].height);
 await expect(options.nth(4)).toHaveAttribute('aria-disabled','true');
 await options.nth(4).click({force:true});assert.equal(await page.evaluate(()=>window.fixture.selections),0);
 mkdirSync(output,{recursive:true});await page.screenshot({path:path.join(output,'desktop.png')});
 checks.push('Desktop columns aligned, available row heights equal, unavailable click inert');
 await input.fill('/表格');await expect(options).toHaveCount(1);await input.press('Enter');
 assert.equal(await page.evaluate(()=>window.fixture.selected.adapterKind),'table_processing');
 assert.equal(await page.evaluate(()=>window.fixture.sends),0);
 checks.push('Search selects the matching skill without submitting');
 await page.evaluate(()=>{const s=window.fixture;s.skills=Array.from({length:18},(_,i)=>({...s.skills[0],skillPin:{...s.skills[0].skillPin,skill_id:'synthetic.long.'+i},displayName:'表格任务 '+i}));});
 await input.fill('/');for(let i=0;i<16;i++)await input.press('ArrowDown');
 await expect(page.locator('.skill-option.active')).toHaveText(/表格任务 16/);
 const visible=await page.locator('.skill-option.active').evaluate(row=>{const r=row.getBoundingClientRect(),p=row.parentElement.getBoundingClientRect();return r.top>=p.top-1&&r.bottom<=p.bottom+1;});
 assert.ok(visible);assert.ok(await page.locator('[role=listbox]').evaluate(el=>el.scrollTop>0));
 await input.press('Escape');await expect(options).toHaveCount(0);
 checks.push('Keyboard selection scrolls inside the list and Escape closes');
 await page.evaluate(()=>{window.fixture.skills=[];});await input.fill('');await input.fill('/');
 await expect(page.getByText('当前账号暂无可用企业技能',{exact:true})).toBeVisible();await expect(options).toHaveCount(1);
 await page.screenshot({path:path.join(output,'empty-catalog.png')});
 await page.getByRole('button',{name:'查看企业技能'}).click();assert.equal(await page.evaluate(()=>window.fixture.manage),1);
 await page.evaluate(()=>{window.fixture.error='办公技能：企业技能尚未开放。';});await input.focus();
 await expect(page.getByText('办公技能：企业技能尚未开放。',{exact:true})).toBeVisible();
 await expect(input).toHaveAttribute('aria-controls','dialogue-skill-menu');
 await expect(input).toHaveAttribute('aria-activedescendant',/dialogue-skill-option-/);
 await expect(options).toHaveCount(1);
 checks.push('Empty catalog keeps shortcut and management entry; partial error retains accessible list');
 await page.evaluate(()=>{window.fixture.loading=true;});await expect(options).toHaveCount(0);
 await expect(page.getByText('正在确认可用技能…',{exact:true})).toBeVisible();
 await page.evaluate(()=>{const s=window.fixture;s.loading=false;s.error='';s.skills=[{...s.selected,available:false,reasonCodes:['skill_execution_unavailable']}];});
 await page.setViewportSize({width:390,height:844});await input.focus();
 await expect(options).toHaveCount(2);
 assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await expect(page.locator('.skill-option-reason')).toBeVisible();
 await page.screenshot({path:path.join(output,'mobile.png'),fullPage:true});
 checks.push('Loading is explicit; mobile has no horizontal overflow and retains unavailable reason');
 await page.setViewportSize({width:1280,height:900});
 await page.evaluate(()=>{const s=window.fixture;s.selected=null;s.skills=[window.instructionFixture];s.draft='/写作';});
 await input.focus();await expect(options).toHaveCount(1);await input.press('Enter');
 await expect(page.getByText('写作方法',{exact:true})).toBeVisible();
 await expect(page.getByText('任务名称',{exact:true})).toHaveCount(0);
 await input.fill('请整理这段文字：会议决定先核对资料。');
 await page.screenshot({path:path.join(output,'instruction-selected.png')});
 await input.press('Enter');
 const sent=await page.evaluate(()=>window.fixture.payload);
 assert.deepEqual(sent,{message:'请整理这段文字：会议决定先核对资料。',attachmentRefs:[],instructionSkillSelection:{schema_version:'instruction-skill-selection.v1',pin:{skill_id:'synthetic.5',revision:1,skill_version:'preview',content_hash:'a'.repeat(64)}}});
 await expect.poll(()=>chatBodies.length).toBe(1);
 assert.deepEqual(chatBodies[0].instruction_skill_selection,sent.instructionSkillSelection);
 assert.equal(chatBodies[0].session_id,'instruction-fixture-session');assert.equal(chatBodies[0].message,sent.message);
 assert.deepEqual(chatBodies[0].attachment_refs,[]);assert.equal('skill_selection' in chatBodies[0],false);
 checks.push('Composer payload reaches real business/chat clients as instruction_skill_selection in intercepted POST body');
 await page.evaluate(()=>{window.fixture.attachments=[{id:'file-1',attachmentRef:'file-1',name:'资料.txt',contentType:'text/plain',status:'ready',size:12,progress:100}];});
 await input.fill('不能借技能读取附件');await input.press('Enter');
 assert.equal(await page.evaluate(()=>window.fixture.sends),1);
 await expect(page.getByText('请先移除附件，或移除该技能后继续处理文件。',{exact:true})).toBeVisible();
 checks.push('Instruction selection sends only typed pin and current text; Office form absent and attachments block submission');
 assert.deepEqual(errors,[]);assert.deepEqual(blocked,[]);
 const result={checkedAt:new Date().toISOString(),scope:'Real DialogueComposer and business/chat clients, intercepted synthetic API only; not shared environment or business execution',checks,geometry,chatBodies,browserErrors:errors,blockedRequests:blocked,browser:browser.version(),output};
 writeFileSync(path.join(output,'result.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result,null,2));
} finally {await browser?.close();await server.close();}
