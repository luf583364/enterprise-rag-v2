import assert from 'node:assert/strict';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from '../apps/web/node_modules/@playwright/test/index.mjs';
import { createServer } from '../apps/web/node_modules/vite/dist/node/index.js';

const root=fileURLToPath(new URL('../',import.meta.url));
const output=path.join(root,'logs/workspace-responsive-20260911');
const capabilities=[...readFileSync(path.join(root,'apps/web/src/types/identity.ts'),'utf8').matchAll(/\| "([a-z_.]+)"/g)].map(m=>m[1]);
const entry=`import {createApp} from 'vue';
import {createPinia} from 'pinia';
import {createRouter,createMemoryHistory} from 'vue-router';
import AppShell from '/src/components/AppShell.vue';
import AppSelect from '/src/components/ui/AppSelect.vue';
import {consoleRoutes} from '/src/modules/console/routes.ts';
import {useAuthStore} from '/src/stores/auth.ts';
import '/src/styles/tokens.css';
const routes=[
 {path:'/',component:()=>import('/src/views/HomeView.vue')},
 {path:'/knowledge',component:()=>import('/src/views/KnowledgeView.vue')},
 {path:'/attachments',component:()=>import('/src/views/MyAttachmentsView.vue')},
 {path:'/business',component:()=>import('/src/views/BusinessView.vue')},
 {path:'/dialogue',component:()=>import('/src/views/DialogueView.vue')},...consoleRoutes];
const router=createRouter({history:createMemoryHistory(),routes});
const pinia=createPinia();const auth=useAuthStore(pinia);
auth.user={user_id:'layout-user',username:'layout',display_name:'布局验证',status:'ACTIVE',role:'admin',roles:[],must_change_password:false};
auth.initialized=true;
auth.accessContext={user_id:'layout-user',status:'ACTIVE',roles:[],capabilities:${JSON.stringify(capabilities)},authorization_revision:1};
window.layoutRouter=router;
window.layoutRoutes=router.getRoutes().filter(r=>!r.redirect&&r.path!='/admin').map(r=>r.path);
createApp(AppShell).use(pinia).use(router).component('AppSelect',AppSelect).mount('#app');`;
const server=await createServer({root:path.join(root,'apps/web'),mode:'test',define:{'import.meta.env.VITE_AI_CONSOLE_MOCK':'"true"'},server:{host:'127.0.0.1',port:0},plugins:[{
 name:'workspace-layout-check',resolveId(id){if(id==='virtual:workspace-layout')return '\0workspace-layout';},load(id){if(id==='\0workspace-layout')return entry;},
 configureServer(vite){vite.middlewares.use('/__workspace-layout',async(_req,res)=>{res.setHeader('Content-Type','text/html');res.end(await vite.transformIndexHtml('/__workspace-layout','<!doctype html><html lang="zh-CN"><meta name="viewport" content="width=device-width,initial-scale=1"><div id="app"></div><script type="module" src="/@id/virtual:workspace-layout"></script></html>'));});}
}]});
let browser;
const measurements=[];
try {
 await server.listen();const origin='http://127.0.0.1:'+server.httpServer.address().port;
 browser=await chromium.launch({headless:true,...(existsSync('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')?{executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'}:{})});
 const page=await browser.newPage();const errors=[];page.on('pageerror',error=>errors.push(error.message));
 await page.route('**/*',async route=>{
  const url=new URL(route.request().url());if(url.origin!==origin)return route.abort();
  if(url.pathname.startsWith('/api/')){
   // No live business access. Console fixtures use the existing test-only mock path;
   // other pages exercise their unavailable/empty states under the real app shell.
   return route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({detail:'Layout verification: service unavailable'})});
  }
  return route.continue();
 });
 mkdirSync(output,{recursive:true});
 for(const [width,height] of [[3840,2160],[2560,1440],[1920,1080]]){
  await page.setViewportSize({width,height});await page.goto(origin+'/__workspace-layout');
  await page.waitForFunction(()=>window.layoutRouter?.isReady);
  const routes=await page.evaluate(()=>window.layoutRoutes);
  for(const route of routes){
   await page.evaluate(async route=>{await window.layoutRouter.push(route);},route);
   await page.waitForTimeout(1000);
   const metrics=await page.evaluate(()=>{
    const stage=document.querySelector('.route-stage');
    const content=document.querySelector('.content');
    const target=content?.firstElementChild||document.querySelector('.home-content,.knowledge-page,.attachments-page,.business-hero,.agentos-empty');
    const rect=target?.getBoundingClientRect();const parent=stage?.getBoundingClientRect();
    const style=target&&getComputedStyle(target);
    return {text:stage?.innerText.length||0,overflow:stage?stage.scrollWidth>stage.clientWidth+1:false,
     width:rect?.width,left:rect&&parent?rect.left-parent.left+parseFloat(style.paddingLeft):null,
     right:rect&&parent?parent.right-rect.right+parseFloat(style.paddingRight):null,
     console:Boolean(content)};
   });
   measurements.push({width,route,...metrics});
   assert(metrics.text>0,route+' must render');
   assert(!metrics.overflow,route+' must not overflow at '+width);
   if(metrics.console||['/','/knowledge','/attachments','/business'].includes(route)){
    const expected=Math.min(160,Math.max(24,width*.04));
    assert(Math.abs(metrics.left-expected)<2,route+' left gutter '+metrics.left);
    assert(Math.abs(metrics.right-expected)<20,route+' right gutter '+metrics.right);
   }
   if(['/','/knowledge','/attachments','/business','/dialogue','/admin/overview','/admin/traces','/admin/users'].includes(route)){
    await page.screenshot({path:path.join(output,width+'-'+(route==='/'?'home':route.replaceAll('/','_'))+'.png')});
   }
  }
  console.log('PASS',width,routes.length,'routes: rendered, bounded width and shared console gutters');
 }
 assert.deepEqual(errors,[]);
 writeFileSync(path.join(output,'measurements.json'),JSON.stringify(measurements,null,2));
} finally {await browser?.close();await server.close();}
