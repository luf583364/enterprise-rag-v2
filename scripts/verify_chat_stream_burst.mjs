// Exercise the real DialogueView, dialogue store, business adapter and SSE client.
// All API traffic is isolated; the server deliberately writes the answer in one burst.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync,unlinkSync} from 'node:fs';

const harness=readFileSync(new URL('./verify_theme_suite.mjs',import.meta.url),'utf8');
const boundary=harness.indexOf('const checks = [];');
assert(boundary>0);
const temporary=new URL('./.chat-stream-burst-check.mjs',import.meta.url);
const middleware=String.raw`
      vite.middlewares.use('/api/chat',async(req,res)=>{
        let raw='';for await(const chunk of req)raw+=chunk;
        const request=JSON.parse(raw),table=request.message.includes('对照');
        assert.equal(request.stream,true);
        const send=(type,body)=>res.write('event: '+type+'\ndata: '+JSON.stringify({type,...body})+'\n\n');
        res.writeHead(200,{'Content-Type':'text/event-stream','Cache-Control':'no-cache','X-Accel-Buffering':'no'});
        send('start',{request_id:'burst-request',session_id:request.session_id,timestamp:'2026-10-16T02:00:00Z'});
        send('route',{route:'doc',reason:'multi_goal_delivery_v1',flags:{}});
        const text=table
          ?'### 查询结果\n\n| 查询主体 | 核验结果 | 资料与时间限制 |\n| --- | --- | --- |\n| 示例甲公司 | 这是第一家公司的已核验示例结果，不与另一家公司混合。 | 仅描述所引资料。 |\n| 示例乙公司 | 这是第二家公司的独立结果，保留原文和引用的对应关系。 | 资料时间未核实。 |'
          :'### 示例公司介绍\n\n根据示例资料，该公司从事聚丙烯相关业务，以下内容仅用于验证介绍类回答的正文与流式阅读方式。资料中的每项描述保持原有顺序，不根据页面展示补充事实或扩大结论。\n\n该公司拥有生产、仓储与销售等相关业务；实际经营情况需要结合最新的授权资料核验，本段是合成界面样本，不是真实企业信息。\n\n> 业务日期未审核：仅描述所引文档内容，不代表当前状态或政策有效性。';
        answers.push(text);
        for(let offset=0;offset<text.length;offset+=64)send('answer_delta',{content:text.slice(offset,offset+64)});
        send('citations',{items:[]});
        send('done',{request_id:'burst-request',latency_ms:49250});
        res.end();
      });
`;
writeFileSync(temporary,harness.slice(0,boundary)
  .replace('logs/theme-suite-ui-20260911','logs/chat-stream-burst-20261016')
  .replace("      vite.middlewares.use('/__theme-suite'",middleware+"      vite.middlewares.use('/__theme-suite'")+String.raw`
const answers=[],errors=[],writes=[],checks=[];
try{
  await server.listen();const origin='http://127.0.0.1:'+server.httpServer.address().port;
  browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
  const page=await browser.newPage({viewport:{width:1680,height:1050}});
  page.on('pageerror',error=>errors.push(error.message));
  await page.route('**/*',async route=>{
    const url=new URL(route.request().url()),method=route.request().method();
    if(url.origin!==origin)return route.abort();
    if(url.pathname==='/api/chat')return route.continue();
    if(!url.pathname.startsWith('/api/'))return route.continue();
    if(!['GET','HEAD'].includes(method))writes.push(method+' '+url.pathname);
    if(url.pathname==='/api/model-access/v1/availability')return route.fulfill({status:503,json:{detail:'feature disabled: FF_V2_NETWORK_MODES_V1'}});
    if(url.pathname.endsWith('/memory-capability'))return route.fulfill({json:{
      session_id:url.pathname.split('/')[3],enabled:true,mode:'primary',session_revision:2,
      turn_state:'ready',client_history_required:false,client_message_writes_allowed:false,expected_revision_required:true,
    }});
    const data=url.pathname.endsWith('/messages')?[]:fixtureFor(url.pathname+url.search,method);
    return route.fulfill({status:data===undefined?503:200,json:data??{detail:'Synthetic fixture unavailable'}});
  });
  mkdirSync(output,{recursive:true});
  await page.goto(origin+'/__theme-suite?route=/dialogue');
  await page.waitForFunction(()=>window.themeTest?.dialogue.networkState==='off'&&window.themeTest.sessions.activeDialogueSessionId.startsWith('example-session-'));
  for(const table of [false,true]){
    await page.evaluate(table=>{
      const store=window.themeTest.dialogue;
      window.burstCheck={samples:[],done:false};
      const sample=()=>{
        const message=store.messages.at(-1);
        if(message?.role==='assistant')window.burstCheck.samples.push({time:performance.now(),length:message.content.length,status:message.status,dom:document.querySelector('.message--assistant:last-of-type .safe-markdown')?.textContent.length??0,rows:document.querySelectorAll('.message--assistant:last-of-type tbody tr').length});
        if(!window.burstCheck.done)requestAnimationFrame(sample);
      };
      requestAnimationFrame(sample);
      store.sendMessage(table?'对照查询示例公司':'介绍一下示例公司').then(accepted=>{window.burstCheck.accepted=accepted;window.burstCheck.done=true;});
    },table);
    await page.waitForFunction(()=>window.burstCheck.done);
    const result=await page.evaluate(()=>({
      ...window.burstCheck,content:window.themeTest.dialogue.messages.at(-1).content,
      status:window.themeTest.dialogue.messages.at(-1).status,
    }));
    assert(result.accepted,'The actual store must accept the turn');
    assert.equal(result.status,'complete');
    assert.equal(result.content,answers.at(-1),'Final text must be lossless');
    const partial=result.samples.filter(s=>s.status==='streaming'&&s.length>0&&s.length<result.content.length&&s.dom>0);
    const duration=partial.length?partial.at(-1).time-partial[0].time:0;
    checks.push({mode:table?'table':'introduction',characters:result.content.length,partialPaints:partial.length,revealMs:Math.round(duration)});
    if(table){
      assert(result.samples.some(s=>s.status==='streaming'&&s.rows===1),'A committed table row must render before the final row and done');
      assert.equal(await page.locator('.message--assistant').last().locator('tbody tr').count(),2);
    }
    else assert.equal(await page.locator('.message--assistant').last().locator('table').count(),0);
    await page.screenshot({path:path.join(output,(table?'table':'intro')+'.png')});
  }
  assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
  writeFileSync(path.join(output,'checks.json'),JSON.stringify({checks,errors,writes,scope:'production DialogueView and store; synthetic HTTP SSE written in one burst'},null,2));
  console.log(JSON.stringify({checks,errors,writes,output},null,2));
  if(process.argv.includes('--assert-visible'))assert(checks.every(c=>c.partialPaints>=5&&c.revealMs>=400),'Short answers must visibly grow, even when all SSE events arrive together');
}finally{if(browser)await browser.close();await server.close();}
`);
try{await import(temporary.href);}finally{unlinkSync(temporary);}
