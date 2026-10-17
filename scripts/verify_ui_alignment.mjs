// Real Vue routes with isolated synthetic data; never authenticates or writes business data.
import assert from 'node:assert/strict';
import {readFileSync, writeFileSync, unlinkSync} from 'node:fs';

const harness=readFileSync(new URL('./verify_theme_suite.mjs',import.meta.url),'utf8');
const boundary=harness.indexOf('const checks = [];');
assert(boundary>0);
const temporary=new URL('./.ui-alignment-check.mjs',import.meta.url);
const phase=process.argv[2]||'before';
const personnelOnly=process.argv.includes('--personnel');
assert(['before','after'].includes(phase));
writeFileSync(temporary,harness.slice(0,boundary)
  .replace('logs/theme-suite-ui-20260911',(personnelOnly?'logs/personnel-table-alignment-20261016/':'logs/ui-alignment-20261016/')+phase)+String.raw`
const observations=[],errors=[],writes=[],unavailable=new Set();
const personnelOnly=`+JSON.stringify(personnelOnly)+String.raw`;
const routes=personnelOnly?['/admin/users']:['/','/knowledge','/knowledge?kb=example-policy','/dialogue','/business','/attachments',
  ...[...readFileSync(path.join(root,'apps/web/src/modules/console/routes.ts'),'utf8').matchAll(/"(\/admin\/[^\"]+)":\s*(?:\(\)|\n)/g)].map(m=>m[1]),
  '/admin/profile','/login','/change-password'];
const at='2026-10-16T00:00:00Z';
const roles=['示例管理员','示例分析人员','示例只读人员'].map((name,index)=>({id:'example-role-'+index,key:['admin','analyst','viewer'][index],name,
  description:'仅用于页面检查的合成角色说明。',type:'BUILTIN',status:'ACTIVE',protected:true,version:1,
  capability_count:3,member_count:index+1,created_by:'example-operator',created_at:at,updated_at:at,
  actions:Object.fromEntries(['edit','activate','deactivate','set_capabilities'].map(action=>[action,{allowed:false,reason:'示例内置角色'}]))}));
const catalog=capabilities.slice(0,3).map(key=>({key,module:'identity',name:'示例权限',description:'仅用于界面检查',risk_level:'LOW',builtin:true}));
try {
  await server.listen();
  const origin='http://127.0.0.1:'+server.httpServer.address().port;
  browser=await chromium.launch({headless:true,executablePath:process.env.UI_BROWSER_PATH||'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
  const page=await browser.newPage({viewport:{width:1680,height:1050},reducedMotion:'reduce'});
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',async route=>{
    const url=new URL(route.request().url()),method=route.request().method();
    if(url.origin!==origin)return route.abort();
    if(!url.pathname.startsWith('/api/'))return route.continue();
    if(!['GET','HEAD'].includes(method)){writes.push(method+' '+url.pathname);return route.fulfill({status:403,json:{detail:'UI checks forbid writes'}});}
    let body=fixtureFor(url.pathname+url.search,method);
    if(url.pathname==='/api/admin/roles')body={items:roles};
    if(url.pathname==='/api/admin/capabilities')body=catalog;
    const role=url.pathname.match(/^\/api\/admin\/roles\/(example-role-\d+)(?:\/(capabilities|users))?$/);
    if(role){const item=roles.find(r=>r.id===role[1]);body=role[2]==='capabilities'?{role:item,capabilities:catalog}:role[2]==='users'?{items:[],total:0}:item;}
    if(body===undefined)unavailable.add(url.pathname);
    return route.fulfill({status:body===undefined?503:200,json:body??{detail:'未提供此接口的合成数据；用于检查不可用状态。'}});
  });
  mkdirSync(output,{recursive:true});
  await page.goto(origin+'/__theme-suite?route=/');
  await page.locator('.app-shell').waitFor();
  async function inspect(route,width,state='page') {
    if(route==='/admin/users'&&state==='page')await page.locator('.directory tbody .person').first().waitFor();
    await page.waitForTimeout(240);
    await page.waitForFunction(()=>!document.querySelector('button[aria-busy="true"]'),undefined,{timeout:8000});
    const geometry=await page.evaluate(()=>{
      const visible=el=>el.getClientRects().length&&getComputedStyle(el).visibility!=='hidden';
      const rect=el=>{const r=el.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height};};
      const buttons=[...document.querySelectorAll('.page-header .actions button,.page-head button,.head-actions button,.toolbar button,.filters button')]
        .filter(visible).map(el=>{
          const svg=el.querySelector('svg'),b=rect(el),s=svg?rect(svg):null;
          return {text:el.innerText.trim(),class:el.className,...b,display:getComputedStyle(el).display,
            iconOffset:s?Math.abs((s.y+s.height/2)-(b.y+b.height/2)):null};
        });
      const groups=[...document.querySelectorAll('.toolbar,.filter-bar,.filters,.filter-row,.head-actions,.page-header .actions')].filter(visible).map(el=>({
        class:el.className,...rect(el),controls:[...el.querySelectorAll('input:not([type=checkbox]):not([type=radio]),select,button')].filter(visible)
          .map(c=>({tag:c.tagName,label:c.getAttribute('aria-label')||c.getAttribute('placeholder')||c.innerText.trim(),...rect(c)})),
      }));
      const headings=[...document.querySelectorAll('h1')].filter(visible).map(el=>({text:el.textContent,...rect(el),font:getComputedStyle(el).fontSize}));
      const headers=[...document.querySelectorAll('.page-header')].filter(visible).map(el=>{
        const title=el.querySelector('h1'),subtitle=el.querySelector('.subtitle'),crumb=el.querySelector('.crumb');
        return {title:title?rect(title):null,subtitle:subtitle?rect(subtitle):null,crumb:crumb?rect(crumb):null};
      });
      const statePanels=[...document.querySelectorAll('.state-panel')].filter(visible).map(el=>({
        children:[...el.children].filter(visible).map(rect),display:getComputedStyle(el).display,
      }));
      const filterRows=[...document.querySelectorAll('.toolbar,.filters')].filter(visible).map(el=>
        [...el.querySelectorAll(':scope > button,:scope > select,:scope > .search,.app-select__trigger,.date-picker__trigger,input:not([type=checkbox]):not([type=radio])')]
          .filter(c=>visible(c)&&!c.matches('.search input')).map(rect));
      const composer=document.querySelector('.business-composer'),workspace=document.querySelector('.business-workspace');
      const business=composer&&workspace?{composer:rect(composer),workspace:rect(workspace)}:null;
      const metricValues=[...document.querySelectorAll('.metric .value')].filter(visible).map(el=>({text:el.textContent,width:el.clientWidth,scroll:el.scrollWidth}));
      const stage=document.querySelector('.route-stage');
      const table=document.querySelector('.user-page .directory table');
      const tableAlignment=[];
      if(table){
        const textRect=el=>{const range=document.createRange();range.selectNodeContents(el);return range.getBoundingClientRect();};
        const columns=[...table.querySelectorAll('thead th')];
        for(const row of table.querySelectorAll('tbody tr')){
          if(row.cells.length!==columns.length)continue;
          const targets=['.person strong','.role-badges > span','.department-cell > span','.status',null,'.action-group'];
          columns.forEach((header,index)=>{
            const h=textRect(header.querySelector('span')||header),cell=row.cells[index];
            if(index===5){
              const controls=[...cell.querySelectorAll('.action-group button')].map(el=>el.getBoundingClientRect());
              if(controls.length)tableAlignment.push({column:header.textContent,axis:'center',delta:Math.abs(h.x+h.width/2-(controls[0].left+controls.at(-1).right)/2)});
            }else{
              const target=targets[index]?cell.querySelector(targets[index]):cell;
              if(target){const body=index===0||index===4?textRect(target):target.getBoundingClientRect();tableAlignment.push({column:header.textContent,axis:'left',delta:Math.abs(h.left-body.left)});}
            }
          });
        }
      }
      return {width:innerWidth,documentWidth:document.documentElement.scrollWidth,stageWidth:stage?.clientWidth,stageScroll:stage?.scrollWidth,headings,headers,statePanels,filterRows,business,metricValues,buttons,groups,tableAlignment};
    });
    const name=(route==='/'?'home':route.replaceAll('/','-').replaceAll('?','-').replaceAll('=','-').replace(/^-/,''))+'-'+width+'-'+state;
    await page.screenshot({path:path.join(output,name+'.png')});
    observations.push({route,state,...geometry});
  }
  for(const width of `+(phase==='after'?'[1440,1680,1920,390]':'[1680,390]')+String.raw`){
    await page.setViewportSize({width,height:width===390?960:1050});
    for(const route of routes){
      await page.evaluate(async route=>{await window.themeTest.router.push(route);},route);
      if(route.includes('/knowledge?kb=')){
        await page.goto(origin+'/__theme-suite?route='+encodeURIComponent(route));
        await page.locator('.detail-title h1').waitFor();
      }
      await inspect(route,width);
    }
  }
  if(!personnelOnly){
  await page.setViewportSize({width:1680,height:1050});
  await page.evaluate(async()=>{await window.themeTest.router.push('/admin/users');});
  await page.getByRole('button',{name:'新增人员',exact:true}).click();
  await inspect('/admin/users',1680,'editor');
  await page.getByRole('button',{name:'取消',exact:true}).click();
  await page.evaluate(async()=>{await window.themeTest.router.push('/admin/roles');});
  await page.getByRole('button',{name:'创建自定义角色',exact:true}).click();
  await inspect('/admin/roles',1680,'editor');
  }
  const report={phase:`+JSON.stringify(phase)+String.raw`,routes,observations,errors,writes,unavailable:[...unavailable],scope:'isolated Vue components, synthetic or unavailable states; no live business calls'};
  writeFileSync(path.join(output,'observations.json'),JSON.stringify(report,null,2));
  console.log(JSON.stringify({phase:report.phase,routes:routes.length,captures:observations.length,
    page_overflows:observations.filter(x=>x.documentWidth>x.width+1||x.stageScroll>x.stageWidth+1).map(x=>({route:x.route,width:x.width,document:x.documentWidth,stage:x.stageScroll})),
    misaligned_icons:observations.filter(x=>x.width===1680).flatMap(x=>x.buttons.filter(b=>b.iconOffset>2).map(b=>({route:x.route,text:b.text,offset:b.iconOffset,display:b.display}))),
    errors,writes,unavailable_count:unavailable.size,output},null,2));
  assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
  if(report.phase==='after')for(const view of observations){
    if(view.route==='/admin/users'&&view.state==='page')assert(view.tableAlignment.length>=6,'Personnel fixture must contain measurable rows');
    assert(view.documentWidth<=view.width+1&&(view.stageWidth===undefined||view.stageScroll<=view.stageWidth+1),view.route+': page overflow at '+view.width);
    for(const value of view.metricValues)assert(value.scroll<=value.width+1,view.route+': metric value is clipped: '+value.text);
    for(const column of view.tableAlignment)assert(column.delta<1,view.route+': '+column.column+' header/body '+column.axis+' alignment at '+view.width+'px: '+column.delta);
    for(const header of view.headers){
      if(header.title&&header.subtitle)assert(Math.abs(header.title.x-header.subtitle.x)<1,view.route+': title/description alignment');
      if(header.title&&header.crumb)assert(Math.abs(header.title.x-header.crumb.x)<1,view.route+': title/breadcrumb alignment');
    }
    for(const state of view.statePanels)for(let i=1;i<state.children.length;i++){
      const a=state.children[i-1],b=state.children[i];
      assert(b.y-(a.y+a.height)<=24,view.route+': disconnected state message/action');
    }
    for(const row of view.filterRows)if(row.length>1){
      assert(Math.max(...row.map(r=>r.height))-Math.min(...row.map(r=>r.height))<=1,view.route+': filter control heights');
    }
    if(view.business){
      const {composer:c,workspace:w}=view.business;
      assert(Math.abs(c.x-w.x)<1&&Math.abs(c.x+c.width-w.x-w.width)<1,'Business composer and content must align');
      assert(c.x>=0&&c.x+c.width<=view.width+1,'Business composer must not be clipped');
    }
  }
  console.log('Alignment checks passed: '+report.phase);
} finally {if(browser)await browser.close();await server.close();}
`);
try {await import(temporary.href);} finally {unlinkSync(temporary);}
