// Real page and shell with isolated API fixtures; never writes to a live account.
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium, expect } from '@playwright/test';
import { createServer } from 'vite';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = process.argv[2] ?? path.join(root, '.audit/profile-center');
const capabilities = [...readFileSync(path.join(root, 'src/types/identity.ts'), 'utf8').matchAll(/\| "([a-z_.]+)"/g)].map(match => match[1]);
const user = {
  user_id: 'profile-review-user', username: 'admin', display_name: '陈晓', role: 'admin',
  status: 'ACTIVE', is_active: true, email: 'review@example.com', phone: '', position: '知识运营负责人',
  department: '运营管理部', primary_department_id: 'review-department',
  primary_department: { department_id: 'review-department', department_code: 'OPS', display_name: '运营管理部', status: 'ACTIVE' },
  timezone: 'Asia/Shanghai', language: 'zh-CN', must_change_password: false,
  failed_login_count: 0, locked_until: null, last_login_at: '2026-10-22T05:38:14Z',
  created_at: '2026-07-15T00:00:00Z', updated_at: null,
};
const access = { user_id: user.user_id, status: 'ACTIVE', roles: [{ key: 'super_admin', name: '超级管理员', type: 'BUILTIN' }], capabilities, authorization_revision: 1 };
let preferences = { default_kb_id: null, page_size: 10, streaming_output: true, updated_at: null };
let sessions = [
  { session_id: 'current', is_current: true, created_at: '2026-10-22T02:00:00Z', last_seen_at: '2026-10-22T07:00:00Z', expires_at: '2026-10-23T02:00:00Z' },
  { session_id: 'other', is_current: false, created_at: '2026-10-21T02:00:00Z', last_seen_at: '2026-10-21T07:00:00Z', expires_at: '2026-10-23T02:00:00Z' },
];
let preferenceFailure = false;
const writes = [], checks = [], errors = [];
const entry = `
import { createApp } from 'vue'; import { createPinia } from 'pinia';
import AppShell from '/src/components/AppShell.vue'; import AppSelect from '/src/components/ui/AppSelect.vue';
import { router } from '/src/router/index.ts'; import { useAuthStore } from '/src/stores/auth.ts';
import { initializeColorTheme, useColorTheme } from '/src/composables/useColorTheme.ts';
import '/src/styles/tokens.css'; import '/src/styles/themes.css';
const pinia = createPinia(); const auth = useAuthStore(pinia);
auth.user = ${JSON.stringify(user)}; auth.accessContext = ${JSON.stringify(access)}; auth.initialized = true;
window.profileAuth = auth; window.profileTheme = useColorTheme();
initializeColorTheme();
createApp(AppShell).component('AppSelect', AppSelect).use(pinia).use(router).mount('#app');`;
const server = await createServer({ root, mode: 'test', cacheDir: path.join(output, 'vite-cache'), server: { host: '127.0.0.1', port: 0, open: false },
  plugins: [{ name: 'profile-review',
    resolveId(id) { if (id === 'virtual:profile-review') return '\0profile-review'; },
    load(id) { if (id === '\0profile-review') return entry; },
    configureServer(vite) {
      vite.middlewares.use(async (req, res, next) => {
        if (req.url?.split('?')[0] !== '/admin/profile') return next();
        res.setHeader('Content-Type', 'text/html');
        res.end(await vite.transformIndexHtml(req.url, '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>个人中心 · 隔离验证</title></head><body><div id="app"></div><script type="module" src="/@id/virtual:profile-review"></script></body></html>'));
      });
    },
  }],
});
let browser;
try {
  await server.listen();
  const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
  browser = await chromium.launch({ headless: true, ...(existsSync('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe') ? { executablePath: 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' } : {}) });
  const page = await browser.newPage({ viewport: { width: 1600, height: 1540 }, reducedMotion: 'reduce' });
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) return route.abort();
    if (!url.pathname.startsWith('/api/')) return route.continue();
    const method = route.request().method();
    const body = route.request().postDataJSON();
    if (method !== 'GET') writes.push({ path: url.pathname, method, body });
    const reply = (json, status = 200) => route.fulfill({ json, status });
    if (url.pathname === '/api/auth/me') {
      if (method === 'PATCH') Object.assign(user, body);
      return reply(user);
    }
    if (url.pathname === '/api/auth/me/access-context') return reply(access);
    if (url.pathname === '/api/auth/me/preferences') {
      if (preferenceFailure) return reply({ detail: '偏好服务暂时不可用' }, 503);
      if (method === 'PUT') preferences = { ...preferences, ...body, updated_at: '2026-10-22T08:00:00Z' };
      return reply(preferences);
    }
    if (url.pathname === '/api/admin/kb') return reply([{ kb_id: 'review-kb', name: '企业制度知识库' }]);
    if (url.pathname === '/api/auth/me/sessions') return reply(sessions);
    if (url.pathname === '/api/auth/me/sessions/revoke-others') { sessions = sessions.filter(item => item.is_current); return reply({ revoked: 1 }); }
    if (url.pathname === '/api/auth/change-password') return reply({ detail: '当前密码不正确。' }, 401);
    if (url.pathname === '/api/auth/me/activity') return reply(Array.from({ length: 13 }, (_, i) => ({ activity_id: i, action: 'report.read', module: 'report', detail: `查看报告 ${i + 1}`, outcome: i % 3 ? 'ok' : 'denied', ip_address: null, created_at: '2026-10-22T07:47:39Z' })));
    if (url.pathname === '/api/report-notifications') return reply({ items: [], unread_count: 0 });
    return reply({ detail: 'Isolated profile review: endpoint not mocked' }, 503);
  });
  mkdirSync(output, { recursive: true });
  await page.goto(origin + '/admin/profile');
  const profile = page.locator('.profile-page');
  const tab = name => profile.getByRole('tab', { name, exact: true });
  await expect(profile.locator('.capability-link')).toHaveCount(12);
  await expect(profile.locator('.capability-group')).toHaveCount(4);
  await expect(profile.locator('.capability-link').filter({ hasText: '定时报告' })).toHaveAttribute('href', '/admin/report-schedules');
  await expect(profile.getByRole('heading', { name: '陈晓', exact: true })).toBeVisible();
  assert.equal(writes.length, 0);
  await page.screenshot({ path: path.join(output, 'capabilities-desktop.png'), fullPage: true });
  checks.push('admin entries use existing routes; opening the page makes no writes');

  await tab('我的能力').focus(); await page.keyboard.press('ArrowRight');
  await expect(tab('资料与偏好')).toBeFocused();
  await expect(tab('资料与偏好')).toHaveAttribute('aria-selected', 'true');
  await expect(profile.getByRole('button', { name: '保存更改' })).toBeDisabled();
  await profile.getByLabel('姓名', { exact: true }).fill('陈晓（更新）');
  await tab('我的能力').click(); await tab('资料与偏好').click();
  await expect(profile.getByLabel('姓名', { exact: true })).toHaveValue('陈晓（更新）');
  await profile.getByRole('button', { name: '撤销', exact: true }).click();
  await expect(profile.getByLabel('姓名', { exact: true })).toHaveValue('陈晓');
  await profile.getByLabel('职位', { exact: true }).fill('知识运营');
  await profile.getByRole('button', { name: '保存更改' }).click();
  await expect(profile.getByText('资料已保存。', { exact: true })).toBeVisible();
  const profileWrite = writes.find(item => item.method === 'PATCH');
  assert.equal(profileWrite.body.position, '知识运营');
  assert.equal(Object.hasOwn(profileWrite.body, 'department'), false);
  assert.equal(Object.hasOwn(profileWrite.body, 'role'), false);
  await profile.getByRole('switch').click();
  await expect(profile.getByRole('switch')).toHaveAttribute('aria-checked', 'false');
  await page.screenshot({ path: path.join(output, 'profile-desktop.png'), fullPage: true });
  checks.push('keyboard tabs, preserved drafts, undo, profile save and preference save');

  await tab('账号安全').click();
  await profile.getByRole('button', { name: '修改密码', exact: true }).click();
  await profile.getByLabel('当前密码', { exact: true }).fill('wrong-current');
  await profile.getByLabel('新密码', { exact: true }).fill('short');
  await expect(profile.getByRole('button', { name: '确认修改', exact: true })).toBeDisabled();
  await profile.getByLabel('新密码', { exact: true }).fill('new-password-fixture');
  await profile.getByLabel('确认新密码', { exact: true }).fill('new-password-fixture');
  await profile.getByRole('button', { name: '确认修改', exact: true }).click();
  await expect(profile.getByText('当前密码不正确。', { exact: true })).toBeVisible();
  await profile.getByRole('button', { name: '取消', exact: true }).click();
  await profile.getByRole('button', { name: '注销其他 1 个', exact: true }).click();
  await expect(profile.getByRole('button', { name: '注销其他 0 个', exact: true })).toBeDisabled();
  await page.screenshot({ path: path.join(output, 'security-desktop.png'), fullPage: true });
  await tab('操作记录').click();
  await expect(profile.locator('tbody tr')).toHaveCount(10);
  await profile.getByRole('button', { name: '下一页' }).click();
  await expect(profile.locator('tbody tr')).toHaveCount(3);
  await profile.getByRole('button', { name: '刷新', exact: true }).click();
  await expect(profile.locator('tbody tr')).toHaveCount(10);
  checks.push('password validation and server errors, revoke-other sessions, activity paging and refresh');

  await tab('我的能力').click();
  await page.evaluate(() => { window.profileAuth.accessContext.capabilities = ['knowledge.kb.read', 'knowledge.query.execute']; window.profileAuth.accessContext.roles = [{ key: 'knowledge_reader', name: '知识查询人员', type: 'CUSTOM' }]; });
  await expect(profile.locator('.capability-link')).toHaveCount(2);
  await expect(profile.getByText('超级管理员', { exact: true })).toHaveCount(0);
  await expect(profile.locator('.capability-link').filter({ hasText: '销售数据库' })).toHaveCount(0);
  await page.screenshot({ path: path.join(output, 'capabilities-reader.png'), fullPage: true });
  await page.evaluate(() => { window.profileAuth.accessContext.capabilities = ['report.read']; });
  await expect(profile.locator('.capability-link')).toHaveCount(2);
  await expect(profile.getByText('预览已生成的报告，回看历史版本。', { exact: true })).toBeVisible();
  await expect(profile.locator('.capability-link').filter({ hasText: '定时报告' })).toHaveCount(0);
  await page.evaluate(() => { window.profileAuth.accessContext.capabilities = []; });
  await expect(profile.getByText('暂未开通工作能力')).toBeVisible();
  await page.evaluate(() => { window.profileAuth.accessContext.user_id = 'different-user'; });
  await expect(profile.getByText('暂时无法确认可用能力')).toBeVisible();
  await expect(profile.locator('.capability-link')).toHaveCount(0);
  await profile.getByRole('button', { name: '重新加载权限' }).click();
  await expect(profile.locator('.capability-link')).toHaveCount(12);
  checks.push('capability removal, custom roles, read-only reports, empty and mismatched access contexts, retry');

  for (const width of [1280, 768, 390]) {
    await page.setViewportSize({ width, height: 1000 });
    for (const name of ['我的能力', '资料与偏好', '账号安全', '操作记录']) {
      await tab(name).click();
      assert.equal(await profile.evaluate(el => el.scrollWidth <= el.clientWidth + 1), true, `profile overflow: ${width}/${name}`);
    }
    await tab('我的能力').click();
    await page.screenshot({ path: path.join(output, `capabilities-${width}.png`), fullPage: true });
  }
  await page.setViewportSize({ width: 1600, height: 1200 });
  await page.evaluate(() => window.profileTheme.setColorTheme('butter'));
  await page.screenshot({ path: path.join(output, 'capabilities-butter.png'), fullPage: true });
  checks.push('all four panels fit 1280/768/390 px; alternate theme renders');

  preferenceFailure = true;
  await page.reload(); await tab('资料与偏好').click();
  await expect(profile.getByText('偏好服务暂时不可用', { exact: true })).toBeVisible();
  preferenceFailure = false;
  await profile.getByRole('button', { name: '重试', exact: true }).click();
  await expect(profile.getByRole('switch')).toBeVisible();
  checks.push('preference load failure remains visible and can be retried');
  assert.deepEqual(errors, []);
  writeFileSync(path.join(output, 'checks.json'), JSON.stringify({ checks, browserErrors: errors, liveApiCalls: 0 }, null, 2));
  console.log(JSON.stringify({ checks, output }, null, 2));
} finally {
  await browser?.close();
  await server.close();
}
