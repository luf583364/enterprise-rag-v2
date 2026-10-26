import { chromium } from '../../../../../../apps/web/node_modules/@playwright/test/index.mjs';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import path from 'node:path';
const root = process.cwd();
const which = process.argv[process.argv.indexOf('--case') + 1];
if (!['current','partial'].includes(which)) throw new Error('known synthetic case required');
if (!process.env.R3_EMPLOYEE_PASSWORD || !process.env.R3_ADMIN_PASSWORD) throw new Error('controlled runtime credentials required');
const state = path.join(root, `artifacts/r3-meeting-browser-${which}`);
const target = JSON.parse(readFileSync(path.join(state, 'history-case.json'), 'utf8')).employee;
const out = path.join(root, 'docs/reports/skills-v1-synthetic/r3-20261025/meeting/browser', which);
mkdirSync(out, {recursive:true});
const notice = '已核验的结果文件可下载；已交付范围及未通过事项请查看文件内说明。';
const proof = {case:which,run_id:target.run_id,requests:[],errors:[],model_calls:0,new_tasks:0};
const browser = await chromium.launch({headless:true,executablePath:[chromium.executablePath(),
 'C:/Program Files/Google/Chrome/Application/chrome.exe','C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].find(existsSync)});
async function logged(username, password) {
 const context=await browser.newContext({viewport:{width:1600,height:1100}}),page=await context.newPage();
 page.on('request',r=>{const u=new URL(r.url());if(u.pathname.startsWith('/api/'))proof.requests.push({path:u.pathname,method:r.method()});});
 page.on('pageerror',e=>proof.errors.push(e.message));
 await page.goto('http://127.0.0.1:5198/login');
 await page.getByPlaceholder('请输入账号').fill(username);
 await page.getByPlaceholder('请输入密码').fill(password);
 await page.getByRole('button',{name:'进入工作台'}).click();
 await page.waitForURL(u=>!u.pathname.includes('/login'),{timeout:15000});
 return page;
}
try {
 const page=await logged('employee',process.env.R3_EMPLOYEE_PASSWORD);
 await page.goto('http://127.0.0.1:5198/dialogue');await page.waitForTimeout(5000);
 const sessions=await page.evaluate(async()=>await(await fetch('/api/sessions')).json());
 const session=sessions.find(s=>s.session_id===target.session_id);
 if(!session)throw new Error('actual owner session absent');
 const choose=async()=>{
  const expand=page.getByRole('button',{name:'展开对话历史',exact:true});if(await expand.isVisible())await expand.click();
  const matches=page.getByRole('button',{name:new RegExp(session.title.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'))});
  const count=await matches.count();
  if(count===1) await matches.click();
  else {
   let found=false;
   for(let i=0;i<count*2&&!found;i++) {
    const selected=page.waitForResponse(r=>new URL(r.url()).pathname===`/api/chat/managed-skills/runs/${target.run_id}`&&r.request().method()==='GET',{timeout:3000}).catch(()=>null);
    await matches.nth(i%count).click();
    const response=await selected;found=response?.status()===200;
   }
   if(!found)throw new Error('could not select exact actual run among duplicate session titles');
  }
  await page.getByText(notice,{exact:true}).waitFor({timeout:20000});
  await page.mouse.move(1500,100);
 };
 await choose();
 proof.history=await page.evaluate(async id=>await(await fetch(`/api/sessions/${id}/messages`)).json(),target.session_id);
 proof.run=await page.evaluate(async t=>{const r=await fetch(`/api/chat/managed-skills/runs/${t.run_id}?sessionId=${t.session_id}`);return{status:r.status,body:await r.json()};},target);
 if(proof.run.status!==200||proof.run.body.run_id!==target.run_id)throw new Error('actual authorized run mismatch');
 if(proof.run.body.workbook_summary!==null)throw new Error('unexpected inferred workbook summary');
 const artifact=target.artifacts[0];
 const pending=page.waitForEvent('download');
 await page.getByRole('button',{name:`下载 ${artifact.filename}`,exact:true}).click();
 const downloaded=await pending;const dest=path.join(out,'employee-result.docx');await downloaded.saveAs(dest);
 proof.download_sha256=createHash('sha256').update(readFileSync(dest)).digest('hex');
 if(proof.download_sha256!==artifact.sha256)throw new Error('download candidate hash mismatch');
 proof.page_text=await page.locator('body').innerText();
 if(proof.page_text.includes('文件内容与来源已验证。'))throw new Error('obsolete all-content assertion');
 await page.screenshot({path:path.join(out,'current-page.png'),fullPage:true});
 await page.reload();await page.waitForTimeout(5000);await choose();
 proof.refreshed_text=await page.locator('body').innerText();
 await page.screenshot({path:path.join(out,'refreshed-page.png'),fullPage:true});
 const admin=await logged('synthetic-admin',process.env.R3_ADMIN_PASSWORD);
 await admin.goto('http://127.0.0.1:5198/admin/managed-skills');
 await admin.locator('button.name').first().click();
 await admin.getByRole('button',{name:'运行记录',exact:true}).click();
 await admin.getByText(notice,{exact:true}).first().waitFor({timeout:20000});
 proof.admin_history_text=await admin.locator('body').innerText();
 await admin.screenshot({path:path.join(out,'admin-history.png'),fullPage:true});
 if(proof.requests.some(r=>r.path==='/api/chat'||r.path.endsWith('/trial')&&r.method==='POST'))throw new Error('no new execution permitted');
 proof.status='history_download_and_notice_verified';
} catch(e) {proof.status='failed';proof.failure=String(e);throw e;}
finally {writeFileSync(path.join(out,'verification.json'),JSON.stringify(proof,null,2));await browser.close();}
