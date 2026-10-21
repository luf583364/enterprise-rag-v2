// Real Vue renderer and streamChat client against an isolated HTTP SSE fixture.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync,unlinkSync} from 'node:fs';

const harness=readFileSync(new URL('./verify_theme_suite.mjs',import.meta.url),'utf8');
const boundary=harness.indexOf('const checks = [];');
assert(boundary>0);
const temporary=new URL('./.chat-progress-ui-check.mjs',import.meta.url);
const fixture=`
const messages=ref([]),running=ref(false);
window.progressFixture={messages,running,received:0,async send(table){
  const {streamChat}=await import('/src/api/chat.ts');
  const assistant={id:'answer',role:'assistant',status:'streaming',content:'',citations:[],traceSnapshot:{startedAt:Date.now(),latencyMs:null}};
  messages.value=[{id:'question',role:'user',status:'complete',content:table?'对照查询两家公司':'介绍一下示例公司',citations:[]},assistant];
  running.value=true;this.received=0;
  await streamChat({message:table?'table':'intro',session_id:'ui-session',stream:true},{onEvent:event=>{
    const m=messages.value.at(-1);
    if(event.type==='start'){m.requestId=event.request_id;m.traceSnapshot.startedAt=Date.now();}
    if(event.type==='task_progress')m.executionProgress=event.progress;
    if(event.type==='answer_delta'){m.content+=event.content;this.received++;}
    if(event.type==='done'){m.status='complete';m.traceSnapshot.latencyMs=event.latency_ms;running.value=false;}
  }});
}};
router.addRoute({path:'/progress-check',component:{setup(){return()=>h(ChatContainer,{messages:messages.value,submitting:running.value});}}});
`;
const middleware=String.raw`
      vite.middlewares.use('/api/chat',async(req,res)=>{
        let raw='';for await(const chunk of req)raw+=chunk;
        const table=JSON.parse(raw).message==='table';
        const send=(type,body)=>res.write('event: '+type+'\ndata: '+JSON.stringify({type,...body})+'\n\n');
        res.writeHead(200,{'Content-Type':'text/event-stream','Cache-Control':'no-cache','X-Accel-Buffering':'no'});
        send('start',{request_id:'ui-request',session_id:'ui-session',timestamp:'2026-10-16T02:00:00Z'});
        let sequence=0;
        const progress=(phase,status='running')=>send('task_progress',{progress:{schema_version:'execution-task-progress.v2',request_id:'ui-request',agent_run_id:'ui-run',sequence:++sequence,plan_revision:1,phase,status,nodes:[{node_id:'step-0123456789abcdef',ordinal:1,status:phase==='execution'?'running':'completed'}]}});
        for(const phase of ['planning','execution','evidence','analysis']){progress(phase);await new Promise(resolve=>setTimeout(resolve,35));}
        await new Promise(resolve=>{releaseAnalysis=resolve;});
        progress('delivery');
        const text=table?'### 查询结果\n\n| 查询主体 | 核验结果 | 资料与时间限制 |\n| --- | --- | --- |\n| 示例甲公司 | 示例资料中的已核验内容，保持主体和引用相互对应。 | 仅代表所引资料记载。 |\n| 示例乙公司 | 第二家公司的独立结果，不与第一家公司混合。 | 资料时间未核实。 |':'### 示例公司介绍\n\n根据示例资料，该公司从事聚丙烯相关业务，以下内容仅用于验证介绍类回答的正文与流式阅读方式。资料中的每项描述保持原有顺序，不根据页面展示补充事实或扩大结论。\n\n该公司拥有生产、仓储与销售等相关业务；实际经营情况需要结合最新的授权资料核验，本段是合成界面样本，不是真实企业信息。\n\n> 业务日期未审核：仅描述所引文档内容，不代表当前状态或政策有效性。';
        for(let offset=0;offset<text.length;offset+=64){
          send('answer_delta',{content:text.slice(offset,offset+64)});
          if(offset===0)await new Promise(resolve=>{releaseText=resolve;});
          else await new Promise(resolve=>setTimeout(resolve,15));
        }
        progress('delivery','completed');send('done',{request_id:'ui-request',latency_ms:46470});res.end();
      });
`;
writeFileSync(temporary,harness.slice(0,boundary)
  .replace('logs/theme-suite-ui-20260911','logs/chat-progress-ui-20261016')
  .replace("import { createApp } from 'vue';","import { createApp,h,ref } from 'vue';\nimport ChatContainer from '/src/components/ChatContainer.vue';")
  .replace('await router.push(',fixture+'\nawait router.push(')
  .replace("      vite.middlewares.use('/__theme-suite'",middleware+"      vite.middlewares.use('/__theme-suite'")+String.raw`
let releaseAnalysis,releaseText;
const errors=[],writes=[],checks=[];
try{
  await server.listen();const origin='http://127.0.0.1:'+server.httpServer.address().port;
  browser=await chromium.launch({headless:true,executablePath:process.env.UI_BROWSER_PATH||'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
  const page=await browser.newPage({viewport:{width:1680,height:1050},reducedMotion:'reduce'});
  page.on('pageerror',error=>errors.push(error.message));
  await page.route('**/*',async route=>{
    const url=new URL(route.request().url()),method=route.request().method();
    if(url.origin!==origin)return route.abort();
    if(url.pathname==='/api/chat')return route.continue();
    if(!url.pathname.startsWith('/api/'))return route.continue();
    if(!['GET','HEAD'].includes(method))writes.push(method+' '+url.pathname);
    const data=fixtureFor(url.pathname+url.search,method);
    return route.fulfill({status:data===undefined?503:200,json:data??{detail:'Synthetic fixture unavailable'}});
  });
  mkdirSync(output,{recursive:true});
  await page.goto(origin+'/__theme-suite?route=/progress-check');await page.locator('.app-shell').waitFor();
  for(const table of [false,true]){
    await page.evaluate(table=>{window.progressFixture.send(table);},table);
    await page.getByText('正在分析并核验结论',{exact:true}).waitFor();
    assert((await page.locator('.assistant-thinking').textContent()).includes('正在处理'));
    assert.equal(await page.locator('.assistant-thinking canvas').getAttribute('data-orb-state'),'solving');
    assert.equal(await page.locator('.message-row--thinking details[open]').count(),1);
    assert.equal(await page.locator('.safe-markdown').count(),1); // User question only.
    await page.screenshot({path:path.join(output,(table?'table':'intro')+'-waiting.png')});
    releaseAnalysis();
    await page.waitForFunction(()=>window.progressFixture.received===1);
    await page.locator('.message--assistant .safe-markdown').waitFor();
    assert.equal(await page.evaluate(()=>window.progressFixture.running.value),true);
    assert.equal(await page.locator('.message--assistant .answer-footer').count(),0);
    await page.screenshot({path:path.join(output,(table?'table':'intro')+'-first-frame.png')});
    releaseText();
    await page.waitForFunction(()=>!window.progressFixture.running.value);
    assert.equal(await page.locator('.message--assistant .message__duration').textContent(),'用时 46 秒');
    assert.equal(await page.locator('.message--assistant details[open]').count(),0);
    if(table)assert.equal(await page.locator('.message--assistant tbody tr').count(),2);
    else{assert.equal(await page.locator('.message--assistant table').count(),0);assert((await page.locator('.message--assistant p').count())>=2);}
    for(const width of [1680,390]){
      await page.setViewportSize({width,height:1050});
      await page.waitForTimeout(250);
      const bounds=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth,chat:document.querySelector('.chat-scroll').clientWidth,total:document.querySelector('.chat-scroll').scrollWidth}));
      assert(bounds.scroll<=width+1&&bounds.total<=bounds.chat+1,JSON.stringify(bounds));
      await page.screenshot({path:path.join(output,(table?'table':'intro')+'-'+width+'.png')});
    }
    await page.setViewportSize({width:1680,height:1050});
    checks.push({mode:table?'comparison table':'introduction prose',visibleBeforeDone:true,seconds:'46',frames:await page.evaluate(()=>window.progressFixture.received)});
  }
  await page.evaluate(()=>{
    const f=window.progressFixture;
    f.messages.value=Array.from({length:10},(_,i)=>({id:'history-'+i,role:'assistant',status:'complete',content:'历史阅读样本。'.repeat(120),citations:[]}));
    f.messages.value.push({id:'resize-progress',role:'assistant',status:'streaming',content:'',citations:[],executionProgress:{schema_version:'execution-task-progress.v2',request_id:'resize',agent_run_id:'resize-run',sequence:1,plan_revision:1,phase:'execution',status:'running',nodes:[]}});
    f.running.value=true;
  });
  await page.waitForTimeout(300);
  const expand=()=>page.evaluate(()=>{const m=window.progressFixture.messages.value.at(-1);m.executionProgress={...m.executionProgress,sequence:m.executionProgress.sequence+1,nodes:Array.from({length:8},(_,i)=>({node_id:'step-'+i.toString(16).padStart(16,'0'),ordinal:i+1,status:'running'}))};});
  await expand();
  await page.waitForFunction(()=>{const el=document.querySelector('.chat-scroll');return el.scrollHeight-el.clientHeight-el.scrollTop<3;});
  await page.locator('.chat-scroll').evaluate(el=>{el.scrollTop=0;el.dispatchEvent(new Event('scroll'));});
  await expand();await page.waitForTimeout(250);
  assert.equal(await page.locator('.chat-scroll').evaluate(el=>el.scrollTop),0,'Progress must not interrupt reading older messages');
  checks.push('Expanded progress stays visible at the bottom; manual history reading is preserved');
  assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
  writeFileSync(path.join(output,'checks.json'),JSON.stringify({checks,errors,writes,scope:'synthetic HTTP SSE through production client and Vue components'},null,2));
  console.log(JSON.stringify({checks,errors,writes,output},null,2));
}finally{releaseAnalysis?.();releaseText?.();if(browser)await browser.close();await server.close();}
`);
try{await import(temporary.href);}finally{unlinkSync(temporary);}
