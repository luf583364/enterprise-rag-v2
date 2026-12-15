import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import fs from 'node:fs';
import {createHash} from 'node:crypto';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
const require=createRequire(path.join(root,'apps/web/package.json'));
const {chromium}=require('@playwright/test');
const output=path.join(root,'docs/reports/agent-comprehensive-20261102/evidence');
const name=process.argv[2]??'dsh-comparison-controls-correction';
const evidenceSuffix=process.argv[4]??'';
if(evidenceSuffix&&!/^-[a-z0-9-]+$/.test(evidenceSuffix))throw new Error('invalid suffix');
const outputName=name+evidenceSuffix;
const inspectProgress=process.argv[3]==='progress';
if(!/^dsh-comparison-[a-z0-9-]+$/.test(name))throw new Error('invalid evidence prefix');
const wire=JSON.parse(fs.readFileSync(path.join(output,name+'.json'),'utf8'));
const state=JSON.parse(fs.readFileSync(path.join(output,name+'-state.json'),'utf8'));
const artifact=state.files[0];
const credentials=JSON.parse(fs.readFileSync(path.join(root,'tests/ca27/credentials.json'),'utf8'));
const browser=await chromium.launch({headless:true});
try {
 const context=await browser.newContext({viewport:{width:1440,height:1050}});
 const page=await context.newPage();const errors=[];
 page.on('pageerror',e=>errors.push(e.message));
 await page.goto('http://127.0.0.1:5198/login',{waitUntil:'networkidle'});
 await page.getByPlaceholder('请输入账号').fill(credentials.username);
 await page.getByPlaceholder('请输入密码').fill(credentials.password);
 await page.getByRole('button',{name:'进入工作台'}).click();
 await page.waitForURL(url=>!url.pathname.includes('/login'));
 const sessions=await (await context.request.get('http://127.0.0.1:5198/api/sessions')).json();
 const selected=sessions.find(s=>s.session_id===wire.input.session_id);
 async function open(){
  const expand=page.getByRole('button',{name:'展开对话历史',exact:true});
  if(await expand.isVisible())await expand.click();
  await page.locator('button.session-main').filter({has:page.getByText(selected.title,{exact:true})}).first().click();
  if(artifact) await page.locator(`a[href="${artifact.url}"]`).first().waitFor({timeout:30000});
  else await page.locator('.message-anchor').last().waitFor({timeout:30000});
 }
 await page.goto('http://127.0.0.1:5198/dialogue',{waitUntil:'networkidle'});await open();
 const before=await page.locator('body').innerText();
 const linksBefore=artifact?await page.locator(`a[href="${artifact.url}"]`).count():0;
 await page.reload({waitUntil:'networkidle'});await open();
 const after=await page.locator('body').innerText();
 if(process.argv[3]==='overview'){
  const disclosures=await page.locator('.message-list details').evaluateAll(elements=>elements.map(element=>({open:element.open,summary:element.querySelector('summary')?.textContent,textContent:element.textContent,innerText:element.innerText})));
  const view=[...wire.events].reverse().find(event=>event.type==='answer_view')?.view_model;
  const overview=view?.blocks?.[1];
  const needle=overview?.body?.split('\n\n')[1]??'';
  const visible=!!needle&&after.includes(needle);
  if(visible){await page.getByText(needle,{exact:false}).first().scrollIntoViewIfNeeded();await page.screenshot({path:path.join(output,outputName+'-overview-visible.png'),fullPage:false});}
  fs.writeFileSync(path.join(output,outputName+'-overview-disclosures.json'),JSON.stringify({disclosures,overviewVisible:visible,needle,readOnly:true,newModelCalls:0},null,2));
 }
 if(process.argv[3]==='recommendation'){
  const label=page.getByText('补充建议 · 读者',{exact:true}).last();
  await label.scrollIntoViewIfNeeded();
  await page.screenshot({path:path.join(output,outputName+'-recommendation-visible.png'),fullPage:false});
  fs.writeFileSync(path.join(output,outputName+'-recommendation-visible.json'),JSON.stringify({label:await label.innerText(),visible:await label.isVisible(),readOnly:true,newModelCalls:0},null,2));
 }
 let url=null,hash=null;
 if(artifact){
  const target=page.locator(`a[href="${artifact.url}"]`).first();
  url=await target.getAttribute('href');
  const download=await context.request.get('http://127.0.0.1:5198'+url);
  if(!download.ok())throw new Error('UI download HTTP '+download.status());
  const bytes=await download.body();hash=createHash('sha256').update(bytes).digest('hex');
  if(hash!==artifact.sha256)throw new Error('UI download wrong version');
  fs.writeFileSync(path.join(output,outputName+'-ui-download.xlsx'),bytes);
 }
 let progressProof=null;
 if(inspectProgress){
  const progress=page.locator('.message-anchor').last().locator('.execution-progress');
  await progress.waitFor();await progress.scrollIntoViewIfNeeded();
  if(await progress.locator('.execution-progress__summary').getAttribute('aria-expanded')==='true')await progress.locator('.execution-progress__summary').click();
  await page.screenshot({path:path.join(output,outputName+'-final-style-collapsed.png'),fullPage:false});
  await progress.locator('.execution-progress__summary').click();await progress.scrollIntoViewIfNeeded();
  const rows=await progress.locator('.execution-progress__records > li').evaluateAll(elements=>elements.map(element=>{const box=element.getBoundingClientRect(),style=getComputedStyle(element);return {x:box.x,y:box.y,border:style.borderWidth};}));
  progressProof={text:await progress.innerText(),rows,singleColumn:rows.every((row,index)=>index===0||(Math.abs(row.x-rows[0].x)<1&&row.y>rows[index-1].y)),noRowBorders:rows.every(row=>row.border==='0px'),note:'Read-only real server history, no new model request; status is the actual persisted terminal status.'};
  await page.screenshot({path:path.join(output,outputName+'-final-style-expanded.png'),fullPage:false});
  fs.writeFileSync(path.join(output,outputName+'-final-style.json'),JSON.stringify(progressProof,null,2));
 }
 await page.screenshot({path:path.join(output,outputName+'-ui-history.png'),fullPage:!inspectProgress});
 const result={sessionId:selected.session_id,runId:state.run_id,before,after,linksBefore,linksAfter:artifact?await page.locator(`a[href="${artifact.url}"]`).count():0,url,sha256:hash,errors,progressProof};
 fs.writeFileSync(path.join(output,outputName+'-ui-history.json'),JSON.stringify(result,null,2));
 console.log(JSON.stringify({runId:state.run_id,hashMatches:artifact?true:null,linksBefore,linksAfter:result.linksAfter,errors}));
} finally {await browser.close();}
