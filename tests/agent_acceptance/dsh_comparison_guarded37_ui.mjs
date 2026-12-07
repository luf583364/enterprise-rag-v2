import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import fs from 'node:fs';
import {createHash} from 'node:crypto';
import {execFileSync} from 'node:child_process';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
const require=createRequire(path.join(root,'apps/web/package.json'));
const {chromium}=require('@playwright/test');
const evidence=path.join(root,'docs/reports/agent-comprehensive-20261102/evidence');
const name=process.argv[2]??'dsh-comparison-noexecute4-ui';
if(!/^dsh-comparison-[a-z0-9-]+$/.test(name)||fs.existsSync(path.join(evidence,name+'.json')))throw new Error('Invalid or reused prefix');
if(name!=='dsh-comparison-integrated37-3'||process.argv[3]!=='third-round')throw new Error('Only approved35 third round');
const thirdRound=process.argv[3]==='third-round';
const longMode=['readgap','missing','holdout','fresh-holdout','first-round'].includes(process.argv[3])?process.argv[3]:null;
const requestedAnswerModel=process.argv[4]??null;
if(requestedAnswerModel&&(!longMode||!/^[a-f0-9]{32}$/.test(requestedAnswerModel)))throw new Error('Invalid model selection');
const previous=['holdout','fresh-holdout'].includes(longMode)
 ?{input:{message:JSON.parse(fs.readFileSync(path.join(evidence,longMode==='fresh-holdout'?'dsh-comparison-integrated18-holdout-source.json':'dsh-comparison-holdout-source.json'),'utf8')).prompt}}
 :JSON.parse(fs.readFileSync(path.join(evidence,thirdRound?name.replace(/-3$/,'-2')+'.json':longMode==='first-round'?'dsh-comparison-integrated13-1.json':longMode?'dsh-comparison-integrated-'+longMode+'.json':'dsh-comparison-noexecute3.json'),'utf8'));
const message=thirdRound?'只保留表达能力提升相关内容，增加一列“完成标准”，其余列和格式保留，重新导出。':previous.input.message;
const credentials=JSON.parse(fs.readFileSync(path.join(root,'tests/ca27/credentials.json'),'utf8'));
const browser=await chromium.launch({headless:true});
let diagnosticPage;const diagnosticErrors=[];let capturedRaw='',capturedInput=null,captureStarted=null,captureEnded=null,firstAnswerSeconds=null;
let verifiedSectionInspection=null;
const liveObservations={};
const hardStop=Date.parse('2026-11-03T07:10:30Z');
const ledgerPath=path.join(evidence,'dsh-comparison-integrated37-batch-ledger.json');
let guard=null,guardTimer=null,cancelGuard=null;
const saveGuard=()=>{if(guard)fs.writeFileSync(path.join(evidence,name+'-watchdog.json'),JSON.stringify(guard,null,2));};
let finishCapture;const captureFinished=new Promise(resolve=>{finishCapture=resolve;});
try {
 const context=await browser.newContext({viewport:{width:1440,height:1050}});
 await context.route('**/api/chat',async route=>{
  if(route.request().method()!=='POST')return route.continue();
  if(guard||Date.now()>=hardStop-10000)throw new Error('Duplicate or expired business request');
  const input=route.request().postDataJSON();
  if(input.session_id!=='c15fff501e994238a581644587ac0cd3')throw new Error('Wrong test session');
  const me=await(await context.request.get('http://127.0.0.1:5198/api/auth/me')).json();
  if(me.user_id!=='04819050-e0bc-45d5-9f07-5923dfe5ae4e')throw new Error('Wrong actor');
  const runId=createHash('sha256').update(JSON.stringify([me.user_id,input.session_id,input.client_correlation_id])).digest('hex');
  const ledger=JSON.parse(fs.readFileSync(ledgerPath,'utf8'));if(ledger.business_started>=2)throw new Error('Business cap reached');
  fs.writeFileSync(path.join(evidence,name+'-request-reservation.json'),JSON.stringify({name,run_id:runId,entry:'employee browser'}),{flag:'wx'});
  ledger.business_started+=1;ledger.remaining_business_slots=2-ledger.business_started;ledger.business_requests.push({name,status:'started',run_id:runId});ledger.status='business_running';fs.writeFileSync(ledgerPath,JSON.stringify(ledger,null,2));
  guard={session_id:input.session_id,correlation_id:input.client_correlation_id,run_id:runId,hard_stop_utc:'2026-11-03T07:10:30Z',attempts:[],late_result_accepted:false};saveGuard();
  cancelGuard=async reason=>{
   guard.cancel_reason=reason;
   for(let i=0;i<3;i++){try{
    const state=await context.request.get('http://127.0.0.1:5198/api/chat/agent-runs/'+runId);const value=await state.json();
    if(value.run_id!==runId||value.session_id!==input.session_id)throw new Error('Cancel identity mismatch');
    const result=await context.request.post('http://127.0.0.1:5198/api/chat/agent-runs/'+runId+'/cancel',{headers:{Origin:'http://127.0.0.1:5198'}});
    guard.attempts.push({status:result.status(),at:new Date().toISOString()});saveGuard();
    if(result.status()===200||result.status()===409)break;
   }catch(error){guard.attempts.push({error:String(error)});saveGuard();}}
  };
  guardTimer=setTimeout(()=>cancelGuard('hard_stop'),Math.max(0,hardStop-Date.now()));
  await route.continue();
 });
 const page=await context.newPage();diagnosticPage=page;const errors=diagnosticErrors;page.on('pageerror',error=>errors.push(error.message));
 await page.exposeFunction('__recordChatChunk',chunk=>{
  capturedRaw+=chunk;
  if(!verifiedSectionInspection&&capturedRaw.split(/\r?\n/).some(line=>{
   if(!line.startsWith('data: '))return false;
   try{return JSON.parse(line.slice(6)).type==='verified_section';}catch{return false;}
  }))verifiedSectionInspection=(async()=>{
   try{
    const section=page.locator('.verified-sections').last();await section.waitFor({state:'attached',timeout:5000});
    liveObservations.liveVerifiedSections={observed:true,atSeconds:(Date.now()-captureStarted)/1000,text:await section.innerText()};
    await page.screenshot({path:path.join(evidence,name+'-verified-section-live.png'),fullPage:false});
   }catch(error){liveObservations.liveVerifiedSections={observed:false,reason:String(error)};}
  })();
  if(firstAnswerSeconds===null&&capturedRaw.split(/\r?\n/).some(line=>{
   if(!line.startsWith('data: '))return false;
   try{return ['answer_delta','answer_view','table','verified_section'].includes(JSON.parse(line.slice(6)).type);}catch{return false;}
  }))firstAnswerSeconds=(Date.now()-captureStarted)/1000;
 });
 await page.exposeFunction('__finishChatCapture',()=>{captureEnded=Date.now();if(guard){guard.request_finished_utc=new Date().toISOString();guard.finished_before_stop=captureEnded<hardStop;saveGuard();if(guard.finished_before_stop)clearTimeout(guardTimer);}finishCapture();});
 await page.addInitScript(()=>{
  const original=window.fetch.bind(window);
  window.fetch=async(input,init)=>{
   const response=await original(input,init);
   const url=typeof input==='string'?input:input instanceof URL?input.href:input.url;
   if(new URL(url,location.href).pathname==='/api/chat'&&(init?.method??'GET').toUpperCase()==='POST'){
    const copy=response.clone();
    (async()=>{const reader=copy.body.getReader(),decoder=new TextDecoder();try{
     while(true){const {value,done}=await reader.read();if(done)break;await window.__recordChatChunk(decoder.decode(value,{stream:true}));}
    }catch{}finally{await window.__finishChatCapture();}})();
   }
   return response;
  };
 });
 await page.goto('http://127.0.0.1:5198/login',{waitUntil:'networkidle'});
 await page.getByPlaceholder('请输入账号').fill(credentials.username);
 await page.getByPlaceholder('请输入密码').fill(credentials.password);
 await page.getByRole('button',{name:'进入工作台'}).click();await page.waitForURL(url=>!url.pathname.includes('/login'));
 let selected;
 if(longMode){
  const availability=await(await context.request.get('http://127.0.0.1:5198/api/model-access/v1/availability')).json();
  const preference={contract_version:'network-policy.v1',answer_method:'cloud',expected_availability_revision:availability.availability_revision};
  if(requestedAnswerModel){
   const option=availability.methods.find(method=>method.answer_method==='cloud'&&method.available)?.answer_model_options.find(model=>model.model_entry_id===requestedAnswerModel);
   if(!option)throw new Error('Requested answer model not available to employee');
   preference.answer_model_entry_id=requestedAnswerModel;
   fs.writeFileSync(path.join(evidence,name+'-model-selection.json'),JSON.stringify({option,preference,scope:'ordinary employee session answer-model selection; other published purpose bindings unchanged'},null,2));
  }
  const created=await context.request.post('http://127.0.0.1:5198/api/sessions',{data:{session_type:'dialogue',title:name,network_preference:preference}});
  if(!created.ok())throw new Error('Test session creation failed '+created.status());
  selected=await created.json();fs.writeFileSync(path.join(evidence,name+'-session.json'),JSON.stringify(selected,null,2));
  if(requestedAnswerModel&&selected.network_binding?.answer_model_entry_id!==requestedAnswerModel)throw new Error('Selected model not bound to new session');
 }else{
  const sessions=await (await context.request.get('http://127.0.0.1:5198/api/sessions')).json();
  selected=sessions.find(item=>item.session_id===previous.input.session_id);
 }
 async function open(){
  const expand=page.getByRole('button',{name:'展开对话历史',exact:true});if(await expand.isVisible())await expand.click();
  const buttons=page.locator('button.session-main').filter({has:page.getByText(selected.title,{exact:true})});
  if(await buttons.count()===1&&await buttons.first().getAttribute('aria-current')==='true')return;
  for(let index=0;index<await buttons.count();index++){
   const loaded=page.waitForResponse(response=>response.url().includes('/api/sessions/')&&response.url().endsWith('/messages'),{timeout:5000}).catch(()=>null);
   await buttons.nth(index).click();const response=await loaded;
   if(response?.url().includes(selected.session_id))return;
   if(!response&&await buttons.count()===1&&await buttons.nth(index).getAttribute('aria-current')==='true')return;
  }
  throw new Error('Target test session not selected');
 }
 await page.goto('http://127.0.0.1:5198/dialogue',{waitUntil:'networkidle'});await open();
 if(longMode){
  const sourceManifest=longMode==='fresh-holdout'?'dsh-comparison-integrated18-holdout-source.json':longMode==='holdout'?'dsh-comparison-holdout-source.json':longMode==='first-round'?'dsh-comparison-original-source.json':'dsh-comparison-integrated-readgap-source.json';
  const original=JSON.parse(fs.readFileSync(path.join(evidence,sourceManifest),'utf8'));
  if(createHash('sha256').update(fs.readFileSync(original.path)).digest('hex')!==original.sha256)throw new Error('Test source bytes changed');
  const uploaded=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname==='/api/chat/attachments/originals');
  await page.locator('input[type="file"]').setInputFiles(original.path);
  const uploadResponse=await uploaded;const upload=await uploadResponse.json();
  if(!uploadResponse.ok()||!upload.attachment_ref)throw new Error('Browser test upload failed');
  fs.writeFileSync(path.join(evidence,name+'-upload.json'),JSON.stringify({status:uploadResponse.status(),body:upload},null,2));
  fs.writeFileSync(path.join(evidence,name+'-source.json'),JSON.stringify({reuses:sourceManifest,path:original.path,sha256:original.sha256},null,2));
  await page.locator('.attachment-card.is-ready').waitFor({timeout:60000});
  console.log(JSON.stringify({case:name,phase:'uploaded_and_ready',attachment_ref:upload.attachment_ref}));
  execFileSync(path.join(root,'apps/api/.venv/Scripts/python.exe'),[path.join(root,'tests/agent_acceptance/dsh_comparison_grant.py'),upload.attachment_ref,name],{cwd:root,windowsHide:true,stdio:['ignore','pipe','pipe']});
 }
 if(process.argv[5]){
  if(!/^integrated20-(first|missing|holdout)$/.test(process.argv[5]))throw new Error('Invalid preparation gate');
  const gate=path.join(root,'tests/dsh_comparison_runtime',process.argv[5]+'.send');
  console.log(JSON.stringify({case:name,phase:'prepared_waiting_for_single_send',gate}));
  const deadline=Date.now()+15*60*1000;
  while(!fs.existsSync(gate)){if(Date.now()>deadline)throw new Error('Prepared request not released');await page.waitForTimeout(500);}
 }
 await page.locator('textarea[aria-label="输入对话问题"]').fill(message);
 const started=Date.now();captureStarted=started;
 const requestPromise=page.waitForRequest(request=>request.method()==='POST'&&new URL(request.url()).pathname==='/api/chat');
 const responsePromise=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname==='/api/chat');
 await page.getByRole('button',{name:'发送消息',exact:true}).click();
 const request=await requestPromise;const input=request.postDataJSON();capturedInput=input;
 console.log(JSON.stringify({case:name,phase:'chat_request_sent',session_id:input.session_id}));
 if(input.session_id!==selected.session_id)throw new Error('Wrong test session');
 const progress=page.locator('.message-anchor').last().locator('.execution-progress');
 await progress.locator('.execution-progress__summary:not(:disabled)').waitFor({timeout:60000});
 if(await progress.locator('.execution-progress__summary').getAttribute('aria-expanded')!=='true')await progress.locator('.execution-progress__summary').click();
 await progress.scrollIntoViewIfNeeded();
 liveObservations.runningProgress=await progress.innerText();
 liveObservations.runningAtSeconds=(Date.now()-started)/1000;
 await page.screenshot({path:path.join(evidence,name+'-running.png'),fullPage:false});
 liveObservations.beforeUserScroll=await page.locator('.chat-scroll').evaluate(element=>({top:element.scrollTop,height:element.scrollHeight,client:element.clientHeight}));
 liveObservations.smallUpApplicable=liveObservations.beforeUserScroll.top>=20;
 await page.locator('.chat-scroll').evaluate(element=>{element.scrollTop=Math.max(0,element.scrollTop-20);});
 await page.waitForTimeout(100);
 const scrollAfterUser=await page.locator('.chat-scroll').evaluate(element=>({top:element.scrollTop,height:element.scrollHeight,client:element.clientHeight}));
 liveObservations.scrollAfterUser=scrollAfterUser;
 const response=await responsePromise;await captureFinished;const requestSeconds=(captureEnded-started)/1000;
 if(verifiedSectionInspection)await verifiedSectionInspection;
 const events=capturedRaw.split(/\r?\n/).filter(line=>line.startsWith('data: ')).map(line=>JSON.parse(line.slice(6)));
 await page.getByRole('button',{name:'发送消息',exact:true}).waitFor({timeout:30000});
 liveObservations.transientVerifiedSectionsAfterCompletion=await page.locator('.verified-sections').count();
 const scrollAfterCompletion=await page.locator('.chat-scroll').evaluate(element=>({top:element.scrollTop,height:element.scrollHeight,client:element.clientHeight}));
 liveObservations.scrollAfterCompletion=scrollAfterCompletion;
 liveObservations.readerPositionPreserved=Math.abs(scrollAfterCompletion.top-scrollAfterUser.top)<2;
 liveObservations.manualExpansionPreserved=await progress.locator('.execution-progress__summary').getAttribute('aria-expanded')==='true';
 liveObservations.completedSummary=await progress.locator('.execution-progress__summary').innerText();
 await page.waitForTimeout(800);
 liveObservations.terminalTimeFrozen=liveObservations.completedSummary===await progress.locator('.execution-progress__summary').innerText();
 liveObservations.style=await progress.evaluate(element=>{const style=getComputedStyle(element);return {background:style.backgroundColor,border:style.borderTopWidth,radius:style.borderRadius,shadow:style.boxShadow};});
 liveObservations.operationRows=await progress.locator('.execution-progress__records > li').evaluateAll(elements=>elements.map(element=>{const box=element.getBoundingClientRect(),style=getComputedStyle(element);return {x:box.x,y:box.y,border:style.borderWidth};}));
 liveObservations.operationsSingleColumn=liveObservations.operationRows.every((row,index,rows)=>index===0||(Math.abs(row.x-rows[0].x)<1&&row.y>rows[index-1].y));
 liveObservations.operationBordersAbsent=liveObservations.operationRows.every(row=>row.border==='0px');
 await progress.scrollIntoViewIfNeeded();
 if(await progress.locator('.execution-progress__summary').getAttribute('aria-expanded')==='true')await progress.locator('.execution-progress__summary').click();
 await page.screenshot({path:path.join(evidence,name+'-completed-collapsed.png'),fullPage:false});
 await progress.locator('.execution-progress__summary').click();
 liveObservations.completedProgress=await progress.innerText();
 const before=await page.locator('.message-list').innerText();
 await page.screenshot({path:path.join(evidence,name+'-completed-expanded.png'),fullPage:false});
 await page.reload({waitUntil:'networkidle'});await open();
 const after=await page.locator('.message-list').innerText();
 const historyProgress=page.locator('.message-anchor').last().locator('.execution-progress');
 await historyProgress.waitFor();
 if(await historyProgress.locator('.execution-progress__summary').getAttribute('aria-expanded')!=='true')await historyProgress.locator('.execution-progress__summary').click();
 await historyProgress.scrollIntoViewIfNeeded();
 liveObservations.refreshedProgress=await historyProgress.innerText();
 liveObservations.historyProgressMatches=liveObservations.completedProgress===liveObservations.refreshedProgress;
 liveObservations.transientVerifiedSectionsAfterRefresh=await page.locator('.verified-sections').count();
 await page.screenshot({path:path.join(evidence,name+'-history.png'),fullPage:false});
 if(!guard?.finished_before_stop)throw new Error('Late result retained but not accepted');
 const ledger=JSON.parse(fs.readFileSync(ledgerPath,'utf8'));ledger.status='awaiting_content_review';ledger.business_requests.find(x=>x.name===name).status='completed_transport';fs.writeFileSync(ledgerPath,JSON.stringify(ledger,null,2));
 const result={entry:'ordinary employee browser send button',input,seconds:requestSeconds,first_result_seconds:firstAnswerSeconds,first_result_note:'First answer/table/view/verified section; excludes task_progress.',uiAndRefreshSeconds:(Date.now()-started)/1000,status:response.status(),events,before,after,scrollAfterUser,scrollAfterCompletion,liveObservations,errors};
 fs.writeFileSync(path.join(evidence,name+'.json'),JSON.stringify(result,null,2));
 console.log(JSON.stringify({case:name,eventTypes:[...new Set(events.map(event=>event.type))],errors,scrollAfterUser,scrollAfterCompletion}));
} catch(error) {
 if(capturedInput){
  const events=capturedRaw.split(/\r?\n/).filter(line=>line.startsWith('data: ')).flatMap(line=>{try{return [JSON.parse(line.slice(6))];}catch{return [];}});
  fs.writeFileSync(path.join(evidence,name+'.json'),JSON.stringify({entry:'ordinary employee browser send button',input:capturedInput,seconds:((captureEnded??Date.now())-captureStarted)/1000,timing_note:captureEnded?'Client request wall time.':'Stream end not captured; elapsed until inspection failure.',first_result_seconds:firstAnswerSeconds,status:200,events,liveObservations,browserInspectionError:String(error)},null,2));
 }
 if(diagnosticPage){
  await diagnosticPage.screenshot({path:path.join(evidence,name+'-ui-failure.png'),fullPage:true}).catch(()=>{});
  fs.writeFileSync(path.join(evidence,name+'-ui-failure.json'),JSON.stringify({error:String(error),errors:diagnosticErrors,url:diagnosticPage.url(),body:await diagnosticPage.locator('body').innerText().catch(()=>''),textareas:await diagnosticPage.locator('textarea').evaluateAll(elements=>elements.map(element=>({label:element.getAttribute('aria-label'),placeholder:element.getAttribute('placeholder')}))).catch(()=>[])},null,2));
 }
 throw error;
} finally {if(guard&&!guard.request_finished_utc&&cancelGuard)await cancelGuard('browser inspection failed before stream completion');
 clearTimeout(guardTimer);saveGuard();await browser.close();}
