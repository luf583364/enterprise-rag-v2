// UI acceptance only: mounts real Vue pages against local, explicitly synthetic fixtures.
// No production authentication, business service, upload or data mutation is performed.
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from '../apps/web/node_modules/@playwright/test/index.mjs';
import { createServer } from '../apps/web/node_modules/vite/dist/node/index.js';
import { themeFixtureFor } from './fixtures/theme-consistency-api.mjs';
import { fixtureFor } from './fixtures/theme-suite-api.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = path.join(root, 'apps/web/.audit/theme-consistency-20261022/browser');
const capabilities = [...readFileSync(path.join(root, 'apps/web/src/types/identity.ts'), 'utf8')
  .matchAll(/\| "([a-z_.]+)"/g)].map(match => match[1]);
const entry = `
import { createApp } from 'vue';
import { getInstanceByDom } from 'echarts/core';
import { createPinia } from 'pinia';
import { createRouter, createMemoryHistory } from 'vue-router';
import AppShell from '/src/components/AppShell.vue';
import AppSelect from '/src/components/ui/AppSelect.vue';
import { consoleRoutes } from '/src/modules/console/routes.ts';
import { useAuthStore } from '/src/stores/auth.ts';
import { useSessionsStore } from '/src/stores/sessions.ts';
import { useDialogueStore } from '/src/stores/dialogue.ts';
import { initializeColorTheme } from '/src/composables/useColorTheme.ts';
import '/src/styles/tokens.css';
import '/src/styles/themes.css';
const router = createRouter({history:createMemoryHistory(), routes:[
 {path:'/',component:()=>import('/src/views/HomeView.vue')},
 {path:'/login',meta:{layout:'auth'},component:()=>import('/src/views/LoginView.vue')},
 {path:'/change-password',meta:{layout:'auth'},component:()=>import('/src/views/ChangePasswordView.vue')},
 {path:'/knowledge',component:()=>import('/src/views/KnowledgeView.vue')},
 {path:'/attachments',component:()=>import('/src/views/MyAttachmentsView.vue')},
 {path:'/sales-bi',component:()=>import('/src/views/SalesBiView.vue')},
 {path:'/logistics-bi',component:()=>import('/src/views/SalesBiView.vue'),props:{domain:'logistics'}},
 {path:'/foreign-trade',component:()=>import('/src/views/ForeignTradeView.vue')},
 {path:'/business',component:()=>import('/src/views/BusinessView.vue')},
 {path:'/dialogue',name:'dialogue',component:()=>import('/src/views/DialogueView.vue')},
 ...consoleRoutes]});
const pinia = createPinia();
const auth = useAuthStore(pinia);
auth.user={user_id:'theme-fixture-user',username:'ui-preview',display_name:'示例管理员',status:'ACTIVE',role:'admin',roles:[],must_change_password:false};
auth.initialized=true;
auth.accessContext={user_id:'theme-fixture-user',status:'ACTIVE',roles:[],capabilities:${JSON.stringify(capabilities)},authorization_revision:1};
initializeColorTheme();
await router.push(new URLSearchParams(location.search).get('route') || '/');
window.themeTest={router,auth,getInstanceByDom,sessions:useSessionsStore(pinia),dialogue:useDialogueStore(pinia)};
createApp(AppShell).use(pinia).use(router).component('AppSelect',AppSelect).mount('#app');
`;
const server = await createServer({
  root: path.join(root, 'apps/web'), mode:'test', cacheDir:path.join(output,'vite-cache'),
  define:{'import.meta.env.VITE_AI_CONSOLE_MOCK':'"true"'},
  server:{host:'127.0.0.1',port:0,open:false},
  plugins:[{
    name:'theme-suite-verification',
    resolveId(id){if(id==='virtual:theme-suite')return '\0theme-suite';},
    load(id){if(id==='\0theme-suite')return entry;},
    configureServer(vite){
      vite.middlewares.use('/__theme-suite',async(_req,res)=>{
        res.setHeader('Content-Type','text/html; charset=utf-8');
        res.end(await vite.transformIndexHtml('/__theme-suite',`<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>界面验收 · 示例数据</title><div id="app"></div><div style="position:fixed;top:14px;left:50%;transform:translateX(-50%);pointer-events:none;z-index:50;font:11px sans-serif;color:var(--c-text-sub)">界面验收 · 示例数据 · 未连接业务服务</div><script type="module" src="/@id/virtual:theme-suite"></script></html>`));
      });
    },
  }],
});
let browser;
const checks = [];
const failures = [];
try {
  await server.listen();
  const origin = 'http://127.0.0.1:'+server.httpServer.address().port;
  browser = await chromium.launch({headless:true,...(existsSync('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')?{executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'}:{})});
  const page = await browser.newPage({viewport:{width:1680,height:1050}});
  const pageErrors=[];
  page.on('pageerror',error=>pageErrors.push(error.message));
  const interceptedRequests=[];
  await page.route('**/*',async route=>{
    const url=new URL(route.request().url());
    if(url.origin!==origin)return route.abort();
    if(url.pathname.startsWith('/api/')){
      const method=route.request().method();
      interceptedRequests.push(method+' '+url.pathname);
      const fixture=themeFixtureFor(url.pathname, method, route.request().postDataJSON(), capabilities) ?? fixtureFor(url.pathname+url.search,method);
      return route.fulfill({status:fixture===undefined?503:200,contentType:'application/json',body:JSON.stringify(fixture??{detail:'UI verification: unavailable test service'})});
    }
    return route.continue();
  });
  mkdirSync(output,{recursive:true});

  await page.goto(origin+'/__theme-suite?route=/');
  await page.locator('.theme-picker__trigger').waitFor();
  const palettes=await page.evaluate(async()=>(await import('/src/composables/useColorTheme.ts')).COLOR_THEMES);
  const routes=['/','/dialogue','/knowledge','/attachments','/business','/sales-bi','/logistics-bi','/foreign-trade',
    ...await page.evaluate(()=>window.themeTest.router.getRoutes().map(r=>r.path).filter(p=>p.startsWith('/admin/')&&!p.includes(':')))];
  routes.push('/admin/data-services#catalog','/admin/data-services#mapping','/admin/data-services#detail','/admin/model-config#drawer','/knowledge#detail','/admin/profile#password','/admin/report-schedules#create','/admin/roles#create');
  const results=[];
  for(const route of routes){
    await page.evaluate(async route=>{await window.themeTest.router.push('/login');await window.themeTest.router.push(route.split('#')[0]);},route);
    await page.waitForTimeout(750);
    if(route.startsWith('/admin/data-services')){
      await page.getByRole('button',{name:'演示预览',exact:true}).click();
      if(route.endsWith('#catalog'))await page.getByRole('tab',{name:'服务目录',exact:true}).click();
      if(route.endsWith('#mapping'))await page.getByRole('tab',{name:'业务映射',exact:true}).click();
      if(route.endsWith('#detail'))await page.getByRole('button',{name:'企业知识库资源详情',exact:true}).click();
    }
    if(route==='/admin/model-config#drawer')await page.locator('.provider-row').first().getByRole('button').click();
    if(route==='/knowledge#detail')await page.locator('.space-card:not(.add-card)').first().click();
    if(route==='/admin/profile#password')await page.getByRole('button',{name:'修改密码',exact:true}).click();
    if(route==='/admin/report-schedules#create')await page.getByRole('button',{name:'新建草稿',exact:true}).click();
    if(route==='/admin/roles#create')await page.getByRole('button',{name:'创建自定义角色',exact:true}).click();
    await page.waitForTimeout(180);
    if(['/sales-bi','/logistics-bi'].includes(route)){
      const query=page.locator('.sales-bi__query');
      if(await query.isEnabled()) {await query.click();await page.waitForTimeout(600);}
    }
    for(const theme of palettes){
      await page.evaluate(async id=>(await import('/src/composables/useColorTheme.ts')).useColorTheme().setColorTheme(id),theme.id);
      await page.waitForTimeout(180);
      const chartColors=await page.evaluate(()=>[...document.querySelectorAll('.echarts')].map(el=>{
        const option=window.themeTest.getInstanceByDom(el)?.getOption();
        if(!option)return null;
        const css=getComputedStyle(document.documentElement);
        return {text:css.getPropertyValue('--c-text-sub').trim(),surface:css.getPropertyValue('--c-surface').trim(),
          axes:[...(option.xAxis??[]),...(option.yAxis??[])].map(axis=>axis.axisLabel?.color),tooltip:option.tooltip?.[0]?.backgroundColor};
      }).filter(Boolean));
      for(const colors of chartColors){assert(colors.axes.every(color=>color===colors.text),JSON.stringify({route,theme:theme.id,colors}));assert.equal(colors.tooltip,colors.surface);}
      const inspection=await page.evaluate(()=>{
        const canvas=document.createElement('canvas');canvas.width=canvas.height=1;const context=canvas.getContext('2d');
        const rgba=color=>{context.clearRect(0,0,1,1);context.fillStyle=color;context.fillRect(0,0,1,1);return [...context.getImageData(0,0,1,1).data].map((v,i)=>i===3?v/255:v);};
        const blend=(a,b)=>[...a.slice(0,3).map((v,i)=>v*a[3]+b[i]*(1-a[3])),1];
        const luminance=rgb=>rgb.slice(0,3).map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((n,v,i)=>n+v*[.2126,.7152,.0722][i],0);
        const contrast=(a,b)=>(Math.max(luminance(a),luminance(b))+.05)/(Math.min(luminance(a),luminance(b))+.05);
        const lows=new Map();let checked=0,gradientSamples=0;
        for(const el of document.querySelectorAll('body *')){
          if(['SCRIPT','STYLE','SVG','PATH','OPTION'].includes(el.tagName)||el.closest('svg,[aria-hidden=true],:disabled,[inert]'))continue;
          const box=el.getBoundingClientRect(),style=getComputedStyle(el);
          if(!box.width||!box.height||style.visibility==='hidden')continue;
          const text=[...el.childNodes].filter(n=>n.nodeType===3).map(n=>n.textContent.trim()).join(' ')||(el.matches('input,textarea')?el.value:'');
          if(!text)continue;
          const ancestors=[];let disabled=false,gradient=false;
          for(let node=el;node;node=node.parentElement){const cs=getComputedStyle(node);if(Number(cs.opacity)<.99){disabled=true;break;}if(cs.backgroundImage!=='none')gradient=true;ancestors.push(rgba(cs.backgroundColor));}
          if(disabled)continue;
          let bg=[255,255,255,1];for(const layer of ancestors.reverse())bg=blend(layer,bg);
          const fg=blend(rgba(style.color),bg),ratio=contrast(fg,bg),threshold=(parseFloat(style.fontSize)>=24||(parseFloat(style.fontSize)>=18.66&&Number(style.fontWeight)>=700))?3:4.5;
          checked++;if(gradient)gradientSamples++;
          if(ratio+.02<threshold){const key=el.tagName.toLowerCase()+'.'+(typeof el.className==='string'?el.className:'')+' < '+el.parentElement?.className;
            if(!lows.has(key))lows.set(key,{selector:key,text:text.slice(0,80),ratio:+ratio.toFixed(2),foreground:style.color,background:bg,gradient});}
        }
        return {checked,gradientSamples,lows:[...lows.values()],overflow:document.documentElement.scrollWidth>innerWidth+1,
          heading:document.querySelector('h1')?.textContent?.trim(),rows:document.querySelectorAll('tbody tr').length,charts:document.querySelectorAll('canvas').length};
      });
      results.push({route,theme:theme.id,chartColors,...inspection});
      if(['original','butter'].includes(theme.id))await page.screenshot({path:path.join(output,(route.replaceAll('/','-').replaceAll('#','-')||'home')+'-'+theme.id+'.png'),fullPage:true});
    }
    writeFileSync(path.join(output,'audit.json'),JSON.stringify({fixtureOnly:true,routes,results,pageErrors,interceptedRequests},null,2));
    console.log('INSPECTED',route,results.at(-1).checked,'text samples',results.at(-1).lows.length,'candidates');
  }
  await page.evaluate(()=>window.themeTest.router.push('/dialogue'));
  await page.locator('.theme-picker__trigger').click();
  await page.screenshot({path:path.join(output,'palette-library.png')});
  writeFileSync(path.join(output,'audit.json'),JSON.stringify({fixtureOnly:true,routes,palettes:palettes.map(p=>p.id),results,pageErrors,interceptedRequests},null,2));
  console.log('Audit saved',output,'routes',routes.length,'scenarios',results.length,'pageErrors',pageErrors);
  assert.equal(pageErrors.length,0,JSON.stringify(pageErrors));
  assert.deepEqual(interceptedRequests.filter(request=>!request.startsWith('GET ')&&!['POST /api/data/sales/query','POST /api/data/logistics/query'].includes(request)),[]);
  assert.deepEqual(results.filter(result=>result.lows.length||result.overflow).map(({route,theme,lows,overflow})=>({route,theme,lows,overflow})),[]);
} finally {await browser?.close();await server.close();}

