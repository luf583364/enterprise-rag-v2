/** Actual shared chat picker after approved load; GET-only page verification. */
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {existsSync,writeFileSync} from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
const root=process.cwd(), output=path.join(root,'docs/reports/model-destination-20261025');
const {chromium,expect}=await import(pathToFileURL(path.join(root,'apps/web/node_modules/@playwright/test/index.mjs')));
const credentials=JSON.parse(execFileSync(path.join(root,'apps/api/.venv/Scripts/python.exe'),['-B','-c',
  "import json;from dotenv import dotenv_values;v=dotenv_values('.env');print(json.dumps({'username':v['SMOKE_USERNAME'],'password':v['SMOKE_PASSWORD']}))"],{cwd:root,encoding:'utf8'}));
const evidence={at:new Date().toISOString(),synthetic:false,model_calls:0,model_config_writes:0,session_binding_writes:0,
  checks:[],blocked_requests:[],api_responses:[],page_errors:[]};
let browser,context,loggedIn=false;
try {
  const executablePath=[chromium.executablePath(),'C:/Program Files/Google/Chrome/Application/chrome.exe','C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].find(existsSync);
  browser=await chromium.launch({headless:true,...(executablePath?{executablePath}:{})});
  context=await browser.newContext({viewport:{width:1440,height:1050}});
  const login=await context.request.post('http://127.0.0.1:5100/api/auth/login',{headers:{Origin:'http://127.0.0.1:5173'},data:credentials});
  assert.equal(login.status(),200);loggedIn=true;evidence.login_status=login.status();
  await context.addInitScript(()=>localStorage.setItem('enterprise-rag-v2:session-present','1'));
  const page=await context.newPage();
  page.on('pageerror',error=>evidence.page_errors.push(error.message));
  page.on('response',r=>{const u=new URL(r.url());if(u.pathname.startsWith('/api/'))evidence.api_responses.push({method:r.request().method(),path:u.pathname,status:r.status()})});
  await page.route('**/*',route=>{
    const u=new URL(route.request().url()),method=route.request().method();
    if(!['http://127.0.0.1:5173','http://127.0.0.1:5100'].includes(u.origin)||
      (u.pathname.startsWith('/api/')&&!['GET','HEAD','OPTIONS'].includes(method))){
      evidence.blocked_requests.push({path:u.pathname,method});return route.abort();
    }return route.continue();
  });
  await page.goto('http://127.0.0.1:5173/dialogue');
  const trigger=page.getByRole('button',{name:'回答模型',exact:true});
  await expect(trigger).toBeEnabled({timeout:30000});
  for(const phase of ['open','reopen','after_reload']) {
    if(phase==='after_reload') {await page.reload();await expect(trigger).toBeEnabled({timeout:30000})}
    const refresh=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/model-access/v1/availability');
    await trigger.click();assert.equal((await refresh).status(),200);
    const choices=page.getByRole('menuitemradio');
    await expect(choices).toHaveCount(3);
    await expect(page.getByRole('menuitemradio',{name:/GLM-5.1/})).toHaveAttribute('aria-checked','true');
    await expect(page.getByRole('menuitemradio',{name:/DeepSeek V4.1 Flash.*1017/})).toBeVisible();
    await expect(page.getByRole('menuitemradio',{name:/DeepSeek V4 Pro.*0813/})).toBeVisible();
    evidence.checks.push({phase,options:await choices.allTextContents(),refresh_status:200,default_unchanged:true});
    if(phase==='after_reload') await page.locator('.answer-model-menu').screenshot({path:path.join(output,'cross-provider-shared-picker.png')});
    await page.keyboard.press('Escape');
  }
  assert.deepEqual(evidence.blocked_requests,[]);assert.deepEqual(evidence.page_errors,[]);
  evidence.gate='passed';
}catch(error){evidence.gate='failed';evidence.failure=String(error);throw error}
finally{
  if(loggedIn){const logout=await context.request.post('http://127.0.0.1:5100/api/auth/logout',{headers:{Origin:'http://127.0.0.1:5173'},data:{}});evidence.logout_status=logout.status()}
  if(browser)await browser.close();
  writeFileSync(path.join(output,'cross-provider-shared-page.json'),JSON.stringify(evidence,null,2));
  console.log(JSON.stringify({gate:evidence.gate,checks:evidence.checks,blocked_requests:evidence.blocked_requests,page_errors:evidence.page_errors,logout_status:evidence.logout_status}));
}
