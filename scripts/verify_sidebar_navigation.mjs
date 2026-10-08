// Render the real shell with isolated fixture identity; never access live APIs.
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium, expect } from '../apps/web/node_modules/@playwright/test/index.mjs';
import { createServer } from '../apps/web/node_modules/vite/dist/node/index.js';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = path.join(root, 'logs/sidebar-navigation-20260914');
const capabilities = [...readFileSync(path.join(root, 'apps/web/src/types/identity.ts'), 'utf8')
  .matchAll(/\| "([a-z_.]+)"/g)].map(match => match[1]);
const entry = `
import { createApp } from 'vue';
import { createPinia } from 'pinia';
import { createRouter, createMemoryHistory } from 'vue-router';
import AppShell from '/src/components/AppShell.vue';
import HomeView from '/src/views/HomeView.vue';
import { useAuthStore } from '/src/stores/auth.ts';
import '/src/styles/tokens.css';
const router = createRouter({ history: createMemoryHistory(), routes: [
  { path: '/', component: HomeView },
  { path: '/:pathMatch(.*)*', component: { template: '<div style="padding:40px">导航交互验证页面</div>' } },
] });
const pinia = createPinia();
const auth = useAuthStore(pinia);
auth.user = { user_id: 'sidebar-fixture', username: 'admin', display_name: 'admin',
  status: 'ACTIVE', role: 'admin', department: 'IT', must_change_password: false };
auth.initialized = true;
window.setNavigationCapabilities = (keys) => {
  auth.accessContext = { user_id: 'sidebar-fixture', status: 'ACTIVE',
    roles: keys.length > 10 ? [{ key: 'super_admin', name: '超级管理员', type: 'SYSTEM' }] : [],
    capabilities: keys, authorization_revision: (auth.accessContext?.authorization_revision ?? 0) + 1 };
};
window.setNavigationCapabilities(${JSON.stringify(capabilities)});
window.navigationRouter = router;
createApp(AppShell).use(pinia).use(router).mount('#app');`;
const server = await createServer({
  root: path.join(root, 'apps/web'), mode: 'test',
  define: { 'import.meta.env.VITE_AI_CONSOLE_MOCK': '"true"' },
  server: { host: '127.0.0.1', port: 0, open: false },
  plugins: [{
    name: 'sidebar-navigation-check',
    resolveId(id) { if (id === 'virtual:sidebar-check') return '\0sidebar-check'; },
    load(id) { if (id === '\0sidebar-check') return entry; },
    configureServer(vite) {
      vite.middlewares.use('/__sidebar-check', async (_req, res) => {
        res.setHeader('Content-Type', 'text/html');
        res.end(await vite.transformIndexHtml('/__sidebar-check', '<!doctype html><html lang="zh-CN"><meta name="viewport" content="width=device-width,initial-scale=1"><div id="app"></div><script type="module" src="/@id/virtual:sidebar-check"></script></html>'));
      });
    },
  }],
});
let browser;
const checks = [];
try {
  await server.listen();
  const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
  browser = await chromium.launch({ headless: true,
    ...(existsSync('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')
      ? { executablePath: 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' } : {}),
  });
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, reducedMotion: 'reduce' });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) return route.abort();
    if (url.pathname === '/api/knowledge-bases/accessible') return route.fulfill({ json: {
      schema_version: 'readable-knowledge-base-catalog.v1', knowledge_bases: [],
      catalog_visibility: 'platform_manager', unavailable_count: 0,
    } });
    if (url.pathname === '/api/report-notifications') return route.fulfill({ json: { items: [], unread_count: 0 } });
    if (url.pathname.startsWith('/api/')) return route.fulfill({ status: 503, json: { detail: 'Isolated navigation preview' } });
    return route.continue();
  });
  mkdirSync(output, { recursive: true });
  await page.goto(origin + '/__sidebar-check');
  const nav = page.getByRole('navigation', { name: '一级导航' });
  await expect(nav.locator('.menu-item')).toHaveCount(9);
  await expect(nav.locator('.navigation-submenu')).toHaveCount(0);
  await expect(nav.getByRole('link', { name: '工作台', exact: true })).toHaveAttribute('aria-current', 'page');
  await page.screenshot({ path: path.join(output, 'desktop-home.png') });
  await page.locator('.sidebar').screenshot({ path: path.join(output, 'sidebar.png') });
  checks.push('admin: six links and three collapsed groups');

  await nav.getByRole('button', { name: '运行与质量', exact: true }).click();
  await expect(nav.getByRole('link', { name: '请求诊断', exact: true })).toBeVisible();
  await nav.getByRole('button', { name: '组织与权限', exact: true }).click();
  await expect(nav.locator('.navigation-submenu')).toHaveCount(1);
  await expect(nav.getByRole('link', { name: '请求诊断', exact: true })).toHaveCount(0);
  const users = nav.getByRole('link', { name: '人员管理', exact: true });
  await users.click();
  await expect(users).toHaveAttribute('aria-current', 'page');
  await users.focus();
  await users.press('Escape');
  await expect(nav.locator('.navigation-submenu')).toHaveCount(0);
  await expect(nav.getByRole('button', { name: '组织与权限', exact: true })).toBeFocused();
  await page.evaluate(() => window.navigationRouter.push('/admin/model-config'));
  await expect(nav.getByRole('link', { name: '模型配置', exact: true })).toHaveAttribute('aria-current', 'page');
  checks.push('exclusive accordion, nested navigation, keyboard close, direct-route expansion');

  await page.evaluate(() => window.setNavigationCapabilities([]));
  await expect(nav.locator('.menu-item')).toHaveCount(3);
  await expect(nav.locator('.navigation-submenu')).toHaveCount(0);
  await expect(nav.getByRole('heading', { name: '管理控制台' })).toHaveCount(0);
  await page.evaluate(() => window.setNavigationCapabilities(['report.schedule.manage']));
  await expect(nav.getByRole('link', { name: '定时报告', exact: true })).toBeVisible();
  await expect(nav.locator('.menu-trigger')).toHaveCount(0);
  await expect(nav.getByRole('link', { name: '报告通知', exact: true })).toHaveCount(0);
  checks.push('permission revocation clears children; schedule-only user sees only authorized report');
  await page.evaluate(keys => window.setNavigationCapabilities(keys), capabilities);

  for (const [width, height] of [[1440, 900], [1280, 600], [768, 800], [390, 844]]) {
    await page.setViewportSize({ width, height });
    await page.goto(origin + '/__sidebar-check');
    await expect(nav.locator('.menu-item')).toHaveCount(9);
    await expect(nav.locator('.menu-trigger[aria-expanded="true"]')).toHaveCount(0);
    await expect(nav.locator('.navigation-submenu')).toHaveCount(0);
    if (width < 1100) {
      await expect(page.locator('.sidebar')).toHaveClass(/collapsed/);
      await nav.getByRole('button', { name: '平台配置', exact: true }).click();
    } else {
      await nav.getByRole('button', { name: '平台配置', exact: true }).click();
    }
    await expect(nav.getByRole('link', { name: '模型配置', exact: true })).toBeVisible();
    await nav.getByRole('link', { name: '模型配置', exact: true }).scrollIntoViewIfNeeded();
    const bounds = await page.evaluate(() => {
      const nav = document.querySelector('.menu-section');
      const footer = document.querySelector('.sidebar-footer').getBoundingClientRect();
      const rail = document.querySelector('.sidebar').getBoundingClientRect();
      return { footerBottom: footer.bottom, navBottom: nav.getBoundingClientRect().bottom,
        footerTop: footer.top, railWidth: rail.width, navOverflow: nav.scrollWidth > nav.clientWidth + 1 };
    });
    assert(bounds.footerBottom <= height + 1, 'account footer remains on screen');
    assert(bounds.navBottom <= bounds.footerTop, 'menu scroll stays above footer');
    assert(!bounds.navOverflow && bounds.railWidth < width, 'sidebar stays inside viewport');
    await page.screenshot({ path: path.join(output, `expanded-${width}.png`) });
    if (width < 1100) {
      await nav.getByRole('link', { name: '模型配置', exact: true }).click();
      await expect(page.locator('.sidebar')).toHaveClass(/collapsed/);
      await page.getByRole('button', { name: '展开侧边栏', exact: true }).click();
      await expect(nav.getByRole('link', { name: '模型配置', exact: true })).toBeVisible();
      await page.getByRole('button', { name: '关闭导航', exact: true }).click({ position: { x: width - 10, y: 20 } });
      await expect(page.locator('.sidebar')).toHaveClass(/collapsed/);
    }
    checks.push(`viewport ${width}x${height}: menu access, bounded scrolling and fixed footer`);
  }
  assert.deepEqual(errors, []);
  writeFileSync(path.join(output, 'results.json'), JSON.stringify({ checks, errors }, null, 2));
  console.log(JSON.stringify({ checks, errors }, null, 2));
} finally {
  await browser?.close();
  await server.close();
}
