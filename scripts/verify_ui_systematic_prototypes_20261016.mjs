// Offline design candidates only; does not load the application or its services.
import assert from 'node:assert/strict';
import {mkdirSync,readFileSync,readdirSync,writeFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {chromium} from '../apps/web/node_modules/@playwright/test/index.mjs';
const root=fileURLToPath(new URL('../',import.meta.url));
const design=path.join(root,'docs/design/ui-systematic-20261016');
const output=path.join(design,'renders');mkdirSync(output,{recursive:true});
const candidates=readdirSync(path.join(design,'design-demos')).filter(name=>/^[abc]-.*\.html$/.test(name));
assert.equal(candidates.length,3,'Need three independent design candidates');
const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
const errors=[],network=[],observations=[],controls=[],flows=[];
try{
 for(const name of candidates){
  const file=path.join(design,'design-demos',name),id=name[0];
  const html=readFileSync(file,'utf8');assert(html.includes('data:image/png;base64,'),'Real embedded logo required');
  const page=await browser.newPage({viewport:{width:1680,height:1050},reducedMotion:'reduce'});
  page.on('pageerror',error=>errors.push({file:name,message:error.message}));
  await page.route(/^https?:\/\//,route=>{network.push(route.request().url());return route.abort()});
  for(const width of [1440,1680,1920,2560,3840]){
   await page.setViewportSize({width,height:width===1440?900:width===1680?1050:Math.round(width*9/16)});
   await page.goto(pathToFileURL(file).href);await page.waitForTimeout(120);
   for(const view of ['chat','people','roles']){
    const nav=page.locator(`button[data-page="${view}"],a[data-page="${view}"],button[data-route="${view}"],a[data-route="${view}"]`).first();
    await nav.click();
    await page.waitForTimeout(100);
    const geometry=await page.evaluate(()=>{
     const visible=el=>el.getClientRects().length&&getComputedStyle(el).visibility!=='hidden';
     const elements=[...document.querySelectorAll('button,input,select,textarea,a,summary')].filter(visible);
     return {width:innerWidth,scrollWidth:document.documentElement.scrollWidth,
      headings:[...document.querySelectorAll('h1,h2,h3')].filter(visible).map(el=>el.textContent.trim()),
      smallText:[...document.querySelectorAll('p,small,td,th,label,button,summary')].filter(visible).filter(el=>parseFloat(getComputedStyle(el).fontSize)<12).map(el=>el.textContent.trim().slice(0,60)),
      unnamedButtons:elements.filter(el=>el.tagName==='BUTTON'&&!(el.innerText.trim()||el.getAttribute('aria-label')||el.getAttribute('title'))).length,
      controls:elements.map(el=>({tag:el.tagName,id:el.id,text:el.innerText.trim().slice(0,75),aria:el.getAttribute('aria-label'),placeholder:el.getAttribute('placeholder')}))};
    });
    const screenshot=`${id}-${view}-${width}.png`;
    await page.screenshot({path:path.join(output,screenshot)});
    observations.push({candidate:id,view,screenshot,...geometry});
    if(width===1680)controls.push({candidate:id,view,controls:geometry.controls});
   }
  }
  await page.setViewportSize({width:1680,height:1050});
  await page.goto(pathToFileURL(file).href);
  const go=async view=>{await page.locator(`button[data-page="${view}"],button[data-route="${view}"]`).first().click()};
  await go('people');
  await page.locator('#people-search').fill('no-matching-synthetic-user');
  const emptyText=(await page.locator('tbody:visible').allTextContents()).join(' ');
  assert(!emptyText.includes('示例用户'),'Filtering must remove unmatched people');
  await page.getByRole('button',{name:'清除条件',exact:true}).first().click();
  assert((await page.locator('tbody:visible').allTextContents()).join(' ').includes('示例用户 A'));
  const select=page.locator('#people-status');
  const disabledOption=await select.locator('option').evaluateAll(options=>options.find(x=>x.textContent==='已停用').value);
  await select.selectOption(disabledOption);
  const filtered=(await page.locator('tbody:visible').allTextContents()).join(' ');
  assert(filtered.includes('示例用户 C')&&!filtered.includes('示例用户 A'));
  await page.getByRole('button',{name:'清除条件',exact:true}).first().click();
  const archivedEdit=page.getByRole('button',{name:/^编辑\s*示例用户 D$/}).first();
  assert(await archivedEdit.isDisabled(),'Archived fixture must retain edit denial');
  const edit=page.getByRole('button',{name:/^编辑\s*示例用户 A$/}).first();
  const trigger=await edit.elementHandle();await edit.click();
  const dialog=page.getByRole('dialog');assert.equal(await dialog.count(),1);
  assert(await dialog.evaluate(el=>el.contains(document.activeElement)),'Focus must enter editor');
  assert(await dialog.evaluate(el=>Boolean(el.getAttribute('aria-label')||document.getElementById(el.getAttribute('aria-labelledby'))?.textContent)),'Dialog needs an accessible name');
  for(let step=0;step<12;step++){
   await page.keyboard.press(step<8?'Tab':'Shift+Tab');
   assert(await dialog.evaluate(el=>el.contains(document.activeElement)),`${id}: keep keyboard focus in editor, step ${step}`);
  }
  await page.screenshot({path:path.join(output,id+'-edit-dialog.png')});
  await page.keyboard.press('Escape');assert.equal(await page.locator('dialog[open]').count(),0);
  assert(await trigger.evaluate(el=>el===document.activeElement),'Return focus to edit trigger');
  await go('roles');
  for(const tab of ['permissions','members','details']){
   const button=page.locator(`#tab-${tab},#role-tab-${tab}`).first();await button.click();
   assert.equal(await button.getAttribute('aria-selected'),'true');
  }
  await go('chat');
  const source=page.locator(id==='a'?'#show-sources':id==='b'?'#source-toggle':'#show-sources');
  await source.click();
  await page.screenshot({path:path.join(output,id+'-sources.png')});
  const replay=page.locator(id==='a'?'#demo-button':'#replay');await replay.click();
  const samples=[];
  for(let sample=0;sample<10;sample++){
   samples.push((await page.locator(id==='a'?'#completion-status':id==='b'?'#stream-status':'.answer[aria-live]').textContent()).trim().slice(0,200));
   await page.waitForTimeout(350);
  }
  assert(new Set(samples).size>=2,'Simulated response must show changing progress/content');
  flows.push({candidate:id,checks:['search-empty','clear-filters','status-filter','archived-edit-denied','dialog-name','focus-enter','tab-containment','escape-close','focus-return','role-tabs','source-open','progressive-demo'],demoStates:[...new Set(samples)]});
  await page.close();
 }
 writeFileSync(path.join(output,'prototype-observations.json'),JSON.stringify({observations,errors,network,flows},null,2));
 const gallery=await browser.newPage({viewport:{width:1680,height:1050},reducedMotion:'reduce'});
 await gallery.goto(pathToFileURL(path.join(design,'index.html')).href);
 await gallery.waitForFunction(()=>[...document.images].every(image=>image.complete&&image.naturalWidth>0));
 await gallery.screenshot({path:path.join(output,'three-directions.png')});await gallery.close();
 console.log(JSON.stringify({screenshots:observations.length,interactionChecks:flows.reduce((sum,x)=>sum+x.checks.length,0),errors,network,
  overflow:observations.filter(x=>x.scrollWidth>x.width+1).map(x=>({candidate:x.candidate,view:x.view,width:x.width,scroll:x.scrollWidth})),
  smallText:observations.filter(x=>x.smallText.length).map(x=>({candidate:x.candidate,view:x.view,width:x.width,text:x.smallText})),flows}));
 assert.equal(errors.length,0);assert.equal(network.length,0);
 assert.equal(observations.filter(x=>x.scrollWidth>x.width+1).length,0,'Page-level overflow');
 assert.equal(observations.filter(x=>x.smallText.length).length,0,'Text below 12px');
}finally{await browser.close()}
