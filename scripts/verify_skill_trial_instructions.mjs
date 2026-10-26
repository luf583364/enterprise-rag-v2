/** Actual Vue page, synthetic intercepted APIs; no shared service or model calls. */
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { createServer as socketServer } from 'node:net';
import { fileURLToPath } from 'node:url';
import { createServer } from '../apps/web/node_modules/vite/dist/node/index.js';
import { chromium, expect } from '../apps/web/node_modules/@playwright/test/index.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const output=path.join(root,'artifacts',`skill-trial-instructions-${Date.now()}`);
const labels={source_report:'资料报告',table_processing:'处理表格',meeting_minutes:'会议纪要',policy_comparison:'制度对比'};
const skills=Object.entries(labels).map(([kind,label],index)=>({skill:{skill_id:kind,active_revision:null,enabled:false,revision:1},grants:[],versions:[{
 version:{skill_pin:{skill_id:kind,revision:1,skill_version:'1.0',content_hash:String(index+1).repeat(64)},display_name:label,description:label,adapter_kind:kind,origin:'dsh_official',inspection:{files:[],license:null}},
 state:{compatibility:'ready',status:'draft',reason_codes:[],trial_run_id:null,revision:1}}]}));
const entry=`import {createApp} from 'vue';import {createPinia} from 'pinia';import Page from '/src/views/ManagedSkillsPage.vue';
import {useAuthStore} from '/src/stores/auth';import '/src/styles/tokens.css';import '/src/styles/themes.css';
const app=createApp(Page);app.use(createPinia());const auth=useAuthStore();auth.user={user_id:'fixture-admin',status:'ACTIVE'};
auth.accessContext={user_id:'fixture-admin',status:'ACTIVE',capabilities:['system.platform.manage','system.runtime.read']};app.mount('#app');`;
const server=await createServer({root:path.join(root,'apps/web'),cacheDir:path.join(root,`apps/web/node_modules/.vite-fixtures/trial-instructions-${process.pid}`),
 server:{host:'127.0.0.1',port:0,open:false},plugins:[{name:'trial-instructions-fixture',
 resolveId(id){if(id==='virtual:trial-instructions')return '\0trial-instructions';},load(id){if(id==='\0trial-instructions')return entry;},
 configureServer(vite){vite.middlewares.use('/__trial-instructions',async(_req,res)=>{
 res.setHeader('Content-Type','text/html');res.end(await vite.transformIndexHtml('/__trial-instructions','<!doctype html><html lang="zh-CN"><head><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{margin:0;padding:30px;background:var(--app-canvas);font-family:var(--font-body),sans-serif;color:var(--c-text)}*{box-sizing:border-box}</style></head><body><div id="app"></div><script type="module" src="/@id/virtual:trial-instructions"></script></body></html>'));});}}]});
const submissions=[],errors=[],blocked=[],checks=[];let browser;
try{
 const reservation=socketServer();await new Promise(resolve=>reservation.listen(0,'127.0.0.1',resolve));const port=reservation.address().port;
 await new Promise(resolve=>reservation.close(resolve));await server.listen(port);const origin=`http://127.0.0.1:${port}`;
 const executablePath=[chromium.executablePath(),'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].find(existsSync);
 browser=await chromium.launch({headless:true,...(executablePath?{executablePath}:{})});
 const context=await browser.newContext({viewport:{width:1360,height:1000}});
 await context.route('**/*',route=>{
  const req=route.request(),url=new URL(req.url()),p=url.pathname;
  if(url.origin!==origin){blocked.push(req.url());return route.abort();}
  if(!p.startsWith('/api/'))return route.continue();
  const json=(body,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(body)});
  if(p==='/api/admin/managed-skills')return json({entries:skills});
  if(p==='/api/admin/managed-skills/runs')return json({entries:[]});
  if(p==='/api/admin/managed-skills/trial'){submissions.push(req.postDataJSON());return json({detail:{code:'synthetic_capture_only'}},409);}
  const item=skills.find(item=>p===`/api/admin/managed-skills/${item.skill.skill_id}`);if(item)return json(item);
  if(p==='/api/sessions')return json([{session_id:'owned-fixture',session_type:'dialogue',title:'合成试运行',created_at:'2026-10-26T00:00:00Z',message_revision:0}]);
  if(p==='/api/chat/attachments')return json([]);
  if(p==='/api/chat/attachments/capability')return json({mode:'original_job_v1',allow_csv:true});
  blocked.push(req.url());return route.abort();
 });
 const page=await context.newPage();page.on('pageerror',error=>errors.push(error.message));
 await page.goto(origin+'/__trial-instructions');
 const open=async label=>{await page.getByRole('button',{name:label,exact:true}).click();};
 const close=async()=>{await page.getByRole('button',{name:'关闭技能详情',exact:true}).click();};
 await open('处理表格');await expect(page.getByLabel('2. 说明希望得到的结果')).toHaveValue(/处理上传的表格/);await close();
 await open('资料报告');const instruction=page.getByLabel('测试要求',{exact:true});
 await expect(instruction).toHaveValue(/报告摘录/);assert.ok(!(await instruction.inputValue()).includes('表格'));
 await expect(instruction).toHaveAttribute('placeholder',/需求文档/);
 checks.push('Table → source report restores report instructions and report placeholder, never table text');
 const ownText='请整理所选需求文档中的背景、明确需求和限制，保留原文出处。';await instruction.fill(ownText);await close();
 await open('会议纪要');await expect(page.getByLabel('测试要求',{exact:true})).toHaveValue(/建议与正式决定/);await close();
 await open('制度对比');await expect(page.getByLabel('测试要求',{exact:true})).toHaveValue(/两份制度/);await close();
 await open('资料报告');await expect(instruction).toHaveValue(ownText);
 checks.push('Meeting/policy use correct defaults; returning to report preserves manually edited draft');
 await instruction.scrollIntoViewIfNeeded();mkdirSync(output,{recursive:true});await page.screenshot({path:path.join(output,'report-desktop.png')});
 await page.getByRole('button',{name:'开始试运行',exact:true}).click();
 await expect.poll(()=>submissions.length).toBe(1);
 assert.equal(submissions[0].skillPin.skill_id,'source_report');assert.equal(submissions[0].message,ownText);assert.deepEqual(submissions[0].outputFormats,['docx']);
 checks.push('Actual form submits edited report requirement with correct skill pin and DOCX; mocked 409 prevents any task');
 await page.setViewportSize({width:390,height:844});await instruction.scrollIntoViewIfNeeded();
 assert.ok(await page.locator('.skill-drawer').evaluate(el=>el.scrollWidth<=el.clientWidth+1));await page.screenshot({path:path.join(output,'report-mobile.png')});
 checks.push('390px drawer has no horizontal overflow');assert.deepEqual(errors,[]);assert.deepEqual(blocked,[]);
 writeFileSync(path.join(output,'results.json'),JSON.stringify({checks,submissions,errors,blocked,boundary:'Actual Vue component with synthetic API interception only; no model, shared service or publication'},null,2));
 console.log(JSON.stringify({output,checks},null,2));
}finally{await browser?.close();await server.close();}
