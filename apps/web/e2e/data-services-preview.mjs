// Local browser fixture: real shell and route, in-memory identity, no live backend.
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium, expect } from '@playwright/test';
import { createServer } from 'vite';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = path.join(root, '.audit/data-services-redesign');
const baseline = process.argv.includes('--baseline');
const serve = process.argv.includes('--serve');
const capabilities = [...readFileSync(path.join(root, 'src/types/identity.ts'), 'utf8')
  .matchAll(/\| "([a-z_.]+)"/g)].map(match => match[1]);
const entry = `
import { createApp } from 'vue';
import { createPinia } from 'pinia';
import AppShell from '/src/components/AppShell.vue';
import { router } from '/src/router/index.ts';
import { useAuthStore } from '/src/stores/auth.ts';
import '/src/styles/tokens.css';
import '/src/styles/themes.css';
import { initializeColorTheme } from '/src/composables/useColorTheme.ts';
localStorage.setItem('dhe.color-theme', 'apricot');
initializeColorTheme();
const pinia = createPinia();
const auth = useAuthStore(pinia);
auth.user = { user_id: 'hub-preview', username: 'preview', display_name: '演示管理员',
  status: 'ACTIVE', role: 'admin', department: '演示环境', must_change_password: false };
auth.initialized = true;
auth.accessContext = { user_id: 'hub-preview', status: 'ACTIVE',
  roles: [{ key: 'super_admin', name: '演示管理员', type: 'SYSTEM' }],
  capabilities: ${JSON.stringify(capabilities)}, authorization_revision: 1 };
// The shell's unrelated background requests stay offline as well.
window.fetch = async () => new Response(JSON.stringify({ detail: 'Offline UI preview' }),
  { status: 503, headers: { 'Content-Type': 'application/json' } });
createApp(AppShell).use(pinia).use(router).mount('#app');`;
const server = await createServer({
  root, mode: 'test', cacheDir: path.join(root, '.audit/vite-cache'),
  server: { host: '127.0.0.1', port: serve ? 5187 : 5188, strictPort: true, open: false },
  plugins: [{
    name: 'data-services-preview',
    resolveId(id) { if (id === 'virtual:hub-preview') return '\0hub-preview'; },
    load(id) { if (id === '\0hub-preview') return entry; },
    configureServer(vite) {
      vite.middlewares.use(async (req, res, next) => {
        if (req.url?.split('?')[0] !== '/admin/data-services') return next();
        res.setHeader('Content-Type', 'text/html');
        res.end(await vite.transformIndexHtml('/admin/data-services',
          '<!doctype html><html lang="zh-CN"><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>Data Service Hub · 演示预览</title></head><body><div id="app"></div><script type="module" src="/@id/virtual:hub-preview"></script></body></html>'));
      });
    },
  }],
});
await server.listen();
const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
if (serve) {
  console.log(`Offline preview: ${origin}/admin/data-services`);
} else {
  let browser;
  try {
    browser = await chromium.launch({ headless: true,
      ...(existsSync('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')
        ? { executablePath: 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' } : {}),
    });
    const page = await browser.newPage({ viewport: { width: 1680, height: 1050 }, reducedMotion: 'reduce' });
    const errors = [], apiRequests = [], checks = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/*', route => {
      const url = new URL(route.request().url());
      if (url.pathname.startsWith('/api/')) apiRequests.push(url.pathname);
      return url.origin !== origin || url.pathname.startsWith('/api/') ? route.abort() : route.continue();
    });
    mkdirSync(output, { recursive: true });
    await page.goto(origin + '/admin/data-services');
    await expect(page.getByRole('heading', { name: '数据服务', exact: true })).toBeVisible();
    await page.screenshot({ path: path.join(output, baseline ? 'baseline.png' : 'sources-desktop.png'), fullPage: true, animations: 'disabled' });
    if (!baseline) {
      const panel = page.locator('[role="tabpanel"]:visible');
      const tab = name => page.getByRole('tab', { name, exact: true });
      const select = async (name, option) => {
        await page.getByRole('combobox', { name }).click();
        await page.getByRole('option', { name: option, exact: true }).click();
      };
      const screenshot = async name => {
        await page.evaluate(async () => {
          document.querySelector('.route-stage')?.scrollTo(0, 0);
          await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        });
        await page.screenshot({ path: path.join(output, name + '.png'), fullPage: true, animations: 'disabled' });
      };
      const noOverflow = async () => {
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1), false);
        assert.equal(await page.locator('.route-stage').evaluate(el => el.scrollWidth > el.clientWidth + 1), false);
      };
      await expect(panel.locator('.resource-card')).toHaveCount(4);
      const columns = await panel.locator('.resource-card').evaluateAll(elements => new Set(elements.map(el => Math.round(el.getBoundingClientRect().top))).size);
      assert.equal(columns, 1, 'four resources share one row at 1680px');
      await noOverflow();
      await expect(panel.getByRole('heading', { name: '资源状态清单' })).toBeVisible();
      await page.getByRole('button', { name: '企业知识库资源详情', exact: true }).click();
      await expect(page.getByRole('dialog')).toContainText('未验证');
      await screenshot('resource-detail-desktop');
      await page.keyboard.press('Tab');
      await expect(page.getByRole('region', { name: '详情内容' })).toBeFocused();
      await page.keyboard.press('Escape');
      await expect(page.getByRole('button', { name: '企业知识库资源详情', exact: true })).toBeFocused();
      await page.getByRole('button', { name: '查看销售数据库的演示服务' }).click();
      const serviceRows = panel.locator('.service-table tbody tr');
      const details = page.getByRole('complementary', { name: '服务详情' });
      await expect(serviceRows).toHaveCount(2);
      await page.getByRole('button', { name: '重置筛选', exact: true }).click();
      await expect(serviceRows).toHaveCount(7);
      await screenshot('catalog-desktop');
      await select('来源筛选', '销售数据库');
      await select('能力类型筛选', '明细查询');
      await select('发布状态筛选', '未发布 · 演示');
      await page.getByRole('searchbox').fill('  DEMO.SALES  ');
      await expect(serviceRows).toHaveCount(1);
      await expect(details).toContainText('销售订单查询');
      await expect(details).toContainText('order_no');
      await page.getByRole('searchbox').fill('无匹配服务');
      await expect(page.getByRole('heading', { name: '没有匹配的演示服务' })).toBeVisible();
      await expect(details).toContainText('暂无可选服务');
      await expect(details).not.toContainText('order_no');
      await page.getByRole('button', { name: '重置筛选，查看全部' }).click();
      await serviceRows.filter({ hasText: '物流运单查询' }).locator('td').first().click();
      await expect(details).toContainText('tracking_no');
      await panel.getByRole('button', { name: '外贸订单查询详情', exact: true }).click();
      await expect(details).toContainText('输出结构尚未确认');
      await expect(details).toContainText('状态未知 · 演示');
      await panel.getByRole('button', { name: /销售经营概览 销售数据库/ }).focus();
      await page.keyboard.press('Enter');
      await expect(details).toContainText('start_date');
      await tab('数据源').click();
      await panel.getByRole('button', { name: /失败状态示例/ }).click();
      await expect(serviceRows).toHaveCount(1);
      await expect(details).toContainText('没有真实发布任务或错误日志');
      await expect(details.locator('.limitation')).toHaveClass(/failed/);
      await screenshot('catalog-failure');
      await page.getByRole('button', { name: '重置筛选', exact: true }).click();
      checks.push('resource details, source-to-catalog and task links; search/source/capability/status combinations; row/keyboard selection, empty recovery, failure and unknown states');

      await tab('业务映射').click();
      await expect(panel.locator('.entity-node')).toHaveCount(6);
      await expect(panel.locator('.relationship-lines g')).toHaveCount(6);
      await expect(panel.locator('.mapping-table tbody tr')).toHaveCount(6);
      await screenshot('mapping-desktop');
      const mappingDetails = page.getByRole('region', { name: '映射选择详情' });
      await page.getByRole('button', { name: '客户实体详情', exact: true }).click();
      await expect(mappingDetails).toContainText('customer_id');
      await expect(mappingDetails).toContainText('相关待确认关联');
      const relation = panel.getByRole('button', { name: '发货单到物流运单，待确认关系', exact: true });
      await relation.focus();
      await page.keyboard.press('Enter');
      await expect(mappingDetails).toContainText('shipment_ref');
      await panel.getByRole('button', { name: '销售订单到产品映射详情', exact: true }).click();
      await expect(mappingDetails).toContainText('订单行');
      await panel.getByRole('button', { name: /外贸与销售订单关联依据缺失/ }).click();
      await expect(mappingDetails).toContainText('暂无可核验的关联字段');
      await expect(panel.locator('.mapping-table tr.selected')).toContainText('外贸订单');
      assert(await panel.locator('.edge').evaluateAll(edges => edges.every(edge => getComputedStyle(edge).strokeDasharray !== 'none')), 'all unapproved edges remain dashed');
      await panel.getByRole('button', { name: '销售订单到发货单映射详情', exact: true }).click();
      await screenshot('mapping-selected');
      await tab('业务映射').focus();
      await page.keyboard.press('Home');
      await expect(tab('数据源')).toBeFocused();
      await page.keyboard.press('ArrowRight');
      await expect(tab('服务目录')).toHaveAttribute('aria-selected', 'true');
      await page.keyboard.press('End');
      await expect(tab('业务映射')).toBeFocused();
      checks.push('six entity nodes, six dashed relationships, issues/table/graph linked selection, keyboard edges, missing mapping fields, keyboard tabs');

      for (const width of [1440, 1280, 1024, 760]) {
        await page.setViewportSize({ width, height: 1000 });
        for (const [name, filename] of [['数据源', 'sources'], ['服务目录', 'catalog'], ['业务映射', 'mapping']]) {
          await tab(name).click();
          await noOverflow();
          await screenshot(`${filename}-${width}`);
          if (name === '数据源' && width === 1440) {
            const rowCount = await panel.locator('.resource-card').evaluateAll(elements => new Set(elements.map(el => Math.round(el.getBoundingClientRect().top))).size);
            assert.equal(rowCount, 2, 'medium desktop uses two columns');
          }
        }
      }
      checks.push('1680/1440/1280 desktop and 1024/760 narrow windows; local table/graph scrolling and no document or workspace overflow');
      await page.setViewportSize({ width: 1680, height: 1200 });
      await page.getByRole('button', { name: '\u5c55\u5f00\u4fa7\u8fb9\u680f', exact: true }).click();
      for (const [index, filename] of ['sources', 'catalog', 'mapping'].entries()) {
        await page.getByRole('tab').nth(index).click();
        await noOverflow();
        await screenshot(`${filename}-review`);
      }
      assert.deepEqual(errors, []);
      assert.deepEqual(apiRequests, []);

    }
    assert.deepEqual(errors, []);
    assert.deepEqual(apiRequests, []);
    writeFileSync(path.join(output, baseline ? 'baseline.json' : 'results.json'), JSON.stringify({ checks, errors, apiRequests }, null, 2));
    console.log(JSON.stringify({ output, checks, errors, apiRequests }));
  } finally {
    await browser?.close();
    await server.close();
  }
}
