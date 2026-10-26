/** Real Vue drawer, synthetic catalog transport, no shared services or provider calls. */
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, writeFileSync } from 'node:fs';
import { createServer as socketServer } from 'node:net';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
const root = process.cwd(), output = path.join(root, 'docs/reports/model-destination-20261025/capability-defaults-browser');
mkdirSync(output, { recursive: true });
const { createServer } = await import(pathToFileURL(path.join(root, 'apps/web/node_modules/vite/dist/node/index.js')));
const { chromium, expect } = await import(pathToFileURL(path.join(root, 'apps/web/node_modules/@playwright/test/index.mjs')));
const entry = `
import {createApp, reactive} from 'vue';
import Drawer from '/src/modules/console/components/ModelConnectionDrawer.vue';
import '/src/styles/tokens.css'; import '/src/styles/themes.css';
const destination={destination_id:'deepseek-official',destination_revision:1,display_name:'DeepSeek 官方 API',base_url:'https://api.deepseek.com',network_mode:'connected'};
const connection={...destination,connection_id:'synthetic-connection',revision:1,provider_key:'deepseek',adapter_id:'openai_compatible',service_kind:'model',credential_configured:true,credential_source:'encrypted',state:'draft'};
const existing=location.search.includes('existing');
const models=existing?[{model_entry_id:'synthetic-pro',model_id:'deepseek-v4-pro',display_name:'已有自定义名称',model_kind:'chat',capabilities:{streaming:true,structured_output:true,vision:true,tool_calls:true},metadata_provenance:{source:'admin_confirmed',source_ref:'synthetic-manual'}}]:[];
const state=reactive({saves:[],models});window.fixture=state;
const providers=[{provider_key:'deepseek',display_name:'DeepSeek',adapter_ids:['openai_compatible'],catalog_discovery:'authenticated'}];
createApp({components:{Drawer},setup(){return {state,providers,destination,connection,existing,view:existing?'model':'connection'};},template:'<Drawer initial-provider-key="deepseek" :connection="existing?connection:undefined" :initial-view="view" initial-model-id="synthetic-pro" :providers="providers" :destinations="[destination]" :models="state.models" :saving="false" error="" @save="value=>state.saves.push(value)" />'}).mount('#app');`;
const server = await createServer({ root: path.join(root, 'apps/web'), cacheDir: path.join(root, `apps/web/node_modules/.vite-fixtures/capability-defaults-${process.pid}`),
  resolve: { alias: { vue: path.join(root, 'apps/web/node_modules/vue/dist/vue.esm-bundler.js') } }, server: { host: '127.0.0.1', port: 0, open: false, strictPort: true },
  plugins: [{ name: 'capability-defaults-fixture', resolveId(id) { if (id === 'virtual:capability-defaults') return '\0capability-defaults'; }, load(id) { if (id === '\0capability-defaults') return entry; },
    configureServer(vite) { vite.middlewares.use('/__capability-defaults', async (_req, res) => { res.setHeader('Content-Type', 'text/html'); res.end(await vite.transformIndexHtml('/__capability-defaults', '<!doctype html><html lang="zh-CN"><head><meta name="viewport" content="width=device-width,initial-scale=1"></head><body><div id="app"></div><script type="module" src="/@id/virtual:capability-defaults"></script></body></html>')); }); } }] });
let browser;
const evidence = { checks: [], errors: [], requests: [], external_requests: [], synthetic: true, real_model_calls: 0, shared_writes: 0 };
const metadata = { context_tokens: 1048576, max_output_tokens: 393216, streaming: true, structured_output: true, tool_calls: true, vision: false };
const catalog = { catalog_version: 'synthetic-capability-defaults', refresh_state: 'fresh', entries: [
  { provider_key: 'deepseek', model_id: 'deepseek-v4-pro', display_name: 'DeepSeek V4 Pro', model_kind: 'chat', metadata, metadata_source_ref: 'https://api-docs.deepseek.com/quick_start/pricing/ (checked 2026-10-25)', source: 'discovered', account_listed: true, needs_review: false },
  { provider_key: 'deepseek', model_id: 'deepseek-flash', display_name: 'DeepSeek Flash', model_kind: 'chat', metadata: { ...metadata, vision: true }, metadata_source_ref: 'https://api-docs.deepseek.com/quick_start/pricing/ (checked 2026-10-25)', source: 'discovered', account_listed: true, needs_review: false },
] };
try {
  const reservation = socketServer(); await new Promise(resolve => reservation.listen(0, '127.0.0.1', resolve)); const port = reservation.address().port; await new Promise(resolve => reservation.close(resolve));
  await server.listen(port); const origin = `http://127.0.0.1:${port}`;
  const executablePath = [chromium.executablePath(), 'C:/Program Files/Google/Chrome/Application/chrome.exe', 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].find(existsSync);
  browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1200 } }); page.on('pageerror', error => evidence.errors.push(error.message));
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) { evidence.external_requests.push(url.origin); return route.abort(); }
    if (!url.pathname.startsWith('/api/')) return route.continue();
    evidence.requests.push({ path: url.pathname, method: route.request().method() });
    if (url.pathname.endsWith('/catalog') || url.pathname.endsWith('/catalog/refresh')) return route.fulfill({ json: catalog });
    throw new Error('Unexpected API request: ' + url.pathname);
  });
  await page.goto(origin + '/__capability-defaults');
  await page.getByRole('textbox', { name: 'API Key', exact: true }).fill('synthetic-ui-key');
  await page.getByRole('button', { name: '下一步：选择模型' }).click();
  await page.locator('.catalog-list button').filter({ hasText: 'DeepSeek V4 Pro' }).click();
  await page.getByRole('button', { name: '编辑模型 1', exact: true }).click();
  await expect(page.getByRole('spinbutton', { name: '上下文容量', exact: true })).toHaveValue('1048576');
  await expect(page.getByRole('spinbutton', { name: '最大输出', exact: true })).toHaveValue('393216');
  await expect(page.getByRole('combobox', { name: '图片理解', exact: true })).toHaveText('不支持');
  await expect(page.getByRole('combobox', { name: '模型类型', exact: true })).toHaveText('对话');
  for (const label of ['流式输出', '结构化输出', '工具调用']) await expect(page.getByRole('combobox', { name: label, exact: true })).toHaveText('支持');
  await expect(page.getByRole('textbox', { name: '能力依据', exact: true })).toHaveValue(catalog.entries[0].metadata_source_ref);
  await page.screenshot({ path: path.join(output, 'pro-prefilled-desktop.png') });
  evidence.checks.push('New Pro selection prefills kind, six capability fields and dated source; vision is false');
  await page.getByRole('textbox', { name: '模型 ID', exact: true }).fill('unknown-model');
  await expect(page.getByRole('spinbutton', { name: '上下文容量', exact: true })).toHaveValue('');
  await expect(page.getByRole('combobox', { name: '图片理解', exact: true })).toHaveText('未知');
  await expect(page.getByRole('button', { name: '应用目录建议值', exact: true })).toHaveCount(0);
  evidence.checks.push('Unknown model clears prior recommendations and leaves capabilities unknown');
  await page.getByRole('textbox', { name: '模型 ID', exact: true }).fill('deepseek-flash');
  await expect(page.getByRole('combobox', { name: '图片理解', exact: true })).toHaveText('支持');
  assert.equal(await page.evaluate(() => window.fixture.saves.length), 0);
  await page.goto(origin + '/__capability-defaults?existing');
  await expect(page.getByRole('button', { name: '应用目录建议值', exact: true })).toBeEnabled();
  await expect(page.getByRole('combobox', { name: '图片理解', exact: true })).toHaveText('支持');
  await expect(page.getByRole('spinbutton', { name: '上下文容量', exact: true })).toHaveValue('');
  assert.equal(await page.evaluate(() => window.fixture.saves.length), 0);
  await page.getByRole('button', { name: '应用目录建议值', exact: true }).click();
  await expect(page.getByRole('combobox', { name: '图片理解', exact: true })).toHaveText('不支持');
  await expect(page.getByRole('spinbutton', { name: '上下文容量', exact: true })).toHaveValue('1048576');
  await expect(page.getByRole('textbox', { name: '模型名称', exact: true })).toHaveValue('已有自定义名称');
  assert.equal(await page.evaluate(() => window.fixture.models[0].capabilities.vision), true);
  evidence.checks.push('Existing manual capabilities and alias preserved until explicit apply; original prop remains unchanged');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: '应用目录建议值', exact: true }).scrollIntoViewIfNeeded();
  for (const selector of ['[role=dialog]', '.defaults', '.parameter-grid']) {
    const box = await page.locator(selector).boundingBox(); assert.ok(box.x >= 0 && box.x + box.width <= 391, selector);
  }
  await page.screenshot({ path: path.join(output, 'existing-pro-mobile.png') });
  await page.getByRole('button', { name: '保存修改', exact: true }).click();
  const saved = await page.evaluate(() => window.fixture.saves);
  assert.equal(saved.length, 1); assert.deepEqual(saved[0].models[0].capabilities, metadata);
  assert.equal(saved[0].models[0].metadata_provenance.source, 'admin_confirmed');
  evidence.checks.push('Mobile controls remain in viewport; explicit save emits recommended values through existing draft contract only');
  assert.deepEqual(evidence.errors, []); assert.deepEqual(evidence.external_requests, []); evidence.gate = 'passed';
} catch (error) { evidence.gate = 'failed'; evidence.failure = String(error); throw error; }
finally { writeFileSync(path.join(output, 'browser-result.json'), JSON.stringify(evidence, null, 2)); if (browser) await browser.close(); await server.close(); }
