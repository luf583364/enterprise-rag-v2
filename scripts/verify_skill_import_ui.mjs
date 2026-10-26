/** Actual Vue page; intercepted API fixtures only. No shared API, models, or business data. */
import assert from 'node:assert/strict';
import { mkdirSync, writeFileSync, existsSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from '../apps/web/node_modules/vite/dist/node/index.js';
import { chromium, expect } from '../apps/web/node_modules/@playwright/test/index.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const output=path.join(root,'artifacts','skill-lifecycle-ui');mkdirSync(output,{recursive:true});
const entry=`import {createApp} from 'vue';import {createPinia} from 'pinia';
import Page from '/src/views/ManagedSkillsPage.vue';import {useAuthStore} from '/src/stores/auth';
import '/src/styles/tokens.css';import '/src/styles/themes.css';
const app=createApp(Page);app.use(createPinia());const auth=useAuthStore();
auth.user={user_id:'fixture-admin',status:'ACTIVE'};auth.accessContext={user_id:'fixture-admin',status:'ACTIVE',capabilities:['system.platform.manage','system.runtime.read','authorization.grant.manage','network.egress_grant.manage']};window.fixtureAuth=auth;app.mount('#app');`;
const server=await createServer({root:path.join(root,'apps/web'),cacheDir:path.join(root,`apps/web/node_modules/.vite-fixtures/skill-import-${process.pid}`),server:{host:'127.0.0.1',port:0,open:false},plugins:[{
 name:'skill-import-fixture',resolveId(id){if(id==='virtual:skill-import')return '\0skill-import'},load(id){if(id==='\0skill-import')return entry},
 configureServer(vite){vite.middlewares.use('/__skill-import',async(_req,res)=>{res.setHeader('Content-Type','text/html');res.end(await vite.transformIndexHtml('/__skill-import','<!doctype html><html lang="zh-CN"><head><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{margin:0;padding:35px;background:var(--app-canvas);font-family:var(--font-body),sans-serif;color:var(--c-text)}*{box-sizing:border-box}</style></head><body><div id="app"></div><script type="module" src="/@id/virtual:skill-import"></script></body></html>'))})}
}]});
let browser,skill,run,mode='ready',calls=[],holdImport=false,releaseImport;
const errors=[],blocked=[],checks=[];
function reset(next='ready'){
 mode=next;calls=[];run=null;
 skill={skill:{skill_id:'office.meeting-minutes',active_revision:null,enabled:false,revision:1,updated_at:'2026-10-25T00:00:00Z'},grants:[],versions:[{version:{skill_pin:{skill_id:'office.meeting-minutes',revision:1,skill_version:'1.0',content_hash:'a'.repeat(64)},display_name:'会议纪要',description:'整理会议决定与行动项，保留来源与未明确事项。',adapter_kind:'meeting_minutes',origin:'dsh_official',inspection:{license:null,files:[]}},state:{compatibility:'unchecked',status:'draft',trial_run_id:null,reason_codes:[],revision:1}}]};
 if(next==='enabled'){skill.skill.enabled=true;skill.skill.active_revision=1;skill.grants=[{subject_type:'DEPARTMENT',subject_id:'sales',active:true,valid_from:null,valid_until:null}]}
 if(next.startsWith('instruction')){
  skill.versions[0].version.adapter_kind='instruction';skill.versions[0].version.origin='github';
  skill.versions[0].version.display_name='团队写作';
  skill.versions[0].version.description='按团队写作方法整理输入的文字。';
  if(next!=='instruction-no-policy')skill.versions[0].publicationPolicy='instruction_check';
  if(next==='instruction-update'){skill.skill.enabled=true;skill.skill.active_revision=1;skill.grants=[{subject_type:'DEPARTMENT',subject_id:'sales',active:true,valid_from:null,valid_until:null}];skill.versions[0].state.model_use_scope='configured_models'}
 }
}
try{
 await server.listen();const origin=`http://127.0.0.1:${server.httpServer.address().port}`;
 const executablePath=[chromium.executablePath(),'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].find(existsSync);
 browser=await chromium.launch({headless:true,...(executablePath?{executablePath}:{})});
 const context=await browser.newContext({viewport:{width:1440,height:1000}});
 await context.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),p=url.pathname;
  if(url.origin!==origin){blocked.push(req.url());return route.abort()}
  if(!p.startsWith('/api/'))return route.continue();
  calls.push({path:p,method:req.method(),body:req.method()==='GET'?null:req.headers()['content-type']?.includes('application/json')?req.postDataJSON():{multipart:true}});
  const json=(body,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(body)});
  const fail=()=>json({detail:{message:'fixture failure'}},503);
  if(p==='/api/sessions')return json([{session_id:'session-one',session_type:'dialogue',title:'合成验证会话',created_at:'2026-10-25T00:00:00Z',message_revision:0}]);
  if(p==='/api/chat/attachments')return json([]);
  if(p==='/api/admin/departments')return json([{department_id:'sales',display_name:'销售部',status:'ACTIVE'}]);
  if(p==='/api/admin/managed-skills')return json({entries:[skill]});
  if(p==='/api/admin/managed-skills/runs')return json({entries:run?[run]:[]});
  if(p==='/api/admin/managed-skills/office.meeting-minutes')return json(skill);
  if(p.endsWith('/register-official')||p.endsWith('/import-github')||p.endsWith('/import-zip')){
   if(holdImport)await new Promise(resolve=>{releaseImport=resolve});
   if(mode==='adapter'){skill.versions[0].version.adapter_kind='unadapted';skill.versions[0].version.origin='github'}
   return json(skill.versions[0].version);
  }
  if(p.endsWith('/check')){
   if(mode==='check-fail')return fail();
   skill.versions[0].state.compatibility=mode==='adapter'?'needs_adapter':'ready';skill.versions[0].state.revision++;
   if(mode==='instruction-unsupported'){skill.versions[0].state.compatibility='unsupported';skill.versions[0].state.reason_codes=['skill_instruction_dependencies_unsupported']}
   return json(skill.versions[0].state);
  }
  if(p.endsWith('/trial')){
   run={run_id:'trial-one',actor_id:'fixture-admin',session_id:'session-one',mode:'trial',skill_pin:{...skill.versions[0].version.skill_pin},status:'running',attempt:1,artifacts:[],error_code:null};return json(run);
  }
  if(p==='/api/chat/managed-skills/runs/trial-one'){
   run.status=mode==='trial-fail'?'failed':'succeeded';
   if(run.status==='succeeded'){skill.versions[0].state.trial_run_id=run.run_id;skill.versions[0].state.revision++}
   if(mode==='stale-run')run.skill_pin.content_hash='b'.repeat(64);
   return json(run);
  }
  if(p.endsWith('/grants')){
   if(mode==='grant-fail')return fail();
   const body=req.postDataJSON();assert.equal(body.expectedRevision,skill.skill.revision);skill.skill.revision++;
   skill.grants=body.subjects.map(g=>({subject_type:g.subjectType,subject_id:g.subjectId,active:g.active,valid_from:g.validFrom??null,valid_until:g.validUntil??null}));
   const saved={...skill.skill};if(mode==='concurrent')skill.skill.revision++;
   return json(saved);
  }
  if(p.endsWith('/publish')){
   if(mode==='publish-fail')return fail();
   assert.equal(req.postDataJSON().expectedRevision,skill.skill.revision);
   assert.equal(req.postDataJSON().expectedStateRevision,skill.versions[0].state.revision);
   if(skill.versions[0].version.adapter_kind==='instruction'){assert.ok(['intranet_only','configured_models'].includes(req.postDataJSON().modelUseScope));skill.versions[0].state.model_use_scope=req.postDataJSON().modelUseScope}
   else assert.equal(run.status,'succeeded');
   skill.skill.enabled=true;skill.skill.active_revision=1;skill.skill.revision++;return json(skill.skill);
  }
  if(p.endsWith('/disable')){assert.equal(req.postDataJSON().expectedRevision,skill.skill.revision);skill.skill.enabled=false;skill.skill.revision++;return json(skill.skill)}
  blocked.push(p);return route.abort();
 });
 const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(10000);
 async function begin(next='ready'){reset(next);await page.goto(origin+'/__skill-import');await page.getByRole('button',{name:'添加技能',exact:true}).click()}
 async function inspect(){await page.getByRole('button',{name:'识别并检查',exact:true}).click();await expect(page.getByRole('heading',{name:mode.startsWith('instruction')?'团队写作':'会议纪要',exact:true})).toBeVisible()}
 async function trial(){await page.getByRole('combobox',{name:'我的对话会话'}).click();await page.getByRole('option',{name:'合成验证会话'}).click();await page.getByRole('button',{name:'开始试运行',exact:true}).click()}
 const next=()=>page.getByRole('button',{name:'继续：设置使用范围'});
 const finish=()=>page.getByRole('button',{name:'保存范围并启用',exact:true});
 await begin();await page.screenshot({path:path.join(output,'01-source.png')});await inspect();await expect(next()).toBeDisabled();
 await page.screenshot({path:path.join(output,'02-validation.png')});await trial();await expect(next()).toBeEnabled();await next().click();
 await page.getByRole('checkbox',{name:'销售部'}).check();
 await page.screenshot({path:path.join(output,'03-scope.png')});await finish().click();await expect(page.getByRole('button',{name:'完成',exact:true})).toBeVisible();
 assert.deepEqual(calls.filter(c=>['/grants','/publish'].some(s=>c.path.endsWith(s))).map(c=>c.path.split('/').at(-1)),['grants','publish']);
 checks.push('real Vue import → automatic compatibility → terminal trial refresh → selected scope → publish');
 await begin('adapter');await page.getByRole('radio',{name:'GitHub 链接'}).check();await page.getByLabel('技能文件夹链接').fill('https://github.com/org/repo/tree/v1/skills/example');await inspect();
 assert.deepEqual(calls.find(c=>c.path.endsWith('/import-github')).body,{repository:'org/repo',ref:'v1',directory:'skills/example'});
 await expect(page.getByRole('heading',{name:'内容已导入，暂不能直接启用'})).toBeVisible();await expect(next()).toBeDisabled();assert.equal(calls.some(c=>c.path.endsWith('/bind-adapter')),false);
 await page.screenshot({path:path.join(output,'04-needs-adapter.png')});checks.push('GitHub link parsed; unsupported package never auto-bound or published');
 await begin('adapter');await page.getByRole('radio',{name:'ZIP 技能包'}).check();await page.locator('input[type=file]').setInputFiles({name:'fixture.zip',mimeType:'application/zip',buffer:Buffer.from('UI upload fixture; not a package inspection test')});await inspect();assert.equal(calls.filter(c=>c.path.endsWith('/import-zip')).length,1);await expect(next()).toBeDisabled();checks.push('ZIP selection submits existing multipart endpoint and retains adaptation gate');
 await begin('check-fail');await inspect();await expect(page.getByRole('alert')).toContainText('无需重复导入');mode='ready';await page.getByRole('button',{name:'重新检查',exact:true}).click();await expect(page.getByRole('button',{name:'重新检查',exact:true})).toHaveCount(0);assert.equal(calls.filter(c=>c.path.endsWith('/register-official')).length,1);checks.push('failed compatibility check retries without reimport');
 for(const scenario of ['trial-fail','stale-run']){await begin(scenario);await inspect();await trial();await expect(page.locator('.skill-run-panel')).toBeVisible();await expect(next()).toBeDisabled();assert.equal(calls.some(c=>c.path.endsWith('/publish')),false)}
 checks.push('failed trial and wrong-version success cannot activate');
 for(const scenario of ['grant-fail','concurrent','publish-fail']){
  await begin(scenario);await inspect();await trial();await expect(next()).toBeEnabled();await next().click();await finish().click();await expect(page.getByRole('alert')).toBeVisible();
  assert.equal(skill.skill.enabled,false);assert.equal(calls.filter(c=>c.path.endsWith('/publish')).length,scenario==='publish-fail'?1:0);
 }
 checks.push('grant failure / concurrent scope change stop publication; publish failure does not claim success or retry');
 for(const scope of ['intranet_only','configured_models']){
  await begin('instruction');await inspect();await expect(next()).toBeEnabled();
  await expect(page.getByRole('button',{name:'开始试运行',exact:true})).toHaveCount(0);
  await next().click();await expect(page.getByRole('radio',{name:'仅内网模型',exact:true})).toBeChecked();
  if(scope==='configured_models')await page.getByRole('radio',{name:'允许使用账号已获准的配置模型（可能包含云端）',exact:true}).check();
  await page.getByRole('checkbox',{name:'销售部'}).check();
  if(scope==='intranet_only')await page.screenshot({path:path.join(output,'06-instruction-scope.png')});
  await finish().click();await expect(page.getByRole('button',{name:'完成',exact:true})).toBeVisible();
  assert.equal(calls.some(c=>c.path.endsWith('/trial')),false);assert.equal(calls.find(c=>c.path.endsWith('/publish')).body.modelUseScope,scope);
 }
 checks.push('instruction installation skips Office trial and publishes explicit default-intranet or opted-in configured-model scope');
 for(const scenario of ['instruction-no-policy','instruction-unsupported']){
  await begin(scenario);await inspect();await expect(next()).toBeDisabled();
  await expect(page.getByRole('button',{name:'开始试运行',exact:true})).toHaveCount(0);
  assert.equal(calls.some(c=>c.path.endsWith('/publish')||c.path.endsWith('/trial')),false);
 }
 checks.push('instruction missing publication policy or unsupported dependencies cannot activate');
 await begin('instruction-update');await inspect();await expect(next()).toBeEnabled();await next().click();
 await expect(page.getByRole('radio',{name:'允许使用账号已获准的配置模型（可能包含云端）',exact:true})).toBeChecked();
 await page.getByRole('button',{name:'按现有范围发布新版本'}).click();await expect(page.getByRole('button',{name:'完成',exact:true})).toBeVisible();
 assert.equal(calls.some(c=>c.path.endsWith('/grants')||c.path.endsWith('/trial')),false);
 checks.push('instruction update preserves grants and requires model scope confirmation without a fabricated Office trial');
 await page.getByRole('button',{name:'完成',exact:true}).click();await page.getByRole('button',{name:'团队写作',exact:true}).click();
 await page.getByRole('button',{name:'停用技能',exact:true}).click();await expect(page.getByText('技能已停用。',{exact:true})).toBeVisible();
 assert.equal(skill.skill.enabled,false);assert.equal(calls.filter(c=>c.path.endsWith('/disable')).length,1);
 checks.push('instruction disable uses the existing revision-checked endpoint and preserves installed content');
 await begin('instruction-update');await inspect();
 await page.evaluate(()=>{window.fixtureAuth.accessContext.capabilities=window.fixtureAuth.accessContext.capabilities.filter(c=>c!=='network.egress_grant.manage')});
 await expect(next()).toBeEnabled();await next().click();await expect(page.getByRole('button',{name:'按现有范围发布新版本'})).toBeDisabled();
 await page.getByRole('radio',{name:'仅内网模型',exact:true}).check();await expect(page.getByRole('button',{name:'按现有范围发布新版本'})).toBeEnabled();
 checks.push('administrator without egress authority can explicitly narrow an existing configured-model scope to intranet');
 await begin('instruction');await inspect();await next().click();
 await page.evaluate(()=>{window.fixtureAuth.accessContext.capabilities=window.fixtureAuth.accessContext.capabilities.filter(c=>c!=='network.egress_grant.manage')});
 await expect(page.getByRole('radio',{name:'允许使用账号已获准的配置模型（可能包含云端）',exact:true})).toBeDisabled();
 checks.push('configured-model option requires the existing egress-grant management capability');
 await begin('enabled');await inspect();await trial();await expect(next()).toBeEnabled();await next().click();await expect(page.getByRole('button',{name:'加入授权列表'})).toHaveCount(0);await page.getByRole('button',{name:'按现有范围发布新版本'}).click();await expect(page.getByRole('button',{name:'完成',exact:true})).toBeVisible();assert.equal(calls.some(c=>c.path.endsWith('/grants')),false);checks.push('updating enabled skill preserves its live grants');
 await begin();holdImport=true;await page.getByRole('button',{name:'识别并检查'}).click();await expect.poll(()=>Boolean(releaseImport)).toBe(true);await page.evaluate(()=>{window.fixtureAuth.user=null});releaseImport();holdImport=false;await expect(page.getByRole('dialog')).toHaveCount(0);await page.waitForTimeout(150);assert.equal(calls.some(c=>c.path.endsWith('/check')),false);checks.push('identity change stops post-import scheduling');
 await begin();await page.setViewportSize({width:1366,height:900});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);await page.screenshot({path:path.join(output,'05-desktop.png')});
 assert.deepEqual(errors,[]);assert.deepEqual(blocked,[]);
 writeFileSync(path.join(output,'checks.json'),JSON.stringify({checks,errors,blocked,realServices:false},null,2));console.log(JSON.stringify({output,checks},null,2));
}finally{await browser?.close();await server.close()}
