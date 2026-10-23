// Exercise the real personnel page with isolated API fixtures, never live accounts.
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium, expect } from '@playwright/test';
import { createServer } from 'vite';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = process.argv[2] ?? path.join(root, '.audit/user-management');
const stamp = '2026-10-22T08:58:00Z';
const capabilities = ['identity.user.read', 'identity.user.create', 'identity.user.edit', 'identity.user.reset_password', 'identity.user.deactivate', 'identity.user.reactivate', 'identity.user.archive', 'identity.user.restore', 'identity.user.purge', 'identity.department.read', 'identity.department.manage', 'identity.department.assign', 'identity.role.assign', 'system.platform.manage'];
const access = { user_id: 'admin', status: 'ACTIVE', roles: [], capabilities, authorization_revision: 1 };
const role = (key, name) => ({ id: key, key, name, type: 'BUILTIN', status: 'ACTIVE', version: 1, protected: true, capability_count: 1, member_count: 1, created_at: stamp, updated_at: stamp });
const roles = [role('admin', '管理员'), role('super_admin', '超级管理员'), role('model_manager', '模型配置管理员'), role('viewer', '只读用户'), role('analyst', '分析人员')];
const departments = ['人事部', '销售部'].map((name, i) => ({ department_id: `dept-${i}`, department_code: i ? 'sales' : 'hr', display_name: name, status: 'ACTIVE', revision: 1, sort_order: i, parent_id: null }));
const actions = Object.fromEntries(['edit', 'reset_password', 'deactivate', 'reactivate', 'archive', 'restore', 'purge'].map(key => [key, { allowed: true, reason: null }]));
const users = ['admin', '张三', '鲁峰', ...Array.from({ length: 20 }, (_, i) => `历史人员 ${i + 1}`)].map((name, i) => ({
  user_id: i ? `user-${i}` : 'admin', username: i ? `dhe${String(i).padStart(4, '0')}` : 'admin', display_name: name,
  role: i === 0 ? 'admin' : i === 2 ? 'analyst' : 'viewer', status: i < 3 ? 'ACTIVE' : 'ARCHIVED', is_active: i < 3,
  email: i ? `person${i}@example.invalid` : 'admin@example.invalid', primary_department_id: i === 1 || i === 2 ? departments[i - 1].department_id : null,
  primary_department: i === 1 || i === 2 ? departments[i - 1] : null, must_change_password: false, locked_until: null,
  last_login_at: i < 3 ? stamp : null, roles: i === 0 ? roles.slice(0, 3) : [roles[i === 2 ? 4 : 3]], role_assignments: [],
  actions: i === 0 ? { ...actions, deactivate: { allowed: false, reason: '不能停用当前登录账号' }, archive: { allowed: false, reason: '不能归档当前登录账号' } } : { ...actions },
}));
let responseStatus = 200;
const requests = [], writes = [], errors = [], checks = [];
const entry = `
import { createApp } from 'vue'; import { createPinia } from 'pinia'; import { createRouter, createWebHistory } from 'vue-router';
import AppShell from '/src/components/AppShell.vue'; import ConsoleLayout from '/src/modules/console/layout/ConsoleLayout.vue';
import Page from '/src/modules/console/pages/UserManagementPage.vue'; import AppSelect from '/src/components/ui/AppSelect.vue';
import { useAuthStore } from '/src/stores/auth.ts'; import { initializeColorTheme, useColorTheme } from '/src/composables/useColorTheme.ts';
import '/src/styles/tokens.css'; import '/src/styles/themes.css';
const pinia = createPinia(); const auth = useAuthStore(pinia);
auth.user = ${JSON.stringify(users[0])}; auth.accessContext = ${JSON.stringify(access)}; auth.initialized = true;
const router = createRouter({ history: createWebHistory(), routes: [{ path: '/admin', component: ConsoleLayout, children: [{ path: 'users', component: Page }] }] });
initializeColorTheme(); window.personnelTheme = useColorTheme(); window.personnelAuth = auth;
createApp(AppShell).component('AppSelect', AppSelect).use(pinia).use(router).mount('#app');`;
const server = await createServer({ root, mode: 'test', cacheDir: path.join(output, 'vite-cache'), server: { host: '127.0.0.1', port: 0, open: false },
  plugins: [{ name: 'personnel-review', resolveId(id) { if (id === 'virtual:personnel-review') return '\0personnel-review'; }, load(id) { if (id === '\0personnel-review') return entry; },
    configureServer(vite) { vite.middlewares.use(async (req, res, next) => {
      if (req.url?.split('?')[0] !== '/admin/users') return next();
      res.setHeader('Content-Type', 'text/html');
      res.end(await vite.transformIndexHtml(req.url, '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>人员管理 · 隔离验证</title></head><body><div id="app"></div><script type="module" src="/@id/virtual:personnel-review"></script></body></html>'));
    }); },
  }],
});
let browser;
try {
  await server.listen(); const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
  browser = await chromium.launch({ headless: true, ...(existsSync('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe') ? { executablePath: 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' } : {}) });
  const page = await browser.newPage({ viewport: { width: 1600, height: 1050 }, reducedMotion: 'reduce' });
  await page.addInitScript(() => localStorage.setItem('dhe.color-theme', 'butter'));
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', async route => {
    const url = new URL(route.request().url()); const method = route.request().method();
    if (url.origin !== origin) return route.abort();
    if (!url.pathname.startsWith('/api/')) return route.continue();
    requests.push(url.pathname + url.search);
    const reply = (json, status = 200) => route.fulfill({ json, status });
    if (method !== 'GET') writes.push({ path: url.pathname, method, body: route.request().postDataJSON() });
    if (url.pathname === '/api/auth/me/access-context') return reply(access);
    if (url.pathname === '/api/admin/users' && method === 'GET') {
      if (responseStatus !== 200) return reply({ detail: '人员目录暂不可用' }, responseStatus);
      const query = url.searchParams.get('q') ?? ''; const status = url.searchParams.get('status');
      const matches = users.filter(user => [user.display_name, user.username, user.email, user.primary_department?.display_name].some(value => value?.includes(query)));
      const filtered = matches.filter(user => status === 'ALL' ? user.status !== 'ARCHIVED' : user.status === status);
      const page = Number(url.searchParams.get('page')); const size = Number(url.searchParams.get('page_size'));
      return reply({ items: filtered.slice((page - 1) * size, page * size), total: filtered.length, page, page_size: size,
        status_counts: Object.fromEntries(['ACTIVE', 'DISABLED', 'ARCHIVED'].map(key => [key.toLowerCase(), matches.filter(user => user.status === key).length])), active_admin_count: 1, locked_count: matches.filter(user => user.locked_until).length });
    }
    if (url.pathname === '/api/admin/departments') return reply(departments);
    if (url.pathname === '/api/admin/roles') return reply({ items: roles });
    if (url.pathname.endsWith('/roles') && method === 'GET') return reply({ user_id: 'admin', status: 'ACTIVE', assignments: [], roles: users[0].roles, capabilities, authorization_revision: 1, compatibility_role: 'admin' });
    if (url.pathname.endsWith('/memberships')) return reply([]);
    if (url.pathname === '/api/admin/users/user-1' && method === 'PATCH') { Object.assign(users[1], route.request().postDataJSON()); return reply(users[1]); }
    if (url.pathname === '/api/report-notifications') return reply({ items: [], unread_count: 0 });
    return reply({ detail: 'Isolated personnel: endpoint not mocked' }, 503);
  });
  mkdirSync(output, { recursive: true });
  await page.goto(origin + '/admin/users');
  const surface = page.locator('.user-page'); const rows = surface.locator('.directory tbody tr');
  const filters = surface.getByRole('group', { name: '用户状态' });
  const selectStatus = async name => { await filters.getByRole('button', { name }).click(); await expect(surface.locator('.filter-result')).not.toHaveText('正在加载人员…'); };
  await expect(rows).toHaveCount(3);
  await expect(surface.locator('.total-count')).toHaveText('全部人员 23 人（含归档）');
  await expect(filters.getByRole('button', { name: '全部（不含归档） 3' })).toHaveAttribute('aria-pressed', 'true');
  await expect(filters.getByRole('button', { name: '已归档 20' })).toBeVisible();
  await page.mouse.move(0, 0); await page.screenshot({ path: path.join(output, 'personnel-desktop.png'), fullPage: true });
  assert(await surface.locator('.table-wrap').evaluate(el => el.clientHeight <= el.querySelector('table').clientHeight + 2), 'table should not have empty stretched space');
  assert((await surface.locator('.directory').boundingBox()).height < 560, 'three-person directory should shrink to content');
  assert((await rows.first().boundingBox()).height < 110, 'multiple roles should not make a tall row');
  assert(await rows.first().evaluate(el => el.querySelector('.action-menu__trigger').getBoundingClientRect().right <= el.getBoundingClientRect().right - 8), 'row actions fit inside the last column');
  checks.push('23 including archived / 3 in default results; content-sized directory and compact multi-role rows');
  await selectStatus('已归档 20'); await expect(rows).toHaveCount(10);
  await expect(surface.locator('.pagination')).toContainText('当前筛选 20 人');
  await surface.getByRole('button', { name: '下一页' }).click(); await expect(rows.first()).toContainText('历史人员 11');
  await filters.getByRole('button', { name: '使用中 3' }).focus(); await page.keyboard.press('Enter'); await expect(rows).toHaveCount(3);
  await expect(surface.locator('.pagination')).toContainText('第 1 / 1 页');
  await surface.getByRole('searchbox', { name: '搜索人员' }).fill('张三'); await expect(rows).toHaveCount(1);
  await expect(surface.locator('.total-count')).toContainText('搜索匹配 1 人');
  await expect(surface.locator('.directory-stats')).toContainText('全局在用管理员1');
  await selectStatus('已归档 0'); await expect(rows).toContainText('没有符合当前条件的人员');
  await surface.getByRole('searchbox', { name: '搜索人员' }).fill('');
  await expect(filters.getByRole('button', { name: '全部（不含归档） 3' })).toBeVisible();
  await selectStatus('全部（不含归档） 3'); await expect(rows).toHaveCount(3);
  checks.push('status filters, pagination reset, search-scoped counts, global administrator count, empty state, keyboard selection');
  await surface.getByRole('button', { name: '管理admin的角色' }).click();
  const dialog = page.getByRole('dialog', { name: 'admin的角色分配' }); await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: '完成', exact: true }).click();
  await expect(surface.getByRole('button', { name: '管理admin的角色' })).toBeFocused();
  await rows.first().getByRole('button', { name: '更多操作' }).click();
  await expect(page.getByRole('menuitem', { name: /停用.*不能停用当前登录账号/ })).toBeDisabled();
  await page.keyboard.press('Escape');
  await rows.nth(1).getByRole('button', { name: '编辑', exact: true }).click();
  const editor = surface.locator('form.modal');
  await editor.getByLabel('显示姓名', { exact: true }).fill('张三（已核对）');
  await editor.getByRole('button', { name: '保存', exact: true }).click();
  await expect(editor).toHaveCount(0); await expect(rows.nth(1)).toContainText('张三（已核对）');
  await surface.locator('.notice button').click();
  assert.deepEqual(writes, [{ path: '/api/admin/users/user-1', method: 'PATCH', body: { display_name: '张三（已核对）', email: 'person1@example.invalid' } }]);
  checks.push('role dialog and focus return, disabled lifecycle action with reason, isolated edit preserves payload and refresh');
  users[1].display_name = '张三';
  users[2].locked_until = '2099-01-01T00:00:00Z'; users[2].must_change_password = true;
  await surface.getByRole('button', { name: '刷新', exact: true }).click();
  await expect(rows.nth(2)).toContainText('已锁定'); await expect(rows.nth(2)).toContainText('待修改初始密码');
  users[2].locked_until = null; users[2].must_change_password = false;
  await surface.getByRole('button', { name: '刷新', exact: true }).click(); await expect(rows.nth(2)).not.toContainText('已锁定');
  for (const width of [1280, 768, 390]) {
    await page.setViewportSize({ width, height: 1000 });
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `no page overflow at ${width}`);
    await page.screenshot({ path: path.join(output, `personnel-${width}.png`), fullPage: true });
  }
  await surface.getByRole('region', { name: '人员列表' }).evaluate(el => { el.scrollLeft = el.scrollWidth; });
  await expect(rows.first().getByRole('button', { name: '更多操作' })).toBeInViewport();
  await rows.first().getByRole('button', { name: '更多操作' }).click(); await expect(page.getByRole('menu')).toBeInViewport(); await page.keyboard.press('Escape');
  await page.setViewportSize({ width: 1600, height: 1050 });
  await page.evaluate(() => window.personnelTheme.setColorTheme('original')); await page.mouse.click(110, 120);
  await page.screenshot({ path: path.join(output, 'personnel-original.png'), fullPage: true });
  checks.push('locked account, password-change flag, 1280/768/390 layouts, mobile horizontal table and visible action menu, alternate theme');
  await page.evaluate(() => { window.personnelAuth.accessContext.capabilities = ['identity.user.read']; });
  await expect(surface.getByRole('button', { name: '新增人员' })).toHaveCount(0);
  await expect(surface.getByRole('button', { name: '部门目录' })).toHaveCount(0);
  await expect(surface.locator('.role-manage-link')).toHaveCount(0); await expect(surface.locator('.action-group button')).toHaveCount(0);
  responseStatus = 503; await surface.getByRole('button', { name: '刷新', exact: true }).click();
  await expect(surface.getByRole('alert')).toContainText('人员目录暂不可用');
  responseStatus = 200; await surface.getByRole('button', { name: '刷新', exact: true }).click(); await expect(surface.getByRole('alert')).toHaveCount(0);
  checks.push('read-only capabilities hide writes; fetch error and refresh recovery');
  assert.equal(errors.length, 0, errors.join('\n'));
  writeFileSync(path.join(output, 'checks.json'), JSON.stringify({ checks, errors, writes, requests }, null, 2));
  console.log(JSON.stringify({ checks, errors, output }, null, 2));
} finally { await browser?.close(); await server.close(); }
