// Offline browser contract fixture. No live API, database or business acceptance.
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium, expect } from '@playwright/test';
import { createServer } from 'vite';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = process.env.HUB_A2_OUTPUT || path.join(root, '.audit/data-service-hub-a2');
const capabilities = [...readFileSync(path.join(root, 'src/types/identity.ts'), 'utf8').matchAll(/\| "([a-z_.]+)"/g)].map(match => match[1]);
const keys = ['knowledge', 'sales', 'logistics', 'foreign_trade'];
const names = ['企业知识库', '销售数据库', '物流数据库', '外贸离线快照'];
const kinds = ['kb_release', 'query_rule', 'query_rule', 'foreign_trade_snapshot'];
const verify = { status: 'not_verified', checked_at: null, basis_ref: null };
const section = items => ({ status: items.length ? 'ready' : 'empty', observed_at: '2026-10-21T00:00:00Z', reason_code: null, items });
const refs = keys.map((key, index) => ({ kind: kinds[index], id: `fixture.${key}`, version: 'fixture-v1', definition_hash: null }));
const fixture = {
  schema_version: 'data-service-hub.catalog.v0.1', request_id: 'offline-browser-fixture', generated_at: '2026-10-21T00:00:00Z', consistency: 'per_authority',
  resources: section(keys.map((key, index) => ({ resource_key: key, display_name: names[index],
    mode: index === 0 ? 'knowledge_release' : index === 3 ? 'offline_snapshot' : 'read_only_database', source_ids: [`fixture-source-${index}`],
    configuration: index === 2 ? 'unknown' : 'ready', publication: 'published', authority_refs: [refs[index]], data_as_of: null,
    verification: verify, limitations: ['测试夹具；不证明真实业务源已接通。'] }))),
  services: section(keys.map((key, index) => ({ resource_key: key, display_name: `测试：${names[index]}服务`,
    kind: index === 0 ? 'knowledge_retrieval' : index === 3 ? 'snapshot_read' : 'controlled_query', authority_ref: refs[index],
    source_id: `fixture-source-${index}`, source_version: 'fixture-source-v1', data_as_of: null, enabled: index === 1 ? false : null,
    ready: index === 1 ? false : null, source_ready: index === 1 ? true : null, revision: index === 1 ? 2 : null,
    metric_id: index === 1 ? 'fixture.existing_metric' : null, input_summary: ['原合同输入摘要'], output_summary: ['原合同输出摘要'],
    verification: verify, limitations: ['测试夹具；不代表可执行授权。'] }))),
  mappings: section([{ resource_key: 'sales', source_id: 'fixture-source-1', reviewed_binding_count: 2,
    registry_release_ref: { kind: 'entity_registry_release', id: 'fixture.active-registry', version: 'fixture-v1', definition_hash: 'b'.repeat(64) },
    metric_ids: ['fixture.existing_metric'] }]),
};
const entry = `
import { createApp } from 'vue'; import { createPinia } from 'pinia';
import AppShell from '/src/components/AppShell.vue'; import { router } from '/src/router/index.ts';
import { useAuthStore } from '/src/stores/auth.ts'; import '/src/styles/tokens.css'; import '/src/styles/themes.css';
import { initializeColorTheme } from '/src/composables/useColorTheme.ts';
localStorage.setItem('dhe.color-theme','apricot'); initializeColorTheme();
const pinia = createPinia(); const auth = useAuthStore(pinia); window.__hubAuth = auth;
auth.user = { user_id:'fixture-admin', username:'fixture', display_name:'测试管理员', status:'ACTIVE',role:'admin',department:'测试环境',must_change_password:false };
auth.initialized = true; auth.accessContext = { user_id:'fixture-admin', status:'ACTIVE', roles:[{key:'super_admin',name:'测试管理员',type:'SYSTEM'}],capabilities:${JSON.stringify(capabilities)},authorization_revision:1 };
const fixture = ${JSON.stringify(fixture)};
window.__hubMode='ready'; window.__hubCalls=[];
window.fetch = async (url, options) => {
  const pathname = String(url); if(!pathname.endsWith('/api/admin/data-services/catalog')) return new Response('{}',{status:503});
  window.__hubCalls.push({url:pathname, credentials:options.credentials, cache:options.cache, headers:options.headers});
  const mode=window.__hubMode;
  if(mode==='delayed') {const old=structuredClone(fixture);old.services.items[0].display_name='已撤权旧服务';return new Promise(resolve => {window.__hubRelease=()=>resolve(new Response(JSON.stringify(old),{status:200}));});}
  if(['401','403','404','503'].includes(mode)) return new Response('private-error',{status:Number(mode)});
  if(mode==='network') throw new TypeError('offline');
  const data=structuredClone(fixture);
  if(mode==='partial') {data.resources.items=data.resources.items.filter(x=>x.resource_key!=='logistics');data.services.items=data.services.items.filter(x=>x.resource_key!=='logistics'); data.resources.status='partial';data.services.status='partial';data.mappings={status:'forbidden',items:[],observed_at:null,reason_code:'CATALOG_READ_FORBIDDEN'};}
  if(mode==='unknown') {for(const key of ['resources','services','mappings']) data[key]={status:'unknown',items:[],observed_at:null,reason_code:'CATALOG_METADATA_UNKNOWN'};}
  if(mode==='empty') {for(const key of ['resources','services','mappings']) data[key]={status:'empty',items:[],observed_at:null,reason_code:null};}
  return new Response(JSON.stringify(data),{status:200,headers:{'Content-Type':'application/json'}});
};
createApp(AppShell).use(pinia).use(router).mount('#app');`;

mkdirSync(output, { recursive: true });
const server = await createServer({ root, mode: 'test', cacheDir: process.env.HUB_A2_CACHE || path.join(root, '.audit/hub-a2-vite-cache'),
  server: { host: '127.0.0.1', port: process.argv.includes('--serve') ? 5191 : 5192, strictPort: true, open: false },
  plugins: [{ name: 'hub-a2-browser-fixture', resolveId(id) { if (id === 'virtual:hub-a2') return '\0hub-a2'; },
    load(id) { if (id === '\0hub-a2') return entry; },
    configureServer(vite) { vite.middlewares.use(async (req, res, next) => {
      if (req.url?.split('?')[0] !== '/admin/data-services') return next();
      res.setHeader('Content-Type', 'text/html'); res.end(await vite.transformIndexHtml('/admin/data-services',
        '<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Hub A2 · 离线测试夹具</title></head><body><div id="app"></div><div style="position:fixed;right:12px;bottom:8px;z-index:99999;padding:6px 12px;background:#fff3df;border:1px solid #976a2c;color:#563c1d;font:12px sans-serif">离线测试夹具 · 非真实业务源验收</div><script type="module" src="/@id/virtual:hub-a2"></script></body></html>'));
    }); } }],
});
await server.listen();
const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
if (process.argv.includes('--serve')) { console.log('Offline test fixture: ' + origin + '/admin/data-services'); }
else {
  let browser;
  try {
    browser = await chromium.launch({ headless: true, ...(existsSync('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')
      ? { executablePath: 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' } : {}) });
    const page = await browser.newPage({ viewport: { width: 1680, height: 1050 }, reducedMotion: 'reduce' });
    const errors = [], requests = [], checks = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/*', route => { const url = new URL(route.request().url());
      if (url.origin !== origin || url.pathname.startsWith('/api/')) { requests.push(url.pathname); return route.abort(); }
      return route.continue(); });
    await page.goto(origin + '/admin/data-services');
    const panel = page.locator('[role="tabpanel"]:visible');
    const tab = name => page.getByRole('tab', { name, exact: true });
    const shot = async name => { await page.screenshot({ path: path.join(output, name + '.png'), fullPage: true, animations: 'disabled' }); };
    const mode = async name => { await page.evaluate(name => { window.__hubMode = name; }, name); await page.getByRole('button', { name: '重新读取目录', exact: true }).click(); };
    await expect(page.locator('.resource-card')).toHaveCount(4);
    await expect(panel).not.toContainText('演示');
    await shot('sources-desktop');
    await page.getByRole('button', { name: '企业知识库资源详情', exact: true }).click();
    await expect(page.getByRole('dialog')).toContainText('fixture.knowledge');
    await page.keyboard.press('Escape');
    await expect(page.getByRole('button', { name: '企业知识库资源详情', exact: true })).toBeFocused();
    await page.getByRole('button', { name: '查看销售数据库的服务', exact: true }).click();
    await expect(panel.locator('.service-table tbody tr')).toHaveCount(1);
    await expect(page.getByRole('complementary', { name: '服务详情', exact: true })).toContainText('fixture.sales');
    await panel.getByRole('button', { name: '重置筛选', exact: true }).click();
    await expect(panel.locator('.service-table tbody tr')).toHaveCount(4);
    await page.getByRole('searchbox', { name: '搜索服务' }).fill('  FIXTURE.LOGISTICS  ');
    await expect(panel.locator('.service-table tbody tr')).toHaveCount(1);
    await page.getByRole('searchbox', { name: '搜索服务' }).fill('无匹配');
    await expect(page.getByRole('heading', { name: '没有匹配的可见服务', exact: true })).toBeVisible();
    await expect(page.getByRole('complementary', { name: '服务详情', exact: true })).not.toContainText('fixture.sales');
    await page.getByRole('button', { name: '重置筛选，查看全部' }).click();
    await panel.getByRole('button', { name: '测试：物流数据库服务详情', exact: true }).click();
    await expect(page.getByRole('complementary', { name: '服务详情', exact: true })).toContainText('fixture.logistics');
    await shot('catalog-desktop');
    await tab('业务映射').click();
    await expect(panel.locator('.mapping-table tbody tr')).toHaveCount(1);
    await expect(panel).toContainText('绑定已发布不代表销售与物流已经打通');
    assert.equal(await page.locator('.relationship-lines').count(), 0);
    await shot('mappings-desktop');
    checks.push('three tabs; source-to-service filter; search/reset/empty/row details; resource dialog focus; mapping without inferred edges');
    const catalogReads = await page.evaluate(() => window.__hubCalls.length);
    await page.getByRole('button', { name: '\u5173\u7cfb\u56fe\u793a\u4f8b', exact: true }).click();
    const example = page.locator('.relationship-example');
    const exampleDetail = example.getByRole('region', { name: '\u793a\u4f8b\u5173\u7cfb\u9009\u62e9\u8be6\u60c5' });
    await expect(example.locator('.entity-node')).toHaveCount(6);
    await expect(example.locator('.relationship-lines g')).toHaveCount(6);
    await expect(example.locator('.example-field-table tbody tr')).toHaveCount(6);
    assert(await example.locator('.edge').evaluateAll(edges => edges.every(edge => getComputedStyle(edge).strokeDasharray !== 'none')));
    assert.equal(await example.locator('g.selected .edge').evaluate(el => getComputedStyle(el).animationName), 'none', 'reduced motion retains static selection');
    await example.getByRole('button', { name: '\u5ba2\u6237\u793a\u4f8b\u5b9e\u4f53\u8be6\u60c5', exact: true }).hover();
    await expect(example.locator('.relationship-lines g.preview')).toHaveCount(2);
    await expect(exampleDetail).toContainText('sales_order_ref');
    await example.getByRole('button', { name: '\u5ba2\u6237\u793a\u4f8b\u5b9e\u4f53\u8be6\u60c5', exact: true }).click();
    await expect(exampleDetail).toContainText('customer_id');
    const edge = example.getByRole('button', { name: '\u53d1\u8d27\u5355\u5230\u7269\u6d41\u8fd0\u5355\uff0c\u5f85\u786e\u8ba4\u793a\u4f8b\u5173\u7cfb', exact: true });
    await edge.focus(); await page.keyboard.press('Enter');
    await expect(exampleDetail).toContainText('shipment_ref');
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    await example.locator('.graph-canvas').scrollIntoViewIfNeeded();
    const hitPoint = await edge.locator('.edge-hit').evaluate(path => {
      const point = path.getPointAtLength(path.getTotalLength() / 2);
      return new DOMPoint(point.x, point.y).matrixTransform(path.getScreenCTM()).toJSON();
    });
    await page.mouse.click(hitPoint.x, hitPoint.y);
    const animatedEdge = example.locator('g.selected .edge');
    assert.notEqual(await animatedEdge.evaluate(el => getComputedStyle(el).animationName), 'none');
    await expect.poll(() => animatedEdge.evaluate(el => el.getAnimations()[0]?.currentTime ?? 0)).toBeGreaterThan(0);
    await expect.poll(() => animatedEdge.evaluate(el => el.getAnimations().length)).toBe(0);
    await example.getByRole('button', { name: /\u5916\u8d38\u4e0e\u9500\u552e\u8ba2\u5355\u5173\u8054\u4f9d\u636e\u7f3a\u5931/ }).click();
    await expect(exampleDetail).toContainText('\u6682\u65e0\u53ef\u6838\u9a8c\u7684\u5173\u8054\u5b57\u6bb5');
    await example.getByRole('button', { name: '\u9500\u552e\u8ba2\u5355\u5230\u4ea7\u54c1\u793a\u4f8b\u6620\u5c04\u8be6\u60c5', exact: true }).click();
    await expect(exampleDetail).toContainText('\u8ba2\u5355\u884c');
    if (process.argv.includes('--relationship-review')) {
      await page.setViewportSize({ width: 1680, height: 1340 });
      await page.locator('.route-stage').evaluate(el => el.scrollTo(0, 0));
      await shot('relationship-example-desktop');
      for (const width of [1920, 1440, 1280, 1024]) {
        await page.setViewportSize({ width, height: 1000 });
        await page.locator('.route-stage').evaluate(el => el.scrollTo(0, 0));
        assert.equal(await page.locator('.route-stage').evaluate(el => el.scrollWidth > el.clientWidth + 1), false);
        await shot(`relationship-example-${width}`);
      }
      await page.setViewportSize({ width: 1680, height: 1050 });
    }
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.getByRole('button', { name: '\u5df2\u53d1\u5e03\u7ed1\u5b9a', exact: true }).click();
    await expect(panel.locator('.mapping-table tbody tr')).toHaveCount(1);
    assert.equal(await page.locator('.relationship-lines').count(), 0);
    assert.equal(await page.evaluate(() => window.__hubCalls.length), catalogReads, 'example never reads the catalog API');
    checks.push('isolated example graph: nodes/edges/issues/table linked selection, keyboard, finite animation, reduced motion, no extra catalog request; real bindings retained');

    for (const name of ['partial','unknown','empty']) {
      await mode(name);
      if(name==='partial') {await expect(page.locator('.resource-card')).toHaveCount(3);await expect(page.locator('.hub-workspace')).toContainText('目录不完整');}
      else await expect(page.locator('.resource-card')).toHaveCount(0);
      await shot(name);
    }
    for (const name of ['403','404','503','network']) {
      await mode(name); await expect(page.locator('.resource-card')).toHaveCount(0);
      await expect(page.locator('.hub-workspace')).not.toContainText('fixture.sales'); await shot('error-' + name);
    }
    const readsBeforePreview = await page.evaluate(() => window.__hubCalls.length);
    await page.getByRole('button', { name: '演示预览', exact: true }).click();
    await tab('数据源').click();
    await expect(page.locator('.resource-card')).toHaveCount(4);
    await expect(page.locator('.hub-preview-label')).toContainText('演示数据');
    await expect(page.locator('.hub-workspace')).toContainText('当前仅展示演示数据');
    await shot('preview-sources');
    await page.getByRole('button', { name: '销售数据库资源详情', exact: true }).click();
    await expect(page.getByRole('dialog')).toContainText('无真实发布引用');
    await page.keyboard.press('Escape');
    await tab('服务目录').click();
    await expect(panel.locator('.service-table tbody tr')).toHaveCount(7);
    await page.getByRole('searchbox', { name: '搜索服务' }).fill('demo.trade.orders');
    await expect(panel.locator('.service-table tbody tr')).toHaveCount(1);
    await expect(page.getByRole('complementary', { name: '服务详情', exact: true })).toContainText('状态未知 · 演示');
    await panel.getByRole('button', { name: '重置筛选', exact: true }).click();
    await shot('preview-catalog');
    await tab('业务映射').click();
    await expect(panel.locator('.entity-node')).toHaveCount(6);
    await expect(panel.locator('.example-field-table tbody tr')).toHaveCount(6);
    await shot('preview-mappings');
    assert.equal(await page.evaluate(() => window.__hubCalls.length), readsBeforePreview, 'preview interactions do not call the real catalog');
    await page.getByRole('button', { name: '真实目录', exact: true }).click();
    await expect(page.locator('.resource-card')).toHaveCount(0);
    await expect(page.locator('.relationship-example')).toHaveCount(0);
    await expect(page.locator('.hub-workspace')).not.toContainText('demo.sales');
    await mode('delayed');
    await page.getByRole('button', { name: '演示预览', exact: true }).click();
    await page.evaluate(() => window.__hubRelease());
    await expect(page.locator('.hub-preview-label')).toContainText('演示数据');
    await tab('服务目录').click();
    await expect(panel.locator('.service-table tbody tr')).toHaveCount(7);
    await expect(panel).not.toContainText('已撤权旧服务');
    await page.evaluate(() => { window.__hubAuth.accessContext.capabilities = window.__hubAuth.accessContext.capabilities.filter(value => value !== 'system.platform.manage'); });
    await expect(page.locator('.resource-card')).toHaveCount(0);
    await expect(page.getByRole('button', { name: '演示预览', exact: true })).toHaveCount(0);
    await page.evaluate(() => { window.__hubMode='ready'; window.__hubAuth.accessContext.capabilities.push('system.platform.manage'); });
    await expect(page.locator('.resource-card')).toHaveCount(4);
    checks.push('explicit preview after failure: three pages, resource drawer, search/details; no API calls; real-mode retry; stale response and revoked capability clear preview');
    await mode('ready'); await expect(page.locator('.resource-card')).toHaveCount(4);
    await mode('delayed'); await expect(page.locator('.resource-card')).toHaveCount(0);
    await page.evaluate(() => { window.__hubMode='ready'; window.__hubAuth.accessContext = { ...window.__hubAuth.accessContext, authorization_revision:2 }; });
    await expect(page.locator('.resource-card')).toHaveCount(4);
    await page.evaluate(() => window.__hubRelease());
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await expect(page.locator('.resource-card')).toHaveCount(4);
    await tab('服务目录').click();await expect(panel).not.toContainText('已撤权旧服务');
    await page.evaluate(() => {window.__hubMode='403';window.__hubAuth.accessContext.capabilities=window.__hubAuth.accessContext.capabilities.filter(value=>value!=='authorization.grant.read');});
    await expect(page.locator('.resource-card')).toHaveCount(0);
    await expect(page.locator('.hub-workspace')).not.toContainText('fixture.sales');
    await mode('ready');await expect(page.locator('.resource-card')).toHaveCount(4);
    checks.push('partial, unknown, empty, 403/404/503/network; authorization revision invalidation; stale response ignored');
    await tab('数据源').click(); await page.setViewportSize({ width: 390, height: 844 });
    await shot('sources-narrow');
    for(const name of ['服务目录','业务映射']) {await tab(name).click();await shot(name==='服务目录'?'catalog-narrow':'mappings-narrow');}
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth+1), false, 'no document overflow');
    if (process.argv.includes('--theme-review')) {
      await page.setViewportSize({ width: 1680, height: 1200 });
      const expand = page.getByRole('button', { name: '\u5c55\u5f00\u4fa7\u8fb9\u680f', exact: true });
      if (await expand.isVisible()) await expand.click();
      for (const theme of ['original', 'slate', 'violet', 'apricot']) {
        await page.evaluate(async theme => {
          const { useColorTheme } = await import('/src/composables/useColorTheme.ts');
          useColorTheme().setColorTheme(theme);
        }, theme);
        await expect(page.locator('html')).toHaveAttribute('data-color-theme', theme);
        const palette = await page.locator('.hub-workspace').evaluate(el => {
          const parent = getComputedStyle(el.closest('.ai-console')), own = getComputedStyle(el);
          const tokens = ['--console-primary', '--console-primary-ink', '--console-primary-soft', '--console-card-bg', '--console-border', '--console-text-primary'];
          return tokens.map(token => [token, parent.getPropertyValue(token).trim(), own.getPropertyValue(token).trim()]);
        });
        for (const [token, parent, own] of palette) assert.equal(own, parent, `${theme}: inherits ${token}`);
        for (const [index, filename] of ['sources', 'catalog', 'mappings'].entries()) {
          await page.getByRole('tab').nth(index).click();
          await page.locator('.route-stage').evaluate(el => el.scrollTo(0, 0));
          assert.equal(await page.locator('.route-stage').evaluate(el => el.scrollWidth > el.clientWidth + 1), false);
          if (theme === 'apricot' || theme === 'original') await shot(`${filename}-${theme}-review`);
        }
      }
      for (const width of [1920, 1440, 1280, 1024]) {
        await page.setViewportSize({ width, height: 1000 });
        for (const [index, filename] of ['sources', 'catalog', 'mappings'].entries()) {
          await page.getByRole('tab').nth(index).click();
          await page.locator('.route-stage').evaluate(el => el.scrollTo(0, 0));
          assert.equal(await page.locator('.route-stage').evaluate(el => el.scrollWidth > el.clientWidth + 1), false);
          await shot(`${filename}-${width}-review`);
        }
      }
      await page.setViewportSize({ width: 1680, height: 1200 });
      if (await expand.isVisible()) await expand.click();
      await page.evaluate(async () => {
        const { router } = await import('/src/router/index.ts');
        await router.push('/admin/users');
      });
      await expect(page.locator('.user-page .page-header')).toBeVisible();
      await shot('main-system-users-reference');
      await page.evaluate(async () => {
        const { router } = await import('/src/router/index.ts');
        await router.push('/admin/data-services');
      });
      await expect(page.locator('.resource-card')).toHaveCount(4);
      checks.push('all four existing themes inherited; original/apricot three-page screenshots; desktop 1920/1680/1440/1280 and 1024 layouts; existing system header reference');
    }
    await page.evaluate(() => window.__hubAuth.clearSession());
    await expect(page.locator('.resource-card')).toHaveCount(0);
    await expect(page.locator('body')).not.toContainText('fixture.active-registry');
    await page.goto(origin + '/admin/data-services');
    await expect(page.locator('.resource-card')).toHaveCount(4);
    await mode('401'); await expect(page.locator('.resource-card')).toHaveCount(0);
    const calls=await page.evaluate(()=>window.__hubCalls);
    assert.ok(calls.length > 0 && calls.every(call=>call.cache==='no-store' && call.credentials==='include' && !JSON.stringify(call.headers).toLowerCase().includes('x-api-key')));
    assert.deepEqual(errors, []); assert.deepEqual(requests, []);
    checks.push('desktop/narrow no page overflow; logout and 401 clear directory; session-only/no-store; no real backend or external network');
    writeFileSync(path.join(output,'results.json'),JSON.stringify({ fixture_only:true, checks, page_errors:errors, real_api_requests:requests, catalog_fixture_reads:calls.length },null,2));
    console.log(JSON.stringify({ passed:true, checks:checks.length, output }));
  } finally { await browser?.close(); await server.close(); }
}
