import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import fs from 'node:fs';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
const require=createRequire(path.join(root,'apps/web/package.json'));
const {chromium}=require('@playwright/test');
const base=path.join(root,'tests/agent_comprehensive_runtime');
const output=path.join(root,'docs/reports/agent-comprehensive-20261102/evidence');
const browser=await chromium.launch({headless:true});
const context=await browser.newContext({storageState:path.join(base,'browser-auth.json'),viewport:{width:1440,height:1100}});
const page=await context.newPage();
await page.addInitScript(()=>{
  window.__acceptanceWires=[];
  const original=window.fetch;
  window.fetch=async(...args)=>{
    const response=await original(...args);
    if(String(args[0])==='/api/chat'){
      const record={status:response.status,runId:response.headers.get('X-Agent-Run-ID'),input:JSON.parse(args[1].body)};
      window.__acceptanceWires.push(record);
      response.clone().text().then(wire=>record.wire=wire).catch(e=>record.error=e.name);
    }
    return response;
  };
});
const errors=[];page.on('pageerror',e=>errors.push(e.message));
const responses=[];page.on('response',r=>{if(r.url().includes('/api/'))responses.push({path:new URL(r.url()).pathname,status:r.status()});});
const mode=process.argv[2]??'chat';
try {
await page.goto('http://127.0.0.1:5188/dialogue?new=1',{waitUntil:'domcontentloaded'});
const editor=page.locator('textarea').first();
await editor.waitFor({timeout:90000});
async function send(name,message){
  const pending=page.waitForResponse(r=>r.url().endsWith('/api/chat')&&r.request().method()==='POST',{timeout:60000});
  await editor.fill(message);await page.getByRole('button',{name:'发送消息',exact:true}).click({timeout:60000});
  const response=await pending;
  await page.waitForFunction(()=>window.__acceptanceWires.at(-1)?.wire!==undefined,{},{timeout:300000});
  const wire=await page.evaluate(()=>window.__acceptanceWires.at(-1).wire);
  fs.writeFileSync(path.join(output,name+'.json'),JSON.stringify({entry:'employee browser chat',status:response.status(),
    runId:response.headers()['x-agent-run-id'],input:response.request().postDataJSON(),wire,errors},null,2));
  await page.screenshot({path:path.join(output,name+'.png'),fullPage:true});
  console.log(name,response.status(),wire.slice(-180));
  return {response,wire};
}
if(mode==='rag-source'){
  const saved=JSON.parse(fs.readFileSync(path.join(output,'ui-rag.json'),'utf8'));
  const list=await (await context.request.get('http://127.0.0.1:5188/api/sessions')).json();
  const selected=list.find(s=>s.session_id===saved.input.session_id);
  const expand=page.getByRole('button',{name:'展开对话历史',exact:true});
  if(await expand.isVisible())await expand.click();
  await page.locator('button.session-main').filter({has:page.getByText(selected.title,{exact:true})}).first().click();
  await page.getByRole('button',{name:/查看.*依据|考勤1\.png/}).first().click({timeout:60000});
  await page.screenshot({path:path.join(output,'ui-rag-source.png'),fullPage:true});
  fs.writeFileSync(path.join(output,'ui-rag-source.json'),JSON.stringify({sessionId:selected.session_id,errors,responses,body:await page.locator('body').innerText()},null,2));
} else if(mode==='chat'){
  await send('ui-chat','你好，请用一句话介绍自己。');
  await send('ui-followup','把刚才的介绍改得更简短，不查询、不生成文件。');
} else if(mode==='meeting'){
  await page.waitForFunction(()=>!document.querySelector('input[type=file]')?.disabled,{},{timeout:90000});
  await page.locator('input[type=file]').setInputFiles(path.join(base,'fixtures/meeting.docx'));
  await page.waitForFunction(()=>document.body.innerText.includes('meeting.docx'));
  await send('ui-meeting','读取这份材料，把明确提到的事项、负责人和截止日期整理成Excel；没有写明的标为待确认。');
  const download=page.getByRole('link',{name:'下载 Excel'}).last();await download.waitFor();
  const url=await download.getAttribute('href');const file=await context.request.get('http://127.0.0.1:5188'+url);
  if(!file.ok())throw new Error('download failed '+file.status());
  fs.writeFileSync(path.join(base,'ui-meeting.xlsx'),await file.body());
  await page.reload({waitUntil:'networkidle'});
  await page.getByRole('link',{name:'下载 Excel'}).last().waitFor();
  await page.screenshot({path:path.join(output,'ui-meeting-history.png'),fullPage:true});
} else if(mode==='sales'){
  await send('ui-sales-2025','查询2025年每个月的销售订单数，完整展示并生成Excel。');
  await send('ui-sales-2024','改成2024年，其余不变。');
  await page.reload({waitUntil:'networkidle'});
  await page.getByRole('link',{name:'下载 Excel'}).last().waitFor();
  await page.screenshot({path:path.join(output,'ui-sales-history.png'),fullPage:true});
} else if(mode==='rag'){
  await send('ui-rag','考勤管理制度规定的上午、下午工作时间分别是什么？请查询制度并给出可定位的引用。');
  await page.getByRole('button',{name:/查看.*依据|考勤1\.png/}).first().click();
  await page.screenshot({path:path.join(output,'ui-rag-source.png'),fullPage:true});
  fs.writeFileSync(path.join(output,'ui-rag-source.txt'),await page.locator('body').innerText());
} else if(mode==='refresh'||mode==='cancel'){
  const pending=page.waitForResponse(r=>r.url().endsWith('/api/chat')&&r.request().method()==='POST');
  await editor.fill('ACCEPTANCE_FAULT_LATE: Alice owns inventory. Make Excel.');
  await page.getByRole('button',{name:'发送消息',exact:true}).click();
  const response=await pending;const runId=response.headers()['x-agent-run-id'];
  if(mode==='refresh'){
    await page.reload({waitUntil:'networkidle'});
    await page.getByRole('link',{name:'下载 Excel'}).last().waitFor({timeout:60000});
  } else {
    await page.getByRole('button',{name:'停止回答',exact:true}).click();
  }
  await page.screenshot({path:path.join(output,'ui-'+mode+'.png'),fullPage:true});
  const state=await context.request.get('http://127.0.0.1:5188/api/chat/agent-runs/'+runId);
  const value=await state.json();
  fs.writeFileSync(path.join(output,'ui-'+mode+'.json'),JSON.stringify({fixture:true,runId,state:value,errors},null,2));
  if(mode==='cancel'&&value.status!=='cancelled')throw new Error('cancel not confirmed '+value.status);
  if(mode==='refresh'&&value.status!=='completed')throw new Error('refresh task not completed '+value.status);
}
console.log('errors',errors);
} catch(error) {
  await page.screenshot({path:path.join(output,'ui-'+mode+'-failure.png'),fullPage:true}).catch(()=>{});
  fs.writeFileSync(path.join(output,'ui-'+mode+'-failure.json'),JSON.stringify({error:String(error),errors,responses,body:await page.locator('body').innerText()},null,2));
  throw error;
} finally {await browser.close();}
