// Offline icon review: real AppShell, ModelConfigPage and ProviderIcon; no live API.
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium, expect } from '@playwright/test';
import { createServer } from 'vite';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = path.join(root, '.audit/icon-review-20261022/browser');
const serve = process.argv.includes('--serve');
const capabilities = [...readFileSync(path.join(root, 'src/types/identity.ts'), 'utf8').matchAll(/\| "([a-z_.]+)"/g)].map(match => match[1]);
const providerNames = [
  ['glm', '智谱 AI'], ['ollama', 'Ollama'], ['openai', 'OpenAI'], ['deepseek', 'DeepSeek'],
  ['qwen', '通义千问 · 百炼'], ['doubao', '豆包 · 火山方舟'], ['moonshot', 'Kimi · Moonshot'],
  ['minimax', 'MiniMax'], ['siliconflow', '硅基流动'], ['gemini', 'Google Gemini'],
  ['openrouter', 'OpenRouter'], ['custom', '自定义兼容服务'], ['jina', 'Jina AI'],
];
const providers = providerNames.map(([provider_key, display_name]) => ({ provider_key, display_name,
  adapter_ids: [provider_key === 'glm' ? 'glm' : provider_key === 'ollama' ? 'ollama' : provider_key === 'jina' ? 'jina_rerank' : 'openai_compatible'], catalog_discovery: 'unsupported' }));
const fixtures = {
  '/draft': { draft_id:'icon-fixture',revision:0,connections:[],models:[],purpose_bindings:[],validation_state:'draft',updated_at:'2026-10-22T00:00:00Z' },
  '/state': { activation_revision:0,disabled_connection_ids:[] },
  '/providers': providers, '/destinations': [], '/releases': { items:[],next_cursor:null },
  '/environment': { schema_version:'environment-models.v1',enabled:false,runtime_mode:null,models:[] },
  '/availability': { contract_version:'model-access.v1',availability_revision:'offline-icon-review',methods:[] },
};
const entry = `
import { createApp, h } from 'vue'; import { createPinia } from 'pinia';
import AppShell from '/src/components/AppShell.vue'; import ProviderIcon from '/src/components/ui/ProviderIcon.vue';
import { router } from '/src/router/index.ts'; import { useAuthStore } from '/src/stores/auth.ts';
import '/src/styles/tokens.css'; import '/src/styles/themes.css'; import '/src/modules/console/styles/console.css';
import { initializeColorTheme } from '/src/composables/useColorTheme.ts';
localStorage.setItem('dhe.color-theme','apricot'); initializeColorTheme();
const pinia=createPinia(); const auth=useAuthStore(pinia);
auth.user={user_id:'icon-review',username:'fixture',display_name:'图标评审',status:'ACTIVE',role:'admin',department:'离线测试',must_change_password:false};
auth.initialized=true;auth.accessContext={user_id:'icon-review',status:'ACTIVE',roles:[],capabilities:${JSON.stringify(capabilities)},authorization_revision:1};
window.__iconWrites=[];
const fixtures=${JSON.stringify(fixtures)};
window.fetch=async (url,options={})=>{
  if(options.method && options.method!=='GET') window.__iconWrites.push(options.method+' '+url);
  const endpoint=String(url).split('?')[0].replace('/api/model-access/v1','');
  const data=fixtures[endpoint];
  return new Response(JSON.stringify(data??{}),{status:data===undefined?503:200,headers:{'Content-Type':'application/json'}});
};
if(location.pathname==='/__provider-icons') {
  const cases=${JSON.stringify(providerNames)};
  createApp({render:()=>h('main',{class:'ai-console icon-review-gallery'},[
    h('h1','模型服务图标 · 离线评审'),
    ...cases.map(([key,label])=>h('article',{'data-provider':key},[
      h('strong',label),...([20,26,36].map(size=>h(ProviderIcon,{providerKey:key,size}))),
    ])),
    h('article',{'data-case':'uploaded-ok'},[h('strong','授权上传图标'),h(ProviderIcon,{providerKey:'glm',logoAssetId:'a'.repeat(32),administration:true,size:36})]),
    h('article',{'data-case':'uploaded-error'},[h('strong','加载失败回退'),h(ProviderIcon,{providerKey:'glm',logoAssetId:'b'.repeat(32),administration:true,size:36})]),
    h('article',{'data-case':'invalid-id'},[h('strong','非法 ID 回退内置'),h(ProviderIcon,{providerKey:'openai',logoAssetId:'invalid',size:36})]),
  ])}).use(pinia).mount('#app');
} else createApp(AppShell).use(pinia).use(router).mount('#app');`;
mkdirSync(output,{recursive:true});
const server = await createServer({ root,mode:'test',cacheDir:path.join(output,'vite-cache'),
  server:{host:'127.0.0.1',port:serve?5193:5194,strictPort:true,open:false},
  plugins:[{name:'provider-icon-review',resolveId(id){if(id==='virtual:icon-review')return '\0icon-review';},load(id){if(id==='\0icon-review')return entry;},
    configureServer(vite){vite.middlewares.use(async(req,res,next)=>{
      if(!['/admin/model-config','/__provider-icons'].includes(req.url?.split('?')[0]))return next();
      res.setHeader('Content-Type','text/html');
      res.end(await vite.transformIndexHtml(req.url,`<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>图标离线评审</title><style>.icon-review-gallery{padding:24px;display:grid;grid-template-columns:repeat(3,1fr);gap:12px;background:var(--c-bg)}.icon-review-gallery h1{grid-column:1/-1}.icon-review-gallery article{display:flex;align-items:center;gap:20px;padding:16px;border:1px solid var(--c-border);border-radius:10px;background:var(--c-surface)}.icon-review-gallery strong{flex:1}</style></head><body><div id="app"></div><script type="module" src="/@id/virtual:icon-review"></script></body></html>`));
    });}},],
});
await server.listen();const origin='http://127.0.0.1:'+server.httpServer.address().port;
if(serve) console.log('Offline icon review: '+origin+'/admin/model-config');
else {
  let browser;
  try {
    browser=await chromium.launch({headless:true,...(existsSync('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')?{executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'}:{})});
    const page=await browser.newPage({viewport:{width:1680,height:1220},reducedMotion:'reduce'});
    const errors=[],requests=[],checks=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.route('**/*',route=>{
      const url=new URL(route.request().url());
      if(url.pathname.endsWith('/logo-assets/'+'a'.repeat(32)))return route.fulfill({contentType:'image/png',body:readFileSync(path.join(root,'src/assets/providers/glm.png'))});
      if(url.pathname.endsWith('/logo-assets/'+'b'.repeat(32)))return route.fulfill({status:404,body:''});
      if(url.origin!==origin||url.pathname.startsWith('/api/')){requests.push(url.pathname);return route.abort();}
      return route.continue();
    });
    await page.goto(origin+'/admin/model-config');
    await expect(page.locator('.provider-row')).toHaveCount(13);
    await expect(page.locator('.provider-row .provider-icon img')).toHaveCount(12);
    await expect.poll(()=>page.locator('.provider-row img').evaluateAll(images=>images.every(img=>img.complete&&img.naturalWidth>0))).toBe(true);
    const dataIcon=page.getByRole('link',{name:'数据服务',exact:true}).locator('.item-icon svg');
    await expect(dataIcon).toHaveClass(/lucide-database-zap/);
    await expect(page.locator('#navigation-trigger-platform .item-icon svg')).toHaveClass(/lucide-settings/);
    await page.screenshot({path:path.join(output,'model-providers-desktop.png'),fullPage:true});
    await page.getByRole('textbox',{name:'搜索模型服务'}).fill('Qwen');
    await expect(page.locator('.provider-row')).toHaveCount(1);
    await page.getByRole('textbox',{name:'搜索模型服务'}).fill('无匹配');
    await expect(page.locator('.empty-inline')).toBeVisible();
    await page.getByRole('textbox',{name:'搜索模型服务'}).fill('');
    await page.getByRole('button',{name:'折叠侧边栏',exact:true}).click();
    await expect(dataIcon).toBeVisible();
    await page.screenshot({path:path.join(output,'navigation-collapsed.png'),fullPage:true});
    checks.push('real model page: 12 local provider images and neutral custom fallback; distinct data-service/settings icons; search and empty state; collapsed navigation');
    await page.goto(origin+'/__provider-icons');
    await expect(page.locator('[data-case="uploaded-ok"] img')).toBeVisible();
    await expect(page.locator('[data-case="uploaded-error"] svg')).toBeVisible();
    await expect(page.locator('[data-case="uploaded-error"] img')).toHaveCount(0);
    await expect(page.locator('[data-case="invalid-id"] .provider-icon')).toHaveClass(/dark/);
    for(const theme of ['original','slate','violet','apricot']){
      await page.evaluate(async theme=>{const{useColorTheme}=await import('/src/composables/useColorTheme.ts');useColorTheme().setColorTheme(theme);},theme);
      await expect.poll(()=>page.locator('img').evaluateAll(images=>images.every(img=>img.complete&&img.naturalWidth>0))).toBe(true);
      await page.screenshot({path:path.join(output,'provider-icons-'+theme+'.png'),fullPage:true});
    }
    checks.push('20/26/36px icons in all four system themes; uploaded image authorization endpoint; image-error/unknown-provider/invalid-ID fallbacks');
    assert.deepEqual(await page.evaluate(()=>window.__iconWrites),[]);
    assert.deepEqual(errors,[]);assert.deepEqual(requests,[]);
    writeFileSync(path.join(output,'results.json'),JSON.stringify({checks,page_errors:errors,unexpected_network:requests,fixture_only:true},null,2));
    console.log(JSON.stringify({passed:true,output,checks}));
  }finally{await browser?.close();await server.close();}
}
