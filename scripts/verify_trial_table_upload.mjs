/** Real admin page, local synthetic files and intercepted APIs only. No shared services or models. */
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, writeFileSync, readFileSync } from 'node:fs';
import { createServer as socketServer } from 'node:net';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { chromium, expect } from '../apps/web/node_modules/@playwright/test/index.mjs';
import { createServer } from '../apps/web/node_modules/vite/dist/node/index.js';
import { zipSync, strToU8 } from '../apps/web/node_modules/fflate/esm/index.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = path.join(root, 'artifacts', `trial-table-upload-${Date.now()}`);
const pin = { skill_id:'office.table-processing',revision:1,skill_version:'test',content_hash:'a'.repeat(64) };
const skill = {skill:{skill_id:pin.skill_id,active_revision:null,enabled:false,revision:1,updated_at:'2026-10-25T00:00:00Z'},grants:[],versions:[{
 version:{skill_pin:pin,display_name:'处理表格',description:'按确认的范围合并表格、补列或对账。',adapter_kind:'table_processing',origin:'dsh_official',inspection:{license:null,files:[]}},
 state:{compatibility:'ready',status:'draft',reason_codes:[],trial_run_id:null,revision:1}
}]};
const sessions = ['session-one','session-two'].map((id,i)=>({session_id:id,session_type:'dialogue',title:'合成试运行 '+(i+1),created_at:'2026-10-25T00:00:00Z',message_revision:0,network_binding:{session_id:id,revision:7}}));
const entry = `
import {createApp} from 'vue'; import {createPinia} from 'pinia';
import ManagedSkillsPage from '/src/views/ManagedSkillsPage.vue';
import {useAuthStore} from '/src/stores/auth';
import {inspectWorkbook} from '/src/utils/workbookStructure';
import '/src/styles/tokens.css'; import '/src/styles/themes.css';
const app=createApp(ManagedSkillsPage); app.use(createPinia());
const auth=useAuthStore(); auth.user={user_id:'fixture-admin',status:'ACTIVE'};
auth.accessContext={user_id:'fixture-admin',status:'ACTIVE',capabilities:['system.platform.manage','system.runtime.read']};
window.inspectWorkbook=inspectWorkbook; window.fixtureAuth=auth; app.mount('#app');`;
const server = await createServer({root:path.join(root,'apps/web'),cacheDir:path.join(root,`apps/web/node_modules/.vite-fixtures/trial-upload-${process.pid}`),
 server:{host:'127.0.0.1',port:0,strictPort:true,open:false},plugins:[{name:'trial-upload-fixture',
 resolveId(id){if(id==='virtual:trial-upload')return '\0trial-upload';},load(id){if(id==='\0trial-upload')return entry;},
 configureServer(vite){vite.middlewares.use('/__trial-upload',async(_req,res)=>{
 res.setHeader('Content-Type','text/html');res.end(await vite.transformIndexHtml('/__trial-upload','<!doctype html><html lang="zh-CN"><head><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{margin:0;padding:30px;background:var(--app-canvas);font-family:var(--font-body),sans-serif;color:var(--c-text)}*{box-sizing:border-box}</style></head><body><div id="app"></div><script type="module" src="/@id/virtual:trial-upload"></script></body></html>'));});}
 }]});
function xlsx({multiple=false,hidden=false,merged=false,formula=false,shared=false}={}) {
 const rows=`<row r="1"><c r="A1" t="${shared?'s':'inlineStr'}">${shared?'<v>0</v>':'<is><t>订单号</t></is>'}</c><c r="B1" t="inlineStr"><is><t>数量</t></is></c></row><row r="2"${hidden?' hidden="1"':''}><c r="A2" t="inlineStr"><is><t>TEST001</t></is></c><c r="B2">${formula?'<f>1+1</f>':''}<v>0</v></c></row><row r="3"><c r="A3" t="inlineStr"><is><t>TEST002</t></is></c><c r="B3"><v>20</v></c></row>`;
 const files={
 'xl/workbook.xml':`<workbook xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Data" r:id="rId1"/>${multiple?'<sheet name="Other" r:id="rId2"/>':''}</sheets></workbook>`,
 'xl/_rels/workbook.xml.rels':`<Relationships><Relationship Id="rId1" Target="/xl/worksheets/sheet1.xml"/>${multiple?'<Relationship Id="rId2" Target="worksheets/sheet2.xml"/>':''}</Relationships>`,
 'xl/worksheets/sheet1.xml':`<worksheet><dimension ref="A1:Z9999"/><sheetData>${rows}</sheetData>${merged?'<mergeCells><mergeCell ref="A1:B1"/></mergeCells>':''}</worksheet>`,
 };
 if(multiple)files['xl/worksheets/sheet2.xml']=files['xl/worksheets/sheet1.xml'];
 if(shared)files['xl/sharedStrings.xml']='<sst><si><t>订单号</t></si></sst>';
 return Buffer.from(zipSync(Object.fromEntries(Object.entries(files).map(([key,value])=>[key,strToU8(value)]))));
}
let browser;
const checks=[], errors=[], blocked=[], requests=[], submissions=[];
let mode='original_job_v1', attachments=[], sequence=0, slow=false, denied=false, resultRuns=[];
const reviews=[], proposals=[];
try {
 const reservation=socketServer();await new Promise(resolve=>reservation.listen(0,'127.0.0.1',resolve));const port=reservation.address().port;
 await new Promise(resolve=>reservation.close(resolve));await server.listen(port);const origin=`http://127.0.0.1:${port}`;
 const executablePath=[chromium.executablePath(),'C:/Program Files/Google/Chrome/Application/chrome.exe','C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].find(existsSync);
 browser=await chromium.launch({headless:true,...(executablePath?{executablePath}:{})});
 const context=await browser.newContext({viewport:{width:1360,height:1000}});
 await context.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),p=url.pathname;
  if(url.origin!==origin){blocked.push(req.url());return route.abort();}
  if(!p.startsWith('/api/'))return route.continue();
  requests.push({path:p,method:req.method()});
  const json=(body,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(body)});
  if(p==='/api/admin/managed-skills')return json({entries:[skill]});
  if(p==='/api/admin/managed-skills/runs')return json({entries:resultRuns});
  if(p==='/api/admin/managed-skills/office.table-processing')return json(skill);
  if(p==='/api/sessions')return json(sessions);
  if(p==='/api/admin/managed-skills/prepare-workbook') {
   const body=req.postDataJSON();proposals.push(body);
   const inputs=body.selections.map((item,index)=>({...item,role:index?'source':'baseline'}));
   return json({schema_version:'office-workbook-plan-proposal.v1',proposal_id:'b'.repeat(64),revision:1,skill_pin:pin,session_id:body.sessionId,
    plan:{schema_version:'office-workbook-plan.v1',operation:'enrich',write_mode:'fill_empty',output_mode:'new_values',normalization:'none',inputs,
     keys:[{source_id:inputs[1].source_id,baseline_column:'订单号',source_column:'订单号'}],
     columns:['承运商','发货日期'].map(name=>({source_id:inputs[1].source_id,source_column:name,output_column:name}))},missing_slots:[],clarifications:[]});
  }
  if(p==='/api/admin/managed-skills/review-trial') {
   const body=req.postDataJSON();reviews.push(body);
   skill.versions[0].state.trial_reviews=[{...body,case_kind:'enrich:new_values',decision:body.decision,reviewer_id:'fixture-admin'}];
   return json(skill.versions[0].state);
  }
  if(p==='/api/chat/managed-skills/runs/fixture-result')return json(resultRuns[0]);
  if(p==='/api/chat/managed-skills/runs/fixture-result/artifacts/result')return route.fulfill({status:200,
   contentType:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',body:readFileSync(path.join(root,'artifacts/office-acceptance-20261026/expected-result.xlsx'))});
  if(p==='/api/chat/attachments/capability')return json({mode,allow_csv:true});
  if(p==='/api/chat/attachments'&&req.method()==='GET')return json(attachments.filter(a=>a.session===url.searchParams.get('session_id')));
  const job=(ref,pending=false)=>({schema_version:'chat-attachment-job.v1',job_id:ref,session_id:'session-one',status:slow||pending?'processing':'ready',stage:'parsing',attachment_ref:slow||pending?null:ref,error_code:null});
  if(['/api/chat/attachments','/api/chat/attachments/originals','/api/chat/attachments/jobs'].includes(p)&&req.method()==='POST') {
   if(denied)return json({detail:{message:'当前账号无附件解析权限'}},403);
   const filename=/filename="([^"]+)"/.exec(req.postData()??'')?.[1]??'test.xlsx';
   const file={attachment_ref:'file-'+(++sequence),file_name:filename,size_bytes:100,content_type:'application/octet-stream',source_type:'document',content_truncated:false,created_at:'2026-10-25T00:00:00Z',session:'session-one'};
   attachments.push(file);
   if(p.endsWith('/originals'))return json({...file,schema_version:'chat-attachment-original.v1',status:'uploaded',session_id:'session-one'});
   return json(p.endsWith('/jobs')?job(file.attachment_ref,true):file);
  }
  if(/^\/api\/chat\/attachments\/originals\/file-\d+\/jobs$/.test(p)) {
   assert.equal(req.postDataJSON().expected_network_binding_revision,7);return json(job(p.split('/')[5],true));
  }
  if(/^\/api\/chat\/attachments\/jobs\/file-\d+$/.test(p))return json(job(p.split('/').at(-1)));
  if(p==='/api/admin/managed-skills/trial') {submissions.push(req.postDataJSON());return json({detail:{message:'合成接口已记录请求；本检查不执行办公任务。'}},409);}
  blocked.push(req.url());return route.abort();
 });
 const page=await context.newPage();page.on('pageerror',error=>errors.push(error.message));
 async function open() {
  await page.goto(origin+'/__trial-upload');await page.getByRole('button',{name:'处理表格',exact:true}).click();
  await expect(page.getByLabel('上传试运行表格')).toBeEnabled();
  await expect(page.getByRole('button',{name:'确认以上范围与对应关系'})).toBeDisabled();
  await page.getByRole('combobox',{name:'表格处理操作'}).click();
  await page.getByRole('option',{name:'把同类表接在一起',exact:true}).click();
 }
 const files=[{name:'synthetic-A.xlsx',mimeType:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',buffer:xlsx({shared:true})},{name:'synthetic-B.xlsx',mimeType:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',buffer:xlsx()}];
 for(const nextMode of ['original_job_v1','async_job_v1','sync_v1']) {
  mode=nextMode;attachments=[];await open();
  const start=page.getByRole('button',{name:'开始试运行',exact:true});await expect(start).toBeDisabled();
  await page.getByLabel('上传试运行表格').setInputFiles(files);
  await expect(page.getByText('上传检查结束，请在下方核对并确认范围。')).toBeVisible();
  await expect(page.getByText('识别表头：订单号 · 数量')).toHaveCount(2);
  await expect(page.getByText(/待确认：表头第 1 行 · 数据第 2–3 行/)).toHaveCount(2);
  await expect(start).toBeDisabled();
  assert.equal(submissions.length,['original_job_v1','async_job_v1','sync_v1'].indexOf(nextMode));
  await page.getByRole('button',{name:'确认以上范围与对应关系'}).click();await expect(start).toBeEnabled();
  await page.locator('.selection details summary').first().click();
  await page.getByLabel('文件 1 数据末行',{exact:true}).fill('2');await expect(start).toBeDisabled();
  await page.getByRole('button',{name:'确认以上范围与对应关系'}).click();await start.click();
  await expect(page.getByText('状态已变化，请刷新后重试。')).toBeVisible();
  const body=submissions.at(-1);assert.equal(body.sessionId,'session-one');assert.equal(body.workbookPlan.inputs[0].last_row,2);
  assert.equal(body.workbookPlan.inputs[1].last_row,3);assert.deepEqual(body.outputFormats,['xlsx']);
  assert.deepEqual(body.workbookPlan.inputs.map(i=>i.source_id),body.attachmentRefs);assert.equal(body.workbookPlan.normalization,'none');
  checks.push(`${nextMode}: upload → actual XLSX recognition → explicit confirmation → edited range invalidation → existing trial request`);
 }
 // Browser DOMParser exercises real XLSX structures, not a mocked parser.
 for(const [options,warning] of [[{hidden:true},'隐藏'],[{merged:true},'合并'],[{formula:true},'公式']]) {
  const result=await page.evaluate(async bytes=>window.inspectWorkbook(new File([new Uint8Array(bytes)],'test.xlsx')),Array.from(xlsx(options)));
  assert.equal(result[0].range,null);assert.match(result[0].warning,new RegExp(warning));
 }
 checks.push('Hidden rows, merged headers and formulas require manual review; formatted empty extent ignored');
 const existingSample=path.join(root,'artifacts/skill-manual-examples-20261025/synthetic_orders_A.xlsx');
 if(existsSync(existingSample)) {
  const result=await page.evaluate(async bytes=>window.inspectWorkbook(new File([new Uint8Array(bytes)],'sample.xlsx')),Array.from(readFileSync(existingSample)));
  assert.deepEqual(result[0].headers,['订单号','客户','数量']);assert.deepEqual(result[0].range,{header:1,firstRow:2,lastRow:3,firstColumn:1,lastColumn:3});
  checks.push('Existing Openpyxl-generated sample XLSX correctly identifies Data, headers and A2:C3');
 }
 attachments=[];mode='original_job_v1';await open();
 await page.getByLabel('上传试运行表格').setInputFiles([files[0],{...files[1],buffer:xlsx({multiple:true})}]);
 await expect(page.getByText('上传检查结束，请在下方核对并确认范围。')).toBeVisible();
 await expect(page.getByRole('button',{name:'确认以上范围与对应关系'})).toBeDisabled();
 await page.getByRole('combobox',{name:'文件 2 选择工作表'}).click();await page.getByRole('option',{name:'Other',exact:true}).click();
 await expect(page.getByRole('button',{name:'确认以上范围与对应关系'})).toBeEnabled();
 checks.push('Multiple sheets require explicit selection, never silently choose all or first');
 mkdirSync(output,{recursive:true});await page.locator('.trial-upload').scrollIntoViewIfNeeded();
 await page.screenshot({path:path.join(output,'desktop-upload.png')});
 await page.locator('.workbook-plan').scrollIntoViewIfNeeded();await page.screenshot({path:path.join(output,'desktop-confirm.png')});
 await page.setViewportSize({width:390,height:844});
 assert.ok(await page.locator('.skill-drawer').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
 await page.screenshot({path:path.join(output,'mobile.png')});checks.push('390px drawer has no horizontal overflow');
 // Session changes must prevent stale local files from entering another request.
 await page.setViewportSize({width:1360,height:1000});attachments=[];slow=true;await open();
 await page.getByLabel('上传试运行表格').setInputFiles([files[0]]);
 await expect(page.getByText(/synthetic-A.xlsx：文件校验完成/)).toBeVisible();
 await page.getByRole('combobox',{name:'我的对话会话'}).click();await page.getByRole('option',{name:'合成试运行 2'}).click();
 slow=false;await expect(page.getByLabel('上传试运行表格')).toBeEnabled();
 await expect(page.locator('.selection details')).toHaveCount(0);await expect(page.getByRole('button',{name:'开始试运行',exact:true})).toBeDisabled();
 checks.push('Switching session aborts pending upload polling and clears selections');
 attachments=[];denied=true;await open();await page.getByLabel('上传试运行表格').setInputFiles([files[0]]);
 await expect(page.getByRole('alert')).toContainText('当前账号无附件解析权限');await expect(page.locator('.selection details')).toHaveCount(0);
 checks.push('Denied upload does not grant permissions, select files or enable trial');
 denied=false;mode='unknown_mode';await open();const before=requests.filter(r=>r.method==='POST').length;
 await page.getByLabel('上传试运行表格').setInputFiles([files[0]]);
 await expect(page.getByRole('alert')).toContainText('不支持的上传方式');
 assert.equal(requests.filter(r=>r.method==='POST').length,before);
 mode='original_job_v1';sessions[0].network_binding.session_id='wrong-session';await open();
 await page.getByLabel('上传试运行表格').setInputFiles([files[0]]);
 await expect(page.getByRole('alert')).toContainText('尚未配置服务模式');
 assert.equal(requests.filter(r=>r.method==='POST').length,before);
 checks.push('Unknown upload mode and mismatched session binding stop before upload without falling back');
 // Approved semantic preparation is mocked here only to test actual Vue request wiring.
 sessions[0].network_binding.session_id='session-one';mode='original_job_v1';attachments=[];await open();
 await page.getByLabel('上传试运行表格').setInputFiles(['sales','logistics'].map((name,index)=>({name:index?'物流表.xlsx':'销售表.xlsx',
  mimeType:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',buffer:readFileSync(path.join(root,`artifacts/office-acceptance-20261026/${name}.xlsx`))})));
 await expect(page.getByText('上传检查结束，请在下方核对并确认范围。')).toBeVisible();
 await page.getByLabel('2. 说明希望得到的结果').fill('按订单号把物流表的承运商和发货日期补到销售表，只填空白，保留4行和顺序。');
 await page.getByRole('button',{name:'从我的要求整理计划'}).click();
 await expect(page.getByText('候选计划已填入下方，请核对后确认；尚未执行文件处理。')).toBeVisible();
 await expect(page.getByRole('button',{name:'开始试运行',exact:true})).toBeDisabled();
 await page.getByRole('button',{name:'确认以上范围与对应关系'}).click();
 await page.getByRole('button',{name:'开始试运行',exact:true}).click();
 await expect(page.getByText('状态已变化，请刷新后重试。')).toBeVisible();
 assert.equal(proposals.length,1);assert.equal(submissions.at(-1).workbookProposalRef,'b'.repeat(64));
 assert.equal(submissions.at(-1).workbookPlan.operation,'enrich');assert.equal(submissions.at(-1).workbookPlan.write_mode,'fill_empty');
 checks.push('Natural-language proposal fills enrichment, waits for explicit confirmation, sends exact proposal identity with trial');
 await page.screenshot({path:path.join(output,'natural-language-plan.png')});
 const resultBytes=readFileSync(path.join(root,'artifacts/office-acceptance-20261026/expected-result.xlsx'));
 const artifact={artifact_id:'result',filename:'result.xlsx',media_type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',size_bytes:resultBytes.length,content_sha256:createHash('sha256').update(resultBytes).digest('hex')};
 resultRuns=[{schema_version:'managed-skill-run.v1',run_id:'fixture-result',actor_id:'fixture-admin',session_id:'session-one',skill_pin:pin,
  mode:'trial',status:'succeeded',attempt:1,created_at:'2026-10-26T04:00:00Z',trace_id:'fixture-trace',artifacts:[artifact],
  workbook_summary:{input_rows:7,output_rows:4,matched_count:3,changed_count:6,unresolved_count:1}}];
 skill.versions[0].state.trial_run_id='fixture-result';skill.versions[0].state.status='trial_succeeded';
 skill.versions[0].acceptanceRequired=true;skill.versions[0].requiredAcceptanceCases=['concat:new_values','enrich:new_values','reconcile:new_values','enrich:baseline_copy'];
 await page.reload();await page.getByRole('button',{name:'处理表格',exact:true}).click();
 await expect(page.getByRole('heading',{name:'管理员效果验收',exact:true})).toBeVisible();
 await expect(page.getByText('未解决问题 1 条（不代表行数）',{exact:false})).toBeVisible();
 const downloadPromise=page.waitForEvent('download');await page.getByRole('button',{name:'下载 result.xlsx',exact:true}).click();
 const download=await downloadPromise;assert.equal(download.suggestedFilename(),'result.xlsx');
 const downloaded=readFileSync(await download.path());assert.equal(createHash('sha256').update(downloaded).digest('hex'),artifact.content_sha256);
 await page.getByLabel('案例标识').fill('sales-logistics');await page.getByLabel('预期结果或不符合原因').fill('保留4行、3匹配、SO1004未匹配留空，修改6格。');
 const acceptance=page.getByRole('region',{name:'管理员效果验收'}), accept=page.getByRole('button',{name:'本次结果符合预期',exact:true});
 await expect(accept).toBeDisabled();
 const checkboxes=acceptance.getByRole('checkbox');assert.equal(await checkboxes.count(),4);
 for(let index=0;index<3;index++)await checkboxes.nth(index).check();await expect(accept).toBeDisabled();
 await checkboxes.nth(3).check();await expect(accept).toBeEnabled();await accept.click();
 await expect(page.getByText('本次效果验收已记录；是否可以发布仍取决于该版本的全部必验范围。')).toBeVisible();
 assert.equal(reviews.length,1);assert.equal(reviews[0].runId,'fixture-result');assert.equal(reviews[0].sessionId,'session-one');
 assert.deepEqual(reviews[0].checks,['goal','values','exceptions','readability']);
 await expect(page.getByText(/待管理员验收/)).toHaveCount(3);
 await page.screenshot({path:path.join(output,'actual-file-review.png')});
 checks.push('Reload restores owned trial, exact filename/hash download; four checks persist one branch, other three remain unaccepted');
 assert.deepEqual(blocked,[]);assert.deepEqual(errors,[]);
 assert.ok(!requests.some(r=>/grant|publish/.test(r.path)));
 writeFileSync(path.join(output,'results.json'),JSON.stringify({checks,submissions,proposals,reviews,downloadSha256:artifact.content_sha256,requests,blocked,errors,boundary:'Synthetic API only; real Vue/local parser/download bytes; no real Office execution, model calls or shared service changes'},null,2));
 console.log(JSON.stringify({output,checks},null,2));
} finally {await browser?.close();await server.close();}
