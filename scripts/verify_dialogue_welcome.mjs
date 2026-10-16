// Real conversation workspace; synthetic state only, no model/business writes.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync, unlinkSync } from 'node:fs';

const harness=readFileSync(new URL('./verify_theme_suite.mjs',import.meta.url),'utf8');
const boundary=harness.indexOf('const checks = [];');
assert(boundary>0,'Shared isolated UI harness must exist');
const temporary=new URL('./.dialogue-welcome-check.mjs',import.meta.url);
writeFileSync(temporary,harness.slice(0,boundary)
  .replace('logs/theme-suite-ui-20260911','artifacts/dialogue-welcome-20261016')+String.raw`
const errors=[],writes=[],checks=[];
try {
  await server.listen();
  const origin='http://127.0.0.1:'+server.httpServer.address().port;
  browser=await chromium.launch({headless:true,executablePath:process.env.UI_BROWSER_PATH||
    (process.platform==='darwin'?'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome':chromium.executablePath())});
  const page=await browser.newPage({viewport:{width:1680,height:1050},reducedMotion:'reduce'});
  page.on('pageerror',error=>errors.push(error.message));
  await page.route('**/*',async route=>{
    const url=new URL(route.request().url()),method=route.request().method();
    if(url.origin!==origin)return route.abort();
    if(!url.pathname.startsWith('/api/'))return route.continue();
    if(!['GET','HEAD'].includes(method)){writes.push(method+' '+url.pathname);return route.abort();}
    if(url.pathname==='/api/model-access/v1/availability')return route.fulfill({json:{
      contract_version:'model-access.v1',availability_revision:'synthetic-only',
      methods:['intranet','cloud','web_search'].map(answer_method=>({answer_method,available:false,
        reason_code:'network_modes_unavailable',recipients:[],model_summary:[]})),
    }});
    const fixture=fixtureFor(url.pathname+url.search,method);
    return route.fulfill({status:fixture===undefined?503:200,json:fixture??{detail:'示例服务未连接'}});
  });
  mkdirSync(output,{recursive:true});
  await page.goto(origin+'/__theme-suite?route=/dialogue');
  await page.locator('.message--assistant').first().waitFor();
  await page.evaluate(()=>{
    const d=window.themeTest.dialogue;
    d.messagesBySession[d.sessionId]=[];
    document.documentElement.dataset.colorTheme='apricot';
  });
  await page.getByRole('heading',{name:'今天想解决什么问题？'}).waitFor();
  const input=page.getByRole('combobox',{name:'输入对话问题'});
  assert.equal(await page.locator('.welcome-scope').count(),0);
  assert(await page.locator('.welcome-logo').evaluate(el=>el.complete&&el.naturalWidth>0));
  assert.equal(await page.locator('.eyebrow').count(),0);
  for(const width of [1440,1680,1920,390,320]){
    await page.setViewportSize({width,height:width<600?900:1050});
    await page.waitForFunction(()=>document.querySelector('.dialogue-main').clientWidth>innerWidth*.5);
    const geometry=await page.evaluate(()=>{
      const main=document.querySelector('.dialogue-main').getBoundingClientRect();
      const composer=document.querySelector('.empty-dialogue-composer').getBoundingClientRect();
      return {width:innerWidth,total:document.documentElement.scrollWidth,composer:composer.width,
        main:main.width,left:composer.left,mainLeft:main.left,mainRight:main.right,right:composer.right};
    });
    assert(geometry.total<=width+1,JSON.stringify(geometry));
    assert(geometry.composer<=861&&geometry.composer>180,JSON.stringify(geometry));
    assert(geometry.left>=geometry.mainLeft&&geometry.right<=geometry.mainRight,JSON.stringify(geometry));
    assert(Math.abs((geometry.left+geometry.right)/2-(geometry.mainLeft+geometry.mainRight)/2)<2,JSON.stringify(geometry));
    assert.equal(await input.isVisible(),true);
    if(width>=1440){
      const rail=await page.locator('.session-rail').boundingBox();
      assert(Math.abs(rail.x+rail.width-geometry.mainLeft)<1,'History and content must meet without a spacer strip');
      assert.equal(await page.locator('.session-rail').evaluate(el=>getComputedStyle(el).borderRightWidth),'1px');
    }
    await page.screenshot({path:path.join(output,'welcome-'+width+'.png'),fullPage:true});
    if(width===1680)await page.locator('.dialogue-main').screenshot({path:path.join(output,'welcome-focus.png')});
    checks.push(geometry);
  }
  await page.setViewportSize({width:1440,height:900});
  await page.getByRole('button',{name:'展开侧边栏',exact:true}).click();
  await page.getByRole('button',{name:'折叠侧边栏',exact:true}).waitFor();
  const primary=page.locator('.primary-rail-resizer');
  await primary.hover();
  const primaryBox=await primary.boundingBox();
  const primaryBefore=await page.locator('.sidebar').evaluate(el=>el.getBoundingClientRect().width);
  await page.mouse.move(primaryBox.x+4,primaryBox.y+100);await page.mouse.down();
  await page.mouse.move(primaryBox.x+28,primaryBox.y+100);await page.mouse.up();
  await page.waitForFunction(expected=>document.querySelector('.sidebar').getBoundingClientRect().width===expected,primaryBefore+24);
  assert.equal(await page.locator('.sidebar').evaluate(el=>getComputedStyle(el).borderRightWidth),'1px');
  const boundaries=await page.evaluate(()=>({
    right:document.querySelector('.sidebar').getBoundingClientRect().right,
    left:document.querySelector('.main-panel').getBoundingClientRect().left,
  }));
  assert(Math.abs(boundaries.right-boundaries.left)<1,'The primary sidebar must have no spacer strip');
  const separator=page.locator('.workspace-rail-resizer');
  await separator.hover();
  const handle=await separator.boundingBox();
  const before=await page.locator('.session-rail').evaluate(el=>el.getBoundingClientRect().width);
  await page.mouse.move(handle.x+handle.width/2,handle.y+80);
  await page.mouse.down();await page.mouse.move(handle.x+handle.width/2+24,handle.y+80);await page.mouse.up();
  await page.waitForFunction(expected=>document.querySelector('.session-rail').getBoundingClientRect().width===expected,before+24);
  await page.getByRole('button',{name:'收起对话历史',exact:true}).click();
  await page.locator('.session-rail.is-collapsed').waitFor();
  assert.equal(await page.locator('.session-list').isVisible(),false);
  await page.screenshot({path:path.join(output,'history-collapsed.png'),fullPage:true});
  await page.reload();await page.locator('.session-rail.is-collapsed').waitFor();
  await page.evaluate(()=>{const d=window.themeTest.dialogue;d.messagesBySession[d.sessionId]=[];});
  await page.getByRole('button',{name:'展开对话历史',exact:true}).click();
  await page.waitForFunction(expected=>document.querySelector('.session-rail').getBoundingClientRect().width===expected,before+24);
  await separator.hover();
  let edge=await separator.boundingBox();
  await page.mouse.move(edge.x+4,edge.y+80);await page.mouse.down();
  await page.mouse.move(edge.x-300,edge.y+80);await page.mouse.up();
  await page.locator('.session-rail.is-collapsed').waitFor();
  await separator.hover();edge=await separator.boundingBox();
  await page.mouse.move(edge.x+4,edge.y+80);await page.mouse.down();
  await page.mouse.move(edge.x+204,edge.y+80);await page.mouse.up();
  await page.waitForFunction(()=>document.querySelector('.session-rail').getBoundingClientRect().width===260);
  await separator.focus();for(let n=0;n<5;n++)await page.keyboard.press('ArrowLeft');
  await page.locator('.session-rail.is-collapsed').waitFor();
  await page.keyboard.press('ArrowRight');
  await page.waitForFunction(()=>document.querySelector('.session-rail').getBoundingClientRect().width===196);
  await page.setViewportSize({width:390,height:500});
  await page.getByRole('heading',{name:'今天想解决什么问题？'}).scrollIntoViewIfNeeded();
  await page.screenshot({path:path.join(output,'welcome-short-screen.png'),fullPage:true});
  await input.fill('帮我整理这份资料');
  assert.equal(await page.getByRole('button',{name:'发送消息',exact:true}).isEnabled(),true);
  await input.fill('/'); await page.getByRole('region',{name:'技能提问快捷入口'}).waitFor();
  await input.press('Escape'); assert.equal(await page.locator('.skill-menu').count(),0);
  await input.fill('');
  await page.locator('.answer-method-picker summary').click();
  await page.getByText('回答方式切换未开放。',{exact:true}).waitFor();
  await page.locator('.answer-method-picker summary').press('Escape');
  assert.equal(await page.locator('.answer-method-picker').evaluate(el=>el.open),false);
  await page.evaluate(()=>{window.themeTest.dialogue.networkError='示例错误：暂时无法确认回答方式';});
  await page.getByRole('alert').filter({hasText:'示例错误'}).waitFor();
  await page.getByRole('button',{name:'重试',exact:true}).waitFor();
  await page.evaluate(()=>{window.themeTest.dialogue.networkError='';window.themeTest.auth.accessContext.capabilities=[];});
  await page.getByText('当前账号尚未开放知识查询或经营分析能力，请联系管理员核对角色与资源授权。',{exact:true}).first().waitFor();
  assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
  console.log(JSON.stringify({checks,errors,writes,output}));
} finally {if(browser)await browser.close();await server.close();}
`);
try {await import(temporary.href);}finally {unlinkSync(temporary);}
