import assert from 'node:assert/strict';
import { existsSync, mkdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from '../apps/web/node_modules/@playwright/test/index.mjs';
import { createServer } from '../apps/web/node_modules/vite/dist/node/index.js';

const root=fileURLToPath(new URL('../',import.meta.url));
const output=path.join(root,'logs/session-attachment-drawer-20260911');
const entry=`import {createApp,h,ref} from 'vue';
import {createPinia} from 'pinia';
import SessionAttachmentDrawer from '/src/components/dialogue/SessionAttachmentDrawer.vue';
import '/src/styles/tokens.css';
const items=Array.from({length:60},(_,i)=>({attachment_ref:'file-'+i,file_name:'附件'+i+'-'+('长文件名称'.repeat(10))+'.png',content_type:'image/png',source_type:'image',size_bytes:20480,created_at:'2026-09-11T06:00:00Z',content_truncated:false}));
window.events=[];
createApp({setup(){const open=ref(false),state=ref('ready');window.setState=value=>state.value=value;
return()=>h('main',[h('button',{id:'launch',onClick:()=>open.value=true},'会话附件'),h(SessionAttachmentDrawer,{open:open.value,items:state.value==='empty'?[]:items,loading:state.value==='loading',error:state.value==='error'?'加载失败':'',deletingRef:null,onClose:()=>open.value=false,onRetry:()=>window.events.push('retry'),onPreview:item=>window.events.push('preview:'+item.attachment_ref),onDownload:item=>window.events.push('download:'+item.attachment_ref),onRemove:item=>window.events.push('remove:'+item.attachment_ref)})]);}}).use(createPinia()).mount('#app');`;
const server=await createServer({root:path.join(root,'apps/web'),server:{host:'127.0.0.1',port:0},plugins:[{
 name:'attachment-layout',resolveId(id){if(id==='virtual:attachment-layout')return '\0attachment-layout';},load(id){if(id==='\0attachment-layout')return entry;},
 configureServer(vite){vite.middlewares.use('/__attachment-layout',async(_req,res)=>{res.setHeader('Content-Type','text/html');res.end(await vite.transformIndexHtml('/__attachment-layout','<!doctype html><html lang="zh-CN"><meta name="viewport" content="width=device-width,initial-scale=1"><div id="app"></div><script type="module" src="/@id/virtual:attachment-layout"></script></html>'));});}
}]});
let browser;
try{
 await server.listen();const origin='http://127.0.0.1:'+server.httpServer.address().port;
 browser=await chromium.launch({headless:true,...(existsSync('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')?{executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'}:{})});
 const page=await browser.newPage({reducedMotion:'reduce'});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',route=>route.request().url().startsWith(origin+'/')&&!new URL(route.request().url()).pathname.startsWith('/api/')?route.continue():route.abort());
 mkdirSync(output,{recursive:true});
 for(const [width,height] of [[3840,2160],[1920,1080],[390,844],[900,500]]){
  await page.setViewportSize({width,height});await page.goto(origin+'/__attachment-layout');
  await page.locator('#launch').click();const drawer=page.getByRole('dialog',{name:'会话附件'});await drawer.waitFor();
  const box=await drawer.boundingBox(),compact=width<=600||height<=600;
  assert.equal(box.y,compact?16:80);assert.equal(height-box.y-box.height,compact?16:24);
  assert.equal(width-box.x-box.width,compact?12:24);assert.equal(box.width,Math.min(520,width-(compact?24:48)));
  const header=await page.locator('.drawer-header').boundingBox();
  await page.locator('.drawer-content').evaluate(el=>el.scrollTop=el.scrollHeight);
  assert.deepEqual(await page.locator('.drawer-header').boundingBox(),header);
  assert(await page.locator('.drawer-content').evaluate(el=>el.scrollHeight>el.clientHeight&&el.scrollTop>0));
  assert(await drawer.evaluate(el=>el.scrollWidth<=el.clientWidth));
  await page.locator('.drawer-content').evaluate(el=>el.scrollTop=0);
  await page.getByRole('button',{name:/^查看 /}).first().click();
  await page.getByRole('button',{name:/^下载 /}).first().click();
  page.once('dialog',dialog=>dialog.dismiss());await page.getByRole('button',{name:/^删除 /}).first().click();
  assert.deepEqual(await page.evaluate(()=>window.events),['preview:file-0','download:file-0']);
  page.once('dialog',dialog=>dialog.accept());await page.getByRole('button',{name:/^删除 /}).first().click();
  assert.equal((await page.evaluate(()=>window.events)).at(-1),'remove:file-0');
  await page.getByRole('button',{name:'关闭会话附件'}).focus();await page.keyboard.press('Shift+Tab');
  assert.equal(await page.evaluate(()=>document.activeElement.getAttribute('title')),'删除');
  await page.keyboard.press('Tab');assert.equal(await page.evaluate(()=>document.activeElement.getAttribute('aria-label')),'关闭会话附件');
  await page.screenshot({path:path.join(output,'attachments-'+width+'x'+height+'.png')});
  for(const state of ['loading','error','empty']){
   await page.evaluate(state=>window.setState(state),state);
   await page.locator('.drawer-state').waitFor();assert.deepEqual(await drawer.boundingBox(),box);
   if(state==='error'){await page.getByRole('button',{name:'重新加载'}).click();assert.equal((await page.evaluate(()=>window.events)).at(-1),'retry');}
  }
  await drawer.focus();await page.keyboard.press('Escape');await drawer.waitFor({state:'detached'});
  assert.equal(await page.evaluate(()=>document.activeElement.id),'launch');
  await page.locator('#launch').click();await page.locator('.attachment-drawer-layer').click({position:{x:2,y:2}});await drawer.waitFor({state:'detached'});
  console.log('PASS',width,height,'shared shell geometry, fixed header, list scroll, file actions, states, keyboard and backdrop close');
 }
 assert.deepEqual(errors,[]);
}finally{await browser?.close();await server.close();}
