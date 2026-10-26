/** Real drawer, synthetic address/catalog responses; no provider or shared writes. */
import assert from 'node:assert/strict';
import { existsSync, writeFileSync } from 'node:fs';
import { createServer as socketServer } from 'node:net';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
const root = process.cwd(), output = path.join(root, 'docs/reports/model-destination-20261025/catalog-refresh-browser');
const { createServer } = await import(pathToFileURL(path.join(root, 'apps/web/node_modules/vite/dist/node/index.js')));
const { chromium, expect } = await import(pathToFileURL(path.join(root, 'apps/web/node_modules/@playwright/test/index.mjs')));
const entry = `
import {createApp, reactive} from 'vue';
import Drawer from '/src/modules/console/components/ModelConnectionDrawer.vue';
import '/src/styles/tokens.css'; import '/src/styles/themes.css';
const destination=(id,name,url)=>({destination_id:id,destination_revision:1,display_name:name,base_url:url,network_mode:'connected'});
const old=[destination('glm-current','智谱 AI','https://open.bigmodel.cn/api/paas/v4'),destination('bing-public','Bing 公共网页搜索','https://www.bing.com'),destination('so-public','360 公共网页搜索','https://www.so.com')];
const deepseek=destination('deepseek-official','DeepSeek 官方 API','https://api.deepseek.com');
const state=reactive({destinations:old,saves:0,refreshes:0});window.fixture=state;
const providers=[{provider_key:'deepseek',display_name:'DeepSeek',adapter_ids:['openai_compatible'],catalog_discovery:'authenticated'},{provider_key:'glm',display_name:'智谱 AI',adapter_ids:['glm'],catalog_discovery:'unsupported'}];
createApp({components:{Drawer},setup(){return {state,providers,refresh(){state.destinations=[...old,deepseek];state.refreshes++;}}},template:'<Drawer initial-provider-key="deepseek" :providers="providers" :destinations="state.destinations" :models="[]" :saving="false" error="" @refresh-destinations="refresh" @save="state.saves++" />'}).mount('#app');`;
const server = await createServer({root:path.join(root,'apps/web'), cacheDir:path.join(root,`apps/web/node_modules/.vite-fixtures/model-destination-${process.pid}`),
  resolve:{alias:{vue:path.join(root,'apps/web/node_modules/vue/dist/vue.esm-bundler.js')}},server:{host:'127.0.0.1',port:0,open:false,strictPort:true},
  plugins:[{name:'model-destination-fixture',resolveId(id){if(id==='virtual:model-destination')return '\0model-destination';},load(id){if(id==='\0model-destination')return entry;},
    configureServer(vite){vite.middlewares.use('/__model-destination',async(_req,res)=>{res.setHeader('Content-Type','text/html');res.end(await vite.transformIndexHtml('/__model-destination','<!doctype html><html lang="zh-CN"><head><meta name="viewport" content="width=device-width,initial-scale=1"></head><body><div id="app"></div><script type="module" src="/@id/virtual:model-destination"></script></body></html>'));});}}]});
let browser;
const evidence={checks:[],errors:[],discovery:[],external_requests:[],synthetic:true,real_model_calls:0,shared_writes:0};
try {
  const reservation=socketServer();await new Promise(resolve=>reservation.listen(0,'127.0.0.1',resolve));const port=reservation.address().port;await new Promise(resolve=>reservation.close(resolve));await server.listen(port);
  const origin=`http://127.0.0.1:${port}`;
  const executablePath=[chromium.executablePath(),'C:/Program Files/Google/Chrome/Application/chrome.exe','C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].find(existsSync);
  browser=await chromium.launch({headless:true,...(executablePath?{executablePath}:{})});
  const page=await browser.newPage({viewport:{width:1280,height:1000}});page.on('pageerror',error=>evidence.errors.push(error.message));
  await page.route('**/*',async route=>{
    const url=new URL(route.request().url());
    if(url.origin!==origin){evidence.external_requests.push(url.origin);return route.abort();}
    if(!url.pathname.startsWith('/api/'))return route.continue();
    if(url.pathname.endsWith('/catalog'))return route.fulfill({json:{catalog_version:'synthetic',entries:[],refresh_state:'fresh'}});
    if(url.pathname.endsWith('/catalog/refresh')){
      const body=route.request().postDataJSON();
      assert.equal(body.connection_input.destination_id,'deepseek-official');assert.equal(body.connection_input.base_url,'https://api.deepseek.com');
      assert.equal(body.credential.value,'synthetic-ui-key');evidence.discovery.push({destination_id:body.connection_input.destination_id,provider_key:body.connection_input.provider_key});
      return route.fulfill({json:{catalog_version:'synthetic-account',entries:[{provider_key:'deepseek',model_id:'deepseek-flash',display_name:evidence.discovery.length===1?'DeepSeek-V4.1-Flash-1017':'DeepSeek-V4.1-Flash-1103',source:'discovered',account_listed:true,needs_review:true}],refresh_state:'fresh'}});
    }
    throw new Error('Unexpected API request: '+url.pathname);
  });
  await page.goto(origin+'/__model-destination');
  await expect(page.getByText('尚未登记 DeepSeek 的可用接收地址。请由部署管理员登记后重新读取地址。')).toBeVisible();
  await expect(page.getByRole('button',{name:'下一步：选择模型'})).toBeDisabled();
  await page.getByRole('combobox',{name:'获准接收方'}).click();
  await expect(page.getByRole('option')).toHaveCount(0);await page.keyboard.press('Escape');
  await page.screenshot({path:path.join(output,'missing-destination.png')});
  evidence.checks.push('Unrelated model/search destinations hidden; missing address explained; next step disabled');
  await page.getByRole('textbox',{name:'API Key',exact:true}).fill('synthetic-ui-key');
  await page.getByRole('button',{name:'重新读取地址'}).click();
  await expect(page.getByRole('textbox',{name:'API Key',exact:true})).toHaveValue('synthetic-ui-key');
  await page.getByRole('button',{name:'修改连接名称与地址'}).click();
  await expect(page.getByRole('textbox',{name:'服务地址',exact:true})).toHaveValue('https://api.deepseek.com');
  await page.getByRole('combobox',{name:'获准接收方'}).click();
  await expect(page.getByRole('option')).toHaveCount(1);await expect(page.getByRole('option')).toContainText('DeepSeek 官方 API');await page.keyboard.press('Escape');
  await page.screenshot({path:path.join(output,'deepseek-ready.png')});
  await page.getByRole('button',{name:'下一步：选择模型'}).click();
  await expect(page.getByText('DeepSeek-V4.1-Flash-1017',{exact:true})).toBeVisible();assert.equal(evidence.discovery.length,1);assert.equal(await page.evaluate(()=>window.fixture.saves),0);
  evidence.checks.push('Refresh preserves key; selects exact approved address; next step reads account catalog without saving');
  await page.locator('.catalog-list button').filter({hasText:'DeepSeek-V4.1-Flash-1017'}).click();
  await page.getByRole('button',{name:'重新获取',exact:true}).click();
  await expect(page.locator('.catalog-list button')).toContainText('DeepSeek-V4.1-Flash-1103');
  await expect(page.locator('.catalog-list button')).toContainText('deepseek-flash');
  await expect(page.locator('.selected-model strong')).toHaveText('DeepSeek-V4.1-Flash-1103');
  await expect(page.locator('.selected-model')).toHaveCount(1);
  assert.equal(evidence.discovery.length,2);assert.equal(await page.evaluate(()=>window.fixture.saves),0);
  await page.screenshot({path:path.join(output,'same-id-name-refreshed.png')});
  evidence.checks.push('Same callable ID refreshes 1017 to synthetic 1103 in directory and selected row; no duplicate or save');
  await page.getByRole('button',{name:'上一步',exact:true}).click();
  await page.setViewportSize({width:390,height:844});
  await expect(page.getByRole('button',{name:'下一步：选择模型'})).toBeVisible();
  const box=await page.getByRole('dialog').boundingBox();assert.ok(box.x>=0&&box.x+box.width<=391&&box.y>=0&&box.y+box.height<=845);
  await page.screenshot({path:path.join(output,'mobile-ready.png')});
  evidence.checks.push('Mobile dialog and next-step control stay inside viewport');
  assert.deepEqual(evidence.errors,[]);assert.deepEqual(evidence.external_requests,[]);evidence.gate='passed';
} catch(error) {evidence.gate='failed';evidence.failure=String(error);throw error;}
finally {writeFileSync(path.join(output,'browser-result.json'),JSON.stringify(evidence,null,2));if(browser)await browser.close();await server.close();}
