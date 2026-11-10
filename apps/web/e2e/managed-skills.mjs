// Actual Vue surfaces with isolated API fixtures. Does not access live accounts or documents.
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium, expect } from '@playwright/test';
import { createServer } from 'vite';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = process.argv[2] ?? path.join(root, '.audit/managed-skills');
const pin = { skill_id: 'minutes', revision: 1, skill_version: '1.0.0', content_hash: 'a'.repeat(64) };
const available = { skillPin: pin, displayName: '会议纪要', safeDescription: '根据本次会议材料整理决议与行动项', adapterKind: 'meeting_minutes', available: true, reasonCodes: [] };
const reportSkill = { ...available, displayName:'报告生成', adapterKind:'verified_report', skillPin:{...pin,skill_id:'verified-report'} };
const analysisRef = {artifact_id:'analysis-1',artifact_schema_version:'analysis-output-envelope.v2',revision:3,artifact_hash:'d'.repeat(64)};
let analyses = [{analysis_output_ref:analysisRef,metric_ids:['合成销量'],dimension_ids:[],outcome:'deliverable',limitation_codes:[],data_as_of:null,produced_at:'2026-10-22T00:00:00Z'}];
const version = { skill_pin: pin, display_name: available.displayName, description: available.safeDescription,
  adapter_kind: 'meeting_minutes', origin: 'dsh_official', sdk_version: '0.6', runtime_version: 'test', resource_hashes: {},
  inspection: { name: 'meeting-minutes', license: 'Apache-2.0', source_repository: null, source_commit: null, files: [] }, created_at: '2026-10-22T00:00:00Z' };
const state = { skill_id: 'minutes', version_revision: 1, status: 'draft', compatibility: 'unchecked', reason_codes: [], trial_run_id: null, revision: 1 };
const catalog = { skill: { skill_id: 'minutes', active_revision: null, enabled: false, revision: 1, updated_at: '2026-10-22T00:00:00Z' }, versions: [{ version, state }], grants: [] };
let run = { run_id: 'run-1', session_id: 'session-1', actor_id: 'review-user', skill_pin: pin, mode: 'trial', status: 'queued', attempt: 1, trace_id: 'trace-1', artifacts: [], error_code: null, revision: 1, created_at: '2026-10-22T00:00:00Z', updated_at: '2026-10-22T00:00:00Z' };
const artifact = { artifact_id: 'artifact-1', filename: '合成会议纪要.docx', media_type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', size_bytes: 1024, sha256: 'b'.repeat(64), verified_content_hash: 'c'.repeat(64) };
const user = { user_id: 'review-user', username: 'review', display_name: '技能管理员', role: 'admin', status: 'ACTIVE', is_active: true };
const access = { user_id: user.user_id, status: 'ACTIVE', roles: [], capabilities: ['system.runtime.read','system.platform.manage','authorization.grant.manage','identity.user.read','identity.department.read','authorization.role.read'], authorization_revision: 1 };
const writes = [], artifactReads = [], checks = [], errors = [];
let denyRun = false;
let conversionFailure = false;
const entry = `
import { createApp, h, ref } from 'vue'; import { createPinia } from 'pinia';
import ManagedSkillsPage from '/src/views/ManagedSkillsPage.vue';
import DialogueComposer from '/src/components/dialogue/DialogueComposer.vue';
import SkillRunPanel from '/src/components/dialogue/SkillRunPanel.vue';
import { useAuthStore } from '/src/stores/auth.ts';
import '/src/styles/tokens.css'; import '/src/styles/themes.css'; import '/src/modules/console/styles/console.css';
const pinia = createPinia(); const auth = useAuthStore(pinia); auth.user = ${JSON.stringify(user)}; auth.accessContext = ${JSON.stringify(access)}; auth.initialized = true;
const mode = ref('admin'), draft = ref(''), selected = ref(null), selectedAnalysis = ref(null), items = ref([${JSON.stringify(available)}]), failure = ref(''), busy = ref(false);
const submissions = []; window.review = { auth, submissions, setMode: v => mode.value=v, setEntries: v => items.value=v, setError: v => failure.value=v, setBusy: v => busy.value=v };
createApp({setup: () => () => h('main', { style:'max-width:1400px;margin:40px auto;padding:0 24px;font-family:system-ui;color:var(--c-text)' }, mode.value === 'admin' ? [h(ManagedSkillsPage)] : mode.value === 'run' ? [h(SkillRunPanel,{runId:'run-1',sessionId:'session-1'})] : [h('h1','智能对话 · 技能交互验证'),h(DialogueComposer,{
  modelValue:draft.value, 'onUpdate:modelValue':v=>draft.value=v, skillsEnabled:true, managedSkills:items.value, selectedSkill:selected.value,
  selectedAnalysis:selectedAnalysis.value, onSelectAnalysis:v=>selectedAnalysis.value=v,
  skills:[{skillId:'knowledge.answer-policy',displayName:'知识问答',safeDescription:'填写提问示例',prompt:'请根据知识库回答：',available:true,reasonCode:null}],
  skillsError:failure.value, busy:busy.value, queueEnabled:true, onSelectSkill:v=>selected.value=v,
  onSendMessage:p=>{submissions.push(p);selected.value=null;selectedAnalysis.value=null;}, onQueueMessage:p=>submissions.push({queued:p})
})])}).use(pinia).mount('#app');`;
const server = await createServer({ root, mode: 'test', cacheDir: path.join(output, 'vite-cache'), server: { host:'127.0.0.1', port:0, open:false }, plugins:[{
  name:'skills-review', resolveId(id){if(id==='virtual:skills-review')return '\0skills-review';}, load(id){if(id==='\0skills-review')return entry;},
  configureServer(vite){vite.middlewares.use(async(req,res,next)=>{if(req.url?.split('?')[0]!=='/skills-review')return next();res.setHeader('Content-Type','text/html');res.end(await vite.transformIndexHtml(req.url,'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>企业技能隔离验证</title><body><div id="app"></div><script type="module" src="/@id/virtual:skills-review"></script></body></html>'));});}
}] });
let browser;
try {
  await server.listen(); const origin='http://127.0.0.1:'+server.httpServer.address().port;
  browser=await chromium.launch({headless:true,...(existsSync('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')?{executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'}:{})});
  const page=await browser.newPage({viewport:{width:1440,height:1000},reducedMotion:'reduce'});
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*', async route=>{
    const url=new URL(route.request().url()); if(url.origin!==origin)return route.abort(); if(!url.pathname.startsWith('/api/'))return route.continue();
    const method=route.request().method(), body=route.request().postDataJSON();
    if(method!=='GET')writes.push({path:url.pathname,method,body});
    const reply=(json,status=200)=>route.fulfill({json,status});
    if(url.pathname==='/api/admin/managed-skills')return reply({contractVersion:'managed-skills.v1',entries:[catalog]});
    if(url.pathname==='/api/admin/managed-skills/minutes')return reply(catalog);
    if(url.pathname==='/api/admin/managed-skills/runs')return reply({entries:state.trial_run_id?[run]:[]});
    if(url.pathname==='/api/admin/managed-skills/check'){state.compatibility='ready';state.revision++;return reply(state);}
    if(url.pathname==='/api/admin/managed-skills/trial'){state.trial_run_id=run.run_id;return reply(run);}
    if(url.pathname==='/api/admin/managed-skills/publish'){catalog.skill.enabled=true;catalog.skill.active_revision=1;state.status='published';return reply(catalog.skill);}
    if(url.pathname==='/api/admin/managed-skills/minutes/grants'){catalog.grants=body.subjects.map((s,i)=>({grant_id:String(i),subject_id:s.subjectId,subject_type:s.subjectType,active:s.active,valid_until:s.validUntil,valid_from:null}));return reply(catalog.skill);}
    if(url.pathname==='/api/admin/managed-skills/import-github')return reply(version);
    if(url.pathname==='/api/admin/users')return reply({items:[user],total:1,page:1,page_size:50});
    if(url.pathname==='/api/reports/analysis-outputs')return reply({items:analyses});
    if(url.pathname==='/api/sessions')return reply([{session_id:'session-1',session_type:'dialogue',title:'合成会议资料',message_revision:0,created_at:'2026-10-22T00:00:00Z',updated_at:'2026-10-22T00:00:00Z'}]);
    if(url.pathname.includes('/attachments'))return reply([]);
    if(url.pathname==='/api/chat/managed-skills/runs/run-1')return denyRun?reply({detail:{code:'permission_denied'}},403):reply(run);
    if(url.pathname==='/api/chat/managed-skills/runs/run-1/cancel'){run={...run,status:'cancelled'};return reply(run);}
    if(url.pathname.includes('/artifacts/')){
      artifactReads.push(url.pathname+url.search);
      const output=url.searchParams.get('output');
      if(output&&conversionFailure)return reply({detail:{code:'office_conversion_unavailable'}},503);
      return route.fulfill({body:'isolated download fixture',headers:{'Content-Type':output==='pdf'?'application/pdf':output==='png'?'image/png':artifact.media_type,'Content-Disposition':`attachment; filename="test.docx"`}});
    }
    return reply({detail:'Isolated test: unmocked API'},503);
  });
  mkdirSync(output,{recursive:true}); await page.goto(origin+'/skills-review');
  await page.getByRole('button',{name:'查看 会议纪要',exact:true}).click();
  const drawer=page.getByRole('dialog');
  await expect(drawer.getByRole('button',{name:'发布此版本'})).toBeDisabled();
  await expect(drawer.getByRole('button',{name:'开始试运行'})).toBeDisabled();
  await drawer.getByRole('button',{name:'检查兼容性'}).click();
  await expect(drawer.getByRole('button',{name:'开始试运行'})).toBeEnabled();
  await drawer.getByRole('button',{name:'开始试运行'}).click();
  await expect(drawer.getByText('等待执行',{exact:true})).toBeVisible();
  await expect(drawer.getByRole('button',{name:'发布此版本'})).toBeDisabled();
  run={...run,status:'verifying'};
  await expect(drawer.getByText('验证结果',{exact:true})).toBeVisible({timeout:6000});
  await expect(drawer.getByRole('button',{name:/下载/})).toHaveCount(0);
  run={...run,status:'succeeded',artifacts:[artifact]};
  await expect(drawer.getByRole('button',{name:'发布此版本'})).toBeEnabled({timeout:6000});
  await drawer.getByRole('button',{name:'发布此版本'}).click();
  await expect(drawer.getByRole('button',{name:'停用技能'})).toBeVisible(); checks.push('checks and verified trial gate publication');
  await drawer.getByRole('button',{name:'开放范围',exact:true}).click();
  await expect(drawer.getByText('尚未授权。发布不会自动向全体员工开放。')).toBeVisible();
  await drawer.getByRole('combobox',{name:'选择授权对象'}).click(); await page.getByRole('option',{name:'技能管理员 · @review'}).click();
  await drawer.getByRole('button',{name:'加入授权列表'}).click(); await drawer.getByRole('button',{name:'保存开放范围'}).click();
  await expect(drawer.getByText('技能使用授权已更新。')).toHaveCount(0); // Success lives in the catalog, behind the drawer.
  await expect.poll(()=>writes.find(w=>w.path.endsWith('/grants'))?.body.subjects.length).toBe(1);
  await expect(drawer.getByRole('button',{name:'保存开放范围'})).toBeEnabled();
  checks.push('explicit per-person grant without implicit all-staff grant');
  await page.screenshot({path:path.join(output,'admin-grants-desktop.png'),fullPage:true});
  await page.keyboard.press('Escape');
  await expect(drawer).toHaveCount(0);
  await page.getByRole('button',{name:'导入或登记'}).click();
  await page.getByRole('combobox',{name:'接入方式'}).click();await page.getByRole('option',{name:'GitHub 技能目录'}).click();
  await page.getByLabel('公开仓库').fill('sample/skills'); await page.getByLabel('分支、标签或 Commit').fill('main'); await page.getByLabel('技能目录').fill('skills/minutes');
  await page.getByRole('button',{name:'导入并检查内容',exact:true}).click();
  await expect.poll(()=>writes.find(w=>w.path.endsWith('/import-github'))?.body).toEqual({repository:'sample/skills',ref:'main',directory:'skills/minutes'});checks.push('GitHub selected directory is transmitted unchanged');
  await expect(drawer.getByRole('button',{name:'检查兼容性'})).toBeEnabled();
  await drawer.getByRole('button',{name:'关闭技能详情'}).click();
  version.adapter_kind='verified_report';
  await page.getByRole('button',{name:'查看 会议纪要',exact:true}).click();
  await expect(drawer.getByRole('combobox',{name:'已验证的历史分析'})).toBeEnabled();
  await expect(drawer.getByRole('button',{name:'开始试运行'})).toBeDisabled();
  await drawer.getByRole('combobox',{name:'已验证的历史分析'}).click();await page.getByRole('option',{name:/合成销量/}).click();
  await drawer.getByRole('button',{name:'开始试运行'}).click();
  await expect.poll(()=>writes.filter(w=>w.path.endsWith('/trial')).at(-1)?.body.requestedAnalysisOutputRef).toEqual(analysisRef);
  checks.push('report trial requires an explicitly selected authorized full analysis reference');
  await page.setViewportSize({width:390,height:844});
  await page.screenshot({path:path.join(output,'admin-mobile.png'),fullPage:true});
  const overflow = await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth,nodes:[...document.querySelectorAll('body *')].filter(e=>e.getBoundingClientRect().right>innerWidth+1&&getComputedStyle(e).position!=='fixed').slice(0,40).map(e=>({tag:e.tagName,cls:e.className,width:e.getBoundingClientRect().width})),containers:[...document.querySelectorAll('body,main,.managed-skills-page,.catalog,.table-scroll')].map(e=>({tag:e.tagName,cls:e.className,width:e.getBoundingClientRect().width,scroll:e.scrollWidth,overflow:getComputedStyle(e).overflow}))}));
  assert(overflow.scroll<=overflow.width+1,JSON.stringify(overflow));
  await page.evaluate(()=>window.review.setMode('composer'));await page.setViewportSize({width:1100,height:850});
  const input=page.locator('.composer-input');
  await input.fill('/'); await expect(page.getByRole('option')).toHaveCount(2);
  await input.dispatchEvent('keydown',{key:'Enter',isComposing:true}); await expect(page.getByRole('region',{name:'本次任务技能'})).toHaveCount(0);
  await input.press('Enter'); await expect(page.getByRole('region',{name:'本次任务技能'})).toBeVisible();
  await page.getByLabel('文件标题').fill('合成项目会议');await input.fill('请整理本次会议资料');
  await page.screenshot({path:path.join(output,'composer-selected.png'),fullPage:true});
  await page.evaluate(()=>window.review.setBusy(true)); await expect(page.locator('.send-btn')).toBeDisabled();
  await page.evaluate(()=>window.review.setBusy(false)); await input.press('Enter');
  assert.deepEqual(await page.evaluate(()=>window.review.submissions[0].skillSelection),{pin,output_format:'docx',title:'合成项目会议'});
  await expect(page.getByRole('region',{name:'本次任务技能'})).toHaveCount(0);
  await input.fill('下一条普通提问');await input.press('Enter');assert.equal(await page.evaluate(()=>window.review.submissions[1].skillSelection),undefined);
  checks.push('IME, keyboard selection, exact pin, title, no queue conversion and one-turn clearing');
  await input.fill('/');await input.press('Enter');await page.getByRole('button',{name:'移除所选技能'}).click();await expect(page.getByRole('region',{name:'本次任务技能'})).toHaveCount(0);
  await input.fill('https://example.test/path');await expect(page.getByRole('listbox',{name:'技能列表'})).toHaveCount(0);
  await input.fill('/知识');await input.press('Enter');await expect(input).toHaveValue('请根据知识库回答：');
  await page.evaluate(()=>window.review.setEntries([]));await input.fill('/会议');await expect(page.getByText('没有匹配的技能',{exact:true})).toBeVisible();
  await page.evaluate(()=>window.review.setError('目录读取失败，请重试'));await input.fill('/知识');await expect(page.getByRole('option')).toHaveCount(1);await input.press('Enter');await expect(input).toHaveValue('请根据知识库回答：');
  checks.push('remove tag, URL slash, ordinary shortcuts and partial catalog failure');
  await page.evaluate(skill=>{window.review.setError('');window.review.setEntries([skill]);},reportSkill);
  await input.fill('/报告');await input.press('Enter');await input.fill('将已验证的合成分析整理为报告');
  await expect(page.locator('.send-btn')).toBeDisabled();
  await page.getByRole('combobox',{name:'已验证的历史分析'}).click();await page.getByRole('option',{name:/合成销量/}).click();
  await expect(page.locator('.send-btn')).toBeEnabled();await input.press('Enter');
  assert.deepEqual(await page.evaluate(()=>window.review.submissions.at(-1).requestedAnalysisOutputRef),analysisRef);
  assert.equal(await page.evaluate(()=>window.review.submissions.at(-1).skillSelection.pin.skill_id),'verified-report');
  analyses=[];await input.fill('/报告');await input.press('Enter');await input.fill('没有授权分析时不能提交');
  await expect(page.getByText('暂无当前账号可访问的历史分析，请先在智能对话中完成分析。')).toBeVisible();
  await expect(page.locator('.send-btn')).toBeDisabled();
  checks.push('employee report requires current authorized analysis and binds full ref only to selected task');
  run={...run,status:'queued',artifacts:[]};await page.evaluate(()=>window.review.setMode('run'));
  await page.getByRole('button',{name:'取消任务',exact:true}).click();await expect(page.getByText('已取消',{exact:true})).toBeVisible();
  run={...run,status:'succeeded',artifacts:[artifact]};await page.getByRole('button',{name:'刷新技能任务'}).click();
  const downloadEvent=page.waitForEvent('download');await page.getByRole('button',{name:`下载 ${artifact.filename}`}).click();await downloadEvent;
  const pdfDownload=page.waitForEvent('download');await page.getByRole('button',{name:`导出 PDF ${artifact.filename}`}).click();assert.equal((await pdfDownload).suggestedFilename(),'合成会议纪要.pdf');
  const pngDownload=page.waitForEvent('download');await page.getByRole('button',{name:`下载首页预览 PNG ${artifact.filename}`}).click();assert.equal((await pngDownload).suggestedFilename(),'合成会议纪要-首页.png');
  assert(artifactReads.some(url=>url.endsWith('sessionId=session-1&output=pdf')));assert(artifactReads.some(url=>url.endsWith('sessionId=session-1&output=png')));
  conversionFailure=true;await page.getByRole('button',{name:`下载首页预览 PNG ${artifact.filename}`}).click();await expect(page.getByText('首页预览生成失败，请重试。',{exact:false})).toBeVisible();
  run={...run,artifacts:[{...artifact,filename:'合成表格.xlsx'}]};await page.getByRole('button',{name:'刷新技能任务'}).click();await expect(page.getByRole('button',{name:/导出 PDF/})).toHaveCount(0);await expect(page.getByRole('button',{name:'下载首页预览 PNG 合成表格.xlsx'})).toBeVisible();
  checks.push('on-demand PDF and first-page PNG use owner downloads, exclude XLSX PDF, and report conversion failure');
  denyRun=true;await page.getByRole('button',{name:'刷新技能任务'}).click();await expect(page.getByRole('button',{name:`下载 ${artifact.filename}`})).toHaveCount(0);
  checks.push('actual cancellation and download owner failure clears stale artifacts');
  assert.deepEqual(errors,[]);writeFileSync(path.join(output,'result.json'),JSON.stringify({checks,writes,artifactReads,errors},null,2));console.log(JSON.stringify({checks,output,errors}));
} finally { await browser?.close();await server.close(); }
