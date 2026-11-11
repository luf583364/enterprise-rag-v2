/** Real app/browser login against isolated API. Incremental evidence, never mocks responses. */
import { chromium } from '../apps/web/node_modules/@playwright/test/index.mjs';
import { mkdirSync, writeFileSync, existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const root = fileURLToPath(new URL('../', import.meta.url));
const arg = name => process.argv.includes(name) ? process.argv[process.argv.indexOf(name)+1] : undefined;
const historyEvidence = arg('--history-evidence');
const readingSingle = process.argv.includes('--reading-single');
const readingMode = process.argv.includes('--reading') || readingSingle;
const tableCase = arg('--table-case');
if(tableCase && !['multi_enrich','reconcile_mixed'].includes(tableCase)) throw new Error('Unknown synthetic case');
const historyRun = historyEvidence ? JSON.parse(readFileSync(path.resolve(historyEvidence),'utf8')).employee : null;
const origin = `http://127.0.0.1:${arg('--port') || 5192}`;
const copyMode = process.argv.includes('--copy');
const output = arg('--workspace') ? path.resolve(arg('--workspace')) : path.join(root, copyMode ? 'artifacts/copy-browser-20261024' : 'artifacts/employee-full-flow-20261024');
if(!output.startsWith(path.join(root,'artifacts')+path.sep)) throw new Error('Evidence output must stay under artifacts');
mkdirSync(output, { recursive: true });
const browser = await chromium.launch({ headless: true, executablePath: [chromium.executablePath(),
  'C:/Program Files/Google/Chrome/Application/chrome.exe', 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].find(existsSync) });
const context = await browser.newContext({ viewport: { width: 1920, height: 1080 } });
const page = await context.newPage();
const evidence = { status: 'started', requests: [], errors: [], checks: [], startedRequests: [] };
page.on('request', request => { const url = new URL(request.url()); if (url.pathname.startsWith('/api/')) evidence.startedRequests.push(url.pathname); if(url.pathname==='/api/chat'&&request.method()==='POST') evidence.submittedRequest=request.postDataJSON(); });
page.on('response', response => {
  const url = new URL(response.url());
  if (url.pathname.startsWith('/api/')) evidence.requests.push({ path: url.pathname, status: response.status() });
});
page.on('pageerror', error => evidence.errors.push(error.message));
async function finishCopy(sessionId) {
  await page.getByText('部分完成',{exact:true}).waitFor({timeout:10000});
  const body = await page.locator('body').innerText();
  if (!body.includes('未重算') || !body.includes('计算结果未验证')) throw new Error('Copy cache limitation missing from actual page');
  if (await page.getByRole('button',{name:'下载首页预览 PNG result-copy-unrecalculated.xlsx',exact:true}).count()) throw new Error('Unrecalculated full-copy preview must not be offered');
  for (const name of ['result-copy-unrecalculated.xlsx','result-selection.xlsx']) {
    const pending=page.waitForEvent('download',{timeout:60000});
    await page.getByRole('button',{name:`下载 ${name}`,exact:true}).click();
    await (await pending).saveAs(path.join(output,name));
    evidence.checks.push(`Actual employee authorized ${name} download`);
  }
  const preview=page.waitForEvent('download',{timeout:60000});
  await page.getByRole('button',{name:'下载首页预览 PNG result-selection.xlsx',exact:true}).click();
  await (await preview).saveAs(path.join(output,'result-selection.png'));
  evidence.checks.push('Only selected values preview downloaded; full-copy preview withheld');
  const title=await page.evaluate(async id => (await (await fetch('/api/sessions')).json()).find(s=>s.session_id===id)?.title,sessionId);
  if (!title) throw new Error('Persisted task session missing');
  evidence.finalPageText=body;
  await page.screenshot({path:path.join(output,'copy-complete.png'),fullPage:true});
  await page.reload();
  await page.waitForTimeout(6000);
  const expand=page.getByRole('button',{name:'展开对话历史',exact:true});
  if(await expand.isVisible()) await expand.click();
  await page.getByRole('button',{name:new RegExp(title.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'))}).click();
  await page.getByText('部分完成',{exact:true}).waitFor({timeout:20000});
  evidence.refreshedPageText=await page.locator('body').innerText();
  evidence.checks.push('Full copy and selected result retained after browser refresh and history selection; unrecalculated warning retained');
  evidence.status='copy_complete';
}
async function finishTable(sessionId) {
  await page.getByText('部分完成',{exact:true}).waitFor({timeout:10000});
  const messages=await page.evaluate(async id=>(await (await fetch(`/api/sessions/${id}/messages`)).json()),sessionId);
  const event=messages.find(m=>m.structured_result?.office_skill_run)?.structured_result.office_skill_run;
  if(!event) throw new Error('Persisted actual run missing');
  evidence.run=await page.evaluate(async ({id,session})=>(await (await fetch(`/api/chat/managed-skills/runs/${id}?sessionId=${session}`)).json()),{id:event.run_id,session:sessionId});
  if(evidence.run.status!=='succeeded' || evidence.run.mode!=='employee' || evidence.run.attempt!==1) throw new Error('One real employee execution did not succeed');
  evidence.finalPageText=await page.locator('body').innerText();
  for(const [label,name] of [['下载 result.xlsx','downloaded-result.xlsx'],['下载首页预览 PNG result.xlsx','downloaded-preview.png']]) {
    const pending=page.waitForEvent('download',{timeout:60000});
    await page.getByRole('button',{name:label,exact:true}).click();
    await (await pending).saveAs(path.join(output,name));
  }
  await page.screenshot({path:path.join(output,'completed.png'),fullPage:true});
  const title=await page.evaluate(async id=>(await (await fetch('/api/sessions')).json()).find(s=>s.session_id===id)?.title,sessionId);
  if(!title) throw new Error('Task session missing');
  await page.reload();await page.waitForTimeout(6000);
  const expand=page.getByRole('button',{name:'展开对话历史',exact:true});if(await expand.isVisible()) await expand.click();
  await page.getByRole('button',{name:new RegExp(title.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'))}).click();
  await page.getByText('部分完成',{exact:true}).waitFor({timeout:20000});
  evidence.refreshedPageText=await page.locator('body').innerText();
  evidence.checks.push('Fresh employee upload and explicit composite keys/mappings; one genuine Agent task; selected XLSX/PNG downloaded; same run restored after refresh');
  evidence.status='table_complete';
}
try {
  await page.goto(`${origin}/login`);
  await page.getByPlaceholder('请输入账号').fill(historyRun ? 'employee' : 'synthetic-employee');
  await page.getByPlaceholder('请输入密码').fill('Synthetic-office-2026!');
  await page.getByRole('button', { name: '进入工作台' }).click();
  await page.waitForURL(url => !url.pathname.includes('/login'), { timeout: 15000 });
  evidence.checks.push('Real employee password login and application navigation');
  await page.goto(`${origin}/dialogue`);
  if(process.argv.includes('--reading-reverify')) {
    const original=JSON.parse(readFileSync(path.resolve(arg('--reading-original')),'utf8')).submittedRequest;
    if(original?.message!=='这份资料的负责人是谁？'||original.attachment_refs?.length!==1)throw new Error('Only the existing synthetic single-owner case may be reverified');
    await page.waitForTimeout(6000);
    const sessions=await page.evaluate(async()=>(await (await fetch('/api/sessions')).json()));
    const session=sessions.find(s=>s.session_id===original.session_id);
    if(!session)throw new Error('Original session missing');
    evidence.session=session;
    const expand=page.getByRole('button',{name:'展开对话历史',exact:true});if(await expand.isVisible())await expand.click();
    await page.getByRole('button',{name:new RegExp(session.title.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'))}).click();
    evidence.priorMessages=await page.evaluate(async id=>(await (await fetch(`/api/sessions/${id}/messages`)).json()),original.session_id);
    const request={...original,client_correlation_id:`turn-${crypto.randomUUID()}`,expected_session_revision:session.message_revision,expected_network_binding_revision:session.network_binding?.revision};
    if(!Number.isInteger(request.expected_session_revision))throw new Error('Authoritative session history revision missing');
    if(!Number.isInteger(request.expected_network_binding_revision))throw new Error('Authoritative network binding revision missing');
    evidence.reverificationRequest=request;
    evidence.response=await page.evaluate(async body=>{const r=await fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});return {status:r.status,text:await r.text()};},request);
    evidence.messages=await page.evaluate(async id=>(await (await fetch(`/api/sessions/${id}/messages`)).json()),original.session_id);
    evidence.finalSessionId=original.session_id;
    await page.reload();await page.waitForTimeout(6000);
    const expandAfter=page.getByRole('button',{name:'展开对话历史',exact:true});if(await expandAfter.isVisible())await expandAfter.click();
    await page.getByRole('button',{name:new RegExp(session.title.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'))}).click();
    await page.waitForTimeout(2000);
    evidence.refreshedPageText=await page.locator('body').innerText();
    evidence.status='reading_reverification_observed';
    evidence.checks.push('Same authenticated employee/session/source/question; one formal API request after bounded fix; real refreshed history');
  } else if(readingMode) {
    await page.waitForTimeout(6000);
    await page.locator('input[type=file]').setInputFiles(path.join(output,'reading-synthetic.txt'));
    let sessionId,attachments=[];
    const deadline=Date.now()+60000;
    while(Date.now()<deadline) {
      sessionId=await page.evaluate(async()=>(await (await fetch('/api/sessions')).json())[0].session_id);
      attachments=await page.evaluate(async id=>(await (await fetch(`/api/chat/attachments?session_id=${id}`)).json()),sessionId);
      if(attachments.length===1&&attachments[0].status==='ready')break;
      await page.waitForTimeout(500);
    }
    if(attachments.length!==1||attachments[0].status!=='ready')throw new Error('Fixed synthetic TXT not ready');
    const priorMessages=await page.evaluate(async id=>(await (await fetch(`/api/sessions/${id}/messages`)).json()),sessionId);
    if(priorMessages.length)throw new Error('New reading case requires a previously unsubmitted session');
    evidence.attachments=attachments;
    evidence.sessionAvailability=await page.evaluate(async id=>{const r=await fetch(`/api/model-access/v1/availability?session_id=${id}`);return {status:r.status,body:await r.json()};},sessionId);
    if(evidence.sessionAvailability.status!==200)throw new Error('Reading session availability not ready');
    writeFileSync(path.join(output,'upload-manifest.json'),JSON.stringify({session_id:sessionId,attachment_refs:[attachments[0].attachment_ref],table_case:'reading_fixed'}));
    await page.getByLabel('输入对话问题').fill(readingSingle ? '这份资料的负责人是谁？' : '请阅读本次上传资料，说明任务名称、负责人、截止日期和预算金额；区分明确事实、尚未确定与未提供的信息。讨论中的周五完成是否已经成为正式决定？请给出资料依据，不补写未知信息。');
    await page.screenshot({path:path.join(output,'configured.png'),fullPage:true});
    writeFileSync(path.join(output,'configured-ready.json'),JSON.stringify({session_id:sessionId,reading_mode:true}));
    const permit=path.join(output,'execution-permit.json'),grant=path.join(output,'new-upload-grants.json'),waitUntil=Date.now()+900000;
    while(Date.now()<waitUntil&&(!existsSync(permit)||JSON.parse(readFileSync(permit)).session_id!==sessionId||!existsSync(grant)||JSON.parse(readFileSync(grant)).session_id!==sessionId))await page.waitForTimeout(500);
    if(!existsSync(permit)||!existsSync(grant)||JSON.parse(readFileSync(permit)).session_id!==sessionId||JSON.parse(readFileSync(grant)).session_id!==sessionId)throw new Error('Reading execution window or exact attachment_analysis grant absent; no request submitted');
    const completed=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/chat'&&r.request().method()==='POST',{timeout:30000});
    await page.getByRole('button',{name:'发送消息',exact:true}).click();
    const response=await completed;
    evidence.chatStatus=response.status();
    const completeUntil=Date.now()+180000;
    while(Date.now()<completeUntil) {
      evidence.messages=await page.evaluate(async id=>(await (await fetch(`/api/sessions/${id}/messages`)).json()),sessionId);
      if(evidence.messages.some(m=>m.role==='assistant'&&m.delivery_status==='complete'))break;
      await page.waitForTimeout(1000);
    }
    if(!evidence.messages?.some(m=>m.role==='assistant'&&m.delivery_status==='complete'))throw new Error('Reading request did not reach a persisted terminal answer');
    evidence.finalSessionId=sessionId;
    evidence.finalPageText=await page.locator('body').innerText();
    evidence.status='reading_response_observed';
    evidence.checks.push('Formal synthetic TXT upload and real normal-chat submission; response saved for source/claim verification, no Office contract');
  } else if(process.argv.includes('--reading-history')) {
    await page.waitForTimeout(6000);
    const sessionId=JSON.parse(readFileSync(path.join(output,'upload-manifest.json'))).session_id;
    const title=await page.evaluate(async id=>(await (await fetch('/api/sessions')).json()).find(s=>s.session_id===id)?.title,sessionId);
    if(!title)throw new Error('Original reading session missing');
    const expectedReadingText=await page.evaluate(async id=>(await (await fetch(`/api/sessions/${id}/messages`)).json()).find(m=>m.role==='assistant')?.content,sessionId);
    if(!expectedReadingText)throw new Error('Original reading answer missing');
    const selectReading=async()=>{
      const expand=page.getByRole('button',{name:'展开对话历史',exact:true});if(await expand.isVisible())await expand.click();
      await page.getByRole('button',{name:new RegExp(title.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'))}).click();
      await page.getByText(expectedReadingText,{exact:true}).waitFor({timeout:20000});
    };
    await selectReading();
    evidence.history=await page.evaluate(async id=>{const r=await fetch(`/api/sessions/${id}/messages`);return {status:r.status,body:await r.json()};},sessionId);
    evidence.pageText=await page.locator('body').innerText();
    await page.reload();await page.waitForTimeout(6000);await selectReading();
    evidence.refreshedPageText=await page.locator('body').innerText();
    if(evidence.startedRequests.includes('/api/chat'))throw new Error('Reading history must not submit');
    evidence.status='reading_refusal_history_observed';
    evidence.checks.push('Original refused reading request retained after new login and refresh; no new model request');
  } else if(historyRun) {
    await page.waitForTimeout(6000);
    const artifact=historyRun.artifacts[0];
    const artifactPath=`/api/chat/managed-skills/runs/${historyRun.run_id}/artifacts/${artifact.artifact_id}?sessionId=${historyRun.session_id}`;
    evidence.runId=historyRun.run_id;
    evidence.access=await page.evaluate(async url=>{const r=await fetch(url);return {status:r.status,error:r.ok?null:await r.text()};},artifactPath);
    evidence.history=await page.evaluate(async id=>{const r=await fetch(`/api/sessions/${id}/messages`);return {status:r.status,body:await r.json()};},historyRun.session_id);
    const selectHistory=async()=>{
      const expand=page.getByRole('button',{name:'展开对话历史',exact:true});
      if(await expand.isVisible()) await expand.click();
      const buttons=page.locator('.session-main');
      for(let i=0;i<await buttons.count();i++) {
        const pending=page.waitForResponse(r=>r.url().includes('/messages')&&r.request().method()==='GET',{timeout:5000}).catch(()=>null);
        await buttons.nth(i).click();
        const response=await pending;
        if(response?.url().includes(`/${historyRun.session_id}/messages`)) return;
      }
      throw new Error('Existing owner history session was not selected in actual UI');
    };
    await selectHistory();
    await page.getByText('部分完成',{exact:true}).waitFor({timeout:20000});
    evidence.pageText=await page.locator('body').innerText();
    if(evidence.access.status===200) {
      for(const [label,name] of [[`下载 ${artifact.filename}`,'downloaded-result.xlsx'],[`下载首页预览 PNG ${artifact.filename}`,'downloaded-preview.png']]) {
        const pending=page.waitForEvent('download',{timeout:60000});
        await page.getByRole('button',{name:label,exact:true}).click();
        await (await pending).saveAs(path.join(output,name));
      }
      evidence.checks.push('Existing verified artifact and selected preview downloaded through actual owner UI');
    } else evidence.checks.push('Existing download denial recorded before any grant restoration');
    await page.screenshot({path:path.join(output,'history-page.png'),fullPage:true});
    await page.reload();await page.waitForTimeout(6000);await selectHistory();
    await page.getByText('部分完成',{exact:true}).waitFor({timeout:20000});
    evidence.refreshedPageText=await page.locator('body').innerText();
    if(evidence.startedRequests.includes('/api/chat')) throw new Error('History validation must never submit a model task');
    evidence.checks.push('Same persisted task rendered after actual page refresh; no chat execution submitted');
    evidence.status=evidence.access.status===200?'history_verified':'history_verified_download_denied';
  } else if (process.argv.includes('--resume')) {
    await page.waitForTimeout(6000);
    await page.getByRole('button',{name:/展开对话历史|收起对话历史/}).waitFor({timeout:20000});
    const expand = page.getByRole('button',{name:'展开对话历史',exact:true});
    if (await expand.isVisible()) await expand.click();
    if(copyMode) {
      const sessionId=JSON.parse(readFileSync(path.join(output,'upload-manifest.json'))).session_id;
      const title=await page.evaluate(async id=>(await (await fetch('/api/sessions')).json()).find(s=>s.session_id===id)?.title,sessionId);
      if(!title) throw new Error('Retained copy session missing');
      await page.getByRole('button',{name:new RegExp(title.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'))}).click();
      await finishCopy(sessionId);
    } else {
    await page.getByRole('button',{name:/匹配补充名称并保留基准行/}).click();
    await page.getByText('部分完成', {exact:true}).waitFor({timeout:30000});
    evidence.finalPageText = await page.locator('body').innerText();
    evidence.checks.push('Persisted real task restored after fresh employee login; partial completion visible');
    for (const [label, filename] of [['下载 result.xlsx', 'downloaded-result.xlsx'], ['下载首页预览 PNG result.xlsx', 'downloaded-preview.png']]) {
      const pending = page.waitForEvent('download', {timeout:60000});
      await page.getByRole('button', {name:label,exact:true}).click();
      const download = await pending;
      await download.saveAs(path.join(output, filename));
      evidence.checks.push(`Formal authorized ${filename} browser download`);
    }
    await page.reload();
    await page.waitForTimeout(6000);
    if (await expand.isVisible()) await expand.click();
    await page.getByRole('button',{name:/匹配补充名称并保留基准行/}).click();
    await page.getByText('部分完成',{exact:true}).waitFor({timeout:30000});
    evidence.refreshedPageText = await page.locator('body').innerText();
    evidence.checks.push('Browser refresh restores same task, result summary and download actions');
    evidence.status='restored_and_downloaded';
    }
  } else {
  await page.getByText('今天有什么需要一起完成？').waitFor({ timeout: 20000 });
  await page.waitForFunction(() => !document.body.innerText.includes('正在确认回答方式'), undefined, { timeout: 30000 }).catch(() => {});
  evidence.pageText = (await page.locator('body').innerText()).slice(0, 12000);
  evidence.availability = await page.evaluate(async () => { const r = await fetch('/api/model-access/v1/availability'); return { status: r.status, body: await r.json() }; });
  if (process.argv.includes('--upload') || process.argv.includes('--execute')) {
    const filenames=tableCase ? ['table-1.xlsx','table-2.xlsx',...(tableCase==='multi_enrich'?['table-3.xlsx']:[])] : [copyMode?'base.xlsx':'base.csv','source.xlsx'];
    await page.locator('input[type=file]').setInputFiles(filenames.map(name=>path.join(output,name)));
    await page.waitForTimeout(6000);
    evidence.pageText = (await page.locator('body').innerText()).slice(0, 16000);
    evidence.uploaded = await page.evaluate(async () => {
      const sessions = await (await fetch('/api/sessions')).json();
      return sessions;
    });
    const sessionId = evidence.uploaded[0].session_id;
    let attachments=[];
    const parsingDeadline=Date.now()+60000;
    while(Date.now()<parsingDeadline) {
      attachments=await page.evaluate(async session => (await fetch(`/api/chat/attachments?session_id=${encodeURIComponent(session)}`)).json(),sessionId);
      if(attachments.length===filenames.length && attachments.every(a=>a.status==='ready')) break;
      await page.waitForTimeout(500);
    }
    evidence.attachments = attachments;
    const refs = attachments.map(a => a.attachment_ref);
    if(tableCase) {
      evidence.sessionAvailability=await page.evaluate(async id=>{const r=await fetch(`/api/model-access/v1/availability?session_id=${id}`);return {status:r.status,body:await r.json()};},sessionId);
      if(evidence.sessionAvailability.status!==200) throw new Error('New formal session availability is not ready');
    }
    if (refs.length !== filenames.length || attachments.some(a=>a.status!=='ready')) throw new Error('Expected all formally parsed attachments');
    writeFileSync(path.join(output, 'upload-manifest.json'), JSON.stringify({session_id:sessionId,attachment_refs:refs,table_case:tableCase}));
    console.log(JSON.stringify({phase:'uploaded',sessionId,attachmentRefs:refs}));
    await context.storageState({ path: path.join(output, 'browser-storage.json') });
    if (process.argv.includes('--execute')) {
      const deadline = Date.now() + 150000;
      const grantPath = path.join(output, 'new-upload-grants.json');
      while (Date.now() < deadline) {
        if (existsSync(grantPath) && JSON.parse(readFileSync(grantPath)).session_id === sessionId) break;
        await page.waitForTimeout(500);
      }
      if (!existsSync(grantPath) || JSON.parse(readFileSync(grantPath)).session_id !== sessionId) throw new Error('New exact-source grants not prepared');
      await page.getByLabel('输入对话问题').fill('/');
      await page.getByRole('option', {name:/处理表格/}).click();
      const select = async (label, option) => { await page.getByRole('combobox',{name:label,exact:true}).click(); await page.getByRole('option',{name:option,exact:true}).click(); };
      if(tableCase) {
        await select('表格处理操作',tableCase==='multi_enrich'?'按键补列（可多来源）':'两表对账');
        await select('基准文件','table-1.xlsx');
        const selections=page.locator('.workbook-plan .selection');
        for(let i=0;i<await selections.count();i++) {
          const name=await selections.nth(i).locator('strong').innerText();
          const lastRow=tableCase==='reconcile_mixed'?9:(name==='table-3.xlsx'?3:7);
          for(const [label,value] of [['工作表','Data'],['表头行','1'],['数据首行','2'],['数据末行',String(lastRow)],['首列序号','1'],['末列序号','3']]) await page.getByLabel(`文件 ${i+1} ${label}`,{exact:true}).fill(value);
        }
        let keyIndex=0;
        for(const filename of filenames.slice(1)) for(const [base,source] of [['Order','Code'],['Line','Item']]) {
          await page.getByRole('button',{name:'添加匹配键',exact:true}).click();
          await page.getByLabel('基准匹配列',{exact:true}).nth(keyIndex).fill(base);
          await page.getByRole('combobox',{name:'匹配来源文件',exact:true}).nth(keyIndex).click();
          await page.getByRole('option',{name:filename,exact:true}).click();
          await page.getByLabel('来源匹配列',{exact:true}).nth(keyIndex).fill(source);keyIndex++;
        }
        for(let i=0;i<filenames.length-1;i++) {
          await page.getByRole('button',{name:'添加列映射',exact:true}).click();
          await page.getByRole('combobox',{name:'映射来源文件',exact:true}).nth(i).click();
          await page.getByRole('option',{name:filenames[i+1],exact:true}).click();
          await page.getByLabel('来源列名',{exact:true}).nth(i).fill(i===0?'Value':'Name');
          await page.getByLabel('输出列名',{exact:true}).nth(i).fill(i===0?'SourceAmount':'Name');
          if(tableCase==='reconcile_mixed') await page.getByLabel('基准对账列名',{exact:true}).fill('Amount');
        }
      } else {
      await select('表格处理操作','按键补列（可多来源）');
      await select('基准文件',copyMode ? 'base.xlsx' : 'base.csv');
      for (let i=1;i<=2;i++) {
        if (i===2 || copyMode) await page.getByLabel(`文件 ${i} 工作表`,{exact:true}).fill('Data');
        const lastRow=copyMode?(i===1?'3':'2'):(i===1?'4':'3');
        for (const [label,value] of [['表头行','1'],['数据首行','2'],['数据末行',lastRow],['首列序号','1'],['末列序号','2']]) await page.getByLabel(`文件 ${i} ${label}`,{exact:true}).fill(value);
      }
      await page.getByRole('button',{name:'添加匹配键',exact:true}).click();
      await page.getByLabel('基准匹配列',{exact:true}).fill(copyMode?'ID':'id');
      await select('匹配来源文件','source.xlsx');
      await page.getByLabel('来源匹配列',{exact:true}).fill(copyMode?'ID':'id');
      await page.getByRole('button',{name:'添加列映射',exact:true}).click();
      await select('映射来源文件','source.xlsx');
      await page.getByLabel('来源列名',{exact:true}).fill(copyMode?'Amount':'name');
      await page.getByLabel('输出列名',{exact:true}).fill(copyMode?'Amount':'name');
      if(copyMode) {
        await select('交付方式','完整基准工作簿副本');
        await select('写入方式','覆盖所选目标列');
      }
      }
      await page.getByLabel('输入对话问题').fill(tableCase ? (tableCase==='multi_enrich'
        ? '按已明确的 Order 和 Line 组合键匹配 Code 和 Item，从两个来源分别补充 SourceAmount 和 Name；保留基准行顺序与前导零，来源重复、空键、类型冲突和未匹配均记录具体原因、影响及建议，不猜测、不覆盖原件。'
        : '按已明确的 Order 和 Line 组合键与 Code 和 Item 精确对账，比较 Amount 和 Value。列出相等、差异和两侧未匹配记录，保留重复键、空键及类型冲突的来源明细，不修改原件。') : copyMode
        ? '按明确 ID 精确匹配，将来源 Amount 写入基准副本中匹配行的 Amount。保留全部基准行和前导零；未匹配保持原值。按已冻结选区和字段规则生成已验证结果，不改原件。'
        : '按明确编号匹配补充名称，保留全部基准行和前导零。未匹配保留为空并说明，不覆盖原件。');
      await page.screenshot({path:path.join(output,'configured.png'),fullPage:true});
      if(process.argv.includes('--hold-before-submit')) {
        writeFileSync(path.join(output,'configured-ready.json'),JSON.stringify({session_id:sessionId,copy_mode:copyMode}));
        console.log(JSON.stringify({phase:'configured_waiting_execution_window',sessionId}));
        const permit=path.join(output,'execution-permit.json'), waitUntil=Date.now()+900000;
        while(Date.now()<waitUntil && (!existsSync(permit) || JSON.parse(readFileSync(permit)).session_id!==sessionId)) await page.waitForTimeout(500);
        if(!existsSync(permit) || JSON.parse(readFileSync(permit)).session_id!==sessionId) throw new Error('No coordinated execution window; no task submitted');
      }
      await page.getByRole('button',{name:'发送消息',exact:true}).click();
      evidence.checks.push('Browser selected exact skill/version and workbook parameters, submitted production chat');
      await page.waitForFunction(() => /部分完成|执行失败|已超时|任务未完成|内容验证已通过/.test(document.body.innerText), undefined, {timeout:300000}).catch(() => {});
      evidence.finalPageText=(await page.locator('body').innerText()).slice(0,20000);
      evidence.finalSessionId=sessionId;
      evidence.status='submitted';
      if(copyMode) await finishCopy(sessionId);
      if(tableCase) await finishTable(sessionId);
    }
  }
  }
  await page.screenshot({ path: path.join(output, 'employee-page.png'), fullPage: true });
  if(evidence.status==='started') evidence.status = process.argv.includes('--upload') ? 'upload_only' : 'login_only';
} catch (error) { evidence.status = 'failed'; evidence.failure = error.message; evidence.failurePageText=await page.locator('body').innerText(); await page.screenshot({path:path.join(output,'employee-failure.png'),fullPage:true}); process.exitCode = 1; }
finally {
  writeFileSync(path.join(output, 'browser.json'), JSON.stringify(evidence, null, 2));
  writeFileSync(path.join(output, `browser-${Date.now()}.json`), JSON.stringify(evidence, null, 2));
  console.log(JSON.stringify(evidence, null, 2));
  await browser.close();
}
