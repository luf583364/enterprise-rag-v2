// Render real diagnostics against isolated fixtures; no live permission changes.
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium, expect } from '@playwright/test';
import { createServer } from 'vite';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = process.argv[2] ?? path.join(root, '.audit/authorization-operations');
const findings = Array.from({ length: 23 }, (_, i) => ({
  code: i === 0 ? 'MEMBERSHIP_ACCESS_DISABLED' : i < 4 ? 'AUTHORIZED_RESOURCE_UNAVAILABLE' : 'ARCHIVED_USER_WITH_ACTIVE_RELATIONSHIPS',
  severity: i === 0 ? 'HIGH' : i < 4 ? 'WARNING' : 'INFO', category: 'DATA_GOVERNANCE',
  subject_id: `review-user-${String(i).padStart(2, '0')}-4481-9272-3f7ded165b50`, resource_id: i < 4 ? `review-resource-${i}` : null,
  summary: '服务端审查说明', evidence: [`fixture-evidence-${i}`], recommended_action: '服务端建议',
}));
const readiness = { status: 'READY', runtime_mode: 'shadow', blocker_codes: [], high_impact_count: 1, unexpected_count: 0, evaluated_revision: 48, evaluated_at: '2026-10-22T08:00:00Z' };
let reviewStatus = 200, explainStatus = 200, delayExplain = false, releaseExplain;
const requests = [], posts = [], errors = [], checks = [];
const entry = `
import { createApp } from 'vue'; import { createPinia } from 'pinia'; import { createRouter, createWebHistory } from 'vue-router';
import AppShell from '/src/components/AppShell.vue'; import ConsoleLayout from '/src/modules/console/layout/ConsoleLayout.vue';
import Page from '/src/modules/console/pages/AuthorizationOperationsPage.vue'; import { useAuthStore } from '/src/stores/auth.ts';
import { initializeColorTheme, useColorTheme } from '/src/composables/useColorTheme.ts';
import '/src/styles/tokens.css'; import '/src/styles/themes.css';
const pinia = createPinia(); const auth = useAuthStore(pinia);
auth.user = { user_id: 'diagnostics-review', username: 'admin', display_name: '权限评审', role: 'admin', status: 'ACTIVE', is_active: true };
auth.accessContext = { user_id: 'diagnostics-review', status: 'ACTIVE', roles: [{ key: 'super_admin', name: '超级管理员', type: 'BUILTIN' }], capabilities: ['authorization.grant.read', 'system.platform.manage', 'identity.user.read', 'report.read', 'report.schedule.manage'], authorization_revision: 48 }; auth.initialized = true;
const router = createRouter({ history: createWebHistory(), routes: [{ path: '/admin', component: ConsoleLayout, children: [{ path: 'authorization-operations', component: Page }] }] });
initializeColorTheme(); window.diagnosticsTheme = useColorTheme(); createApp(AppShell).use(pinia).use(router).mount('#app');`;
const server = await createServer({ root, mode: 'test', cacheDir: path.join(output, 'vite-cache'), server: { host: '127.0.0.1', port: 0, open: false },
  plugins: [{ name: 'diagnostics-review', resolveId(id) { if (id === 'virtual:diagnostics-review') return '\0diagnostics-review'; }, load(id) { if (id === '\0diagnostics-review') return entry; },
    configureServer(vite) { vite.middlewares.use(async (req, res, next) => {
      if (req.url?.split('?')[0] !== '/admin/authorization-operations') return next();
      res.setHeader('Content-Type', 'text/html');
      res.end(await vite.transformIndexHtml(req.url, '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>权限诊断 · 隔离验证</title></head><body><div id="app"></div><script type="module" src="/@id/virtual:diagnostics-review"></script></body></html>'));
    }); },
  }],
});
let browser;
try {
  await server.listen(); const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
  browser = await chromium.launch({ headless: true, ...(existsSync('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe') ? { executablePath: 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' } : {}) });
  const page = await browser.newPage({ viewport: { width: 1600, height: 1450 }, reducedMotion: 'reduce' });
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) return route.abort();
    if (!url.pathname.startsWith('/api/')) return route.continue();
    requests.push(url.pathname + url.search);
    const reply = (json, status = 200) => route.fulfill({ json, status });
    if (route.request().method() === 'POST') posts.push({ path: url.pathname, body: route.request().postDataJSON() });
    if (url.pathname.endsWith('/authorization/reviews')) {
      if (reviewStatus !== 200) return reply({ detail: 'Review unavailable' }, reviewStatus);
      const matches = findings.filter(item => [...url.searchParams].every(([key, value]) => item[key === 'user_id' ? 'subject_id' : key] === value));
      return reply({ findings: matches, summary: Object.fromEntries(['BLOCKER', 'HIGH', 'WARNING', 'INFO'].map(key => [key, matches.filter(item => item.severity === key).length])), evaluated_revision: 48, evaluated_at: readiness.evaluated_at });
    }
    if (url.pathname.endsWith('/authorization/cutover-readiness')) return reply(readiness);
    if (url.pathname.endsWith('/authorization/explain')) {
      const input = route.request().postDataJSON();
      if (delayExplain) await new Promise(resolve => { releaseExplain = resolve; });
      if (explainStatus !== 200) return reply({ detail: 'Explain unavailable' }, explainStatus);
      return reply({ actor_id: input.user_id, resource_type: input.resource_type, resource_id: input.resource_id, action: 'QUERY',
        decision: input.resource_type === 'KNOWLEDGE_BASE' ? 'ALLOW' : 'DENY', runtime_mode: 'shadow', authorization_revision: 48,
        effective_decision_source: 'V2', account_status: 'ACTIVE', functional_capability: 'knowledge.query.execute', functional_capability_allowed: true,
        roles: [], memberships: [], v1_allowed: true, v2_allowed: input.resource_type === 'KNOWLEDGE_BASE', resource_available: true,
        resource_sources: [], reason_codes: input.resource_type === 'KNOWLEDGE_BASE' ? [] : ['RULE_NOT_AUTHORIZED'], evaluated_at: readiness.evaluated_at,
        data_query_rule: input.resource_type === 'DATA_QUERY_RULE' ? { rule_id: input.resource_id, source_id: 'sales_db', source_authorized: true, rule_authorized: false, enabled: true, ready: true, source_ready: true, source_sources: [] } : null });
    }
    if (url.pathname === '/api/report-notifications') return reply({ items: [], unread_count: 0 });
    return reply({ detail: 'Isolated diagnostics: endpoint not mocked' }, 503);
  });
  mkdirSync(output, { recursive: true });
  await page.goto(origin + '/admin/authorization-operations');
  const surface = page.locator('.authorization-operations-page');
  const reviewView = surface.getByRole('button', { name: '风险审查', exact: true });
  const explainView = surface.getByRole('button', { name: '访问诊断', exact: true });
  const rows = surface.locator('.finding-row'); const detail = surface.getByRole('complementary', { name: '问题详情' });
  const checkAlignment = async () => {
    const listBox = await surface.locator('.review-list').boundingBox(); const detailBox = await detail.boundingBox();
    assert(Math.abs(listBox.y - detailBox.y) < 1 && Math.abs(listBox.height - detailBox.height) < 1, 'risk list and detail have aligned top and bottom edges');
  };
  await expect(rows).toHaveCount(10); await expect(reviewView).toHaveAttribute('aria-pressed', 'true');
  await expect(surface.locator('.workbench')).toBeHidden();
  await expect(surface.locator('.severity-stat strong')).toHaveText(['0', '1', '3', '19']);
  await expect(surface.locator('.readiness')).not.toHaveAttribute('open');
  await rows.nth(1).focus(); await page.keyboard.press('Enter');
  await expect(rows.nth(1)).toHaveAttribute('aria-pressed', 'true');
  await expect(detail).toContainText(findings[1].subject_id);
  await detail.locator('summary').click(); await expect(detail.locator('pre')).toContainText('fixture-evidence-1');
  await detail.locator('summary').click(); await rows.first().click();
  await expect(rows.first()).toHaveAttribute('aria-pressed', 'true');
  await expect(rows.nth(1)).toHaveAttribute('aria-pressed', 'false');
  await checkAlignment();
  await page.mouse.move(0, 0);
  await page.screenshot({ path: path.join(output, 'risk-review-desktop.png'), fullPage: true });
  await surface.getByRole('button', { name: '下一页' }).click();
  await expect(rows).toHaveCount(10); await expect(detail).toContainText(findings[10].subject_id);
  await surface.getByRole('button', { name: '下一页' }).click(); await expect(rows).toHaveCount(3);
  await checkAlignment();
  await detail.locator('summary').click(); await checkAlignment(); await detail.locator('summary').click();
  await surface.getByRole('combobox', { name: '严重级别', exact: true }).click();
  await page.getByRole('option', { name: '高风险', exact: true }).click();
  await surface.getByRole('button', { name: '应用筛选' }).click(); await expect(rows).toHaveCount(1);
  await checkAlignment();
  assert(requests.some(url => url.endsWith('reviews?severity=HIGH')));
  await expect(surface.locator('.severity-stat strong')).toHaveText(['0', '1', '0', '0']);
  await surface.locator('.filters').getByLabel('问题编码', { exact: true }).fill('NO_MATCH');
  await surface.getByRole('button', { name: '应用筛选' }).click();
  await expect(surface.getByText('当前筛选条件下没有审查发现。', { exact: true })).toBeVisible();
  await expect(detail).toHaveCount(0);
  checks.push('default risk view; keyboard selection and full evidence; 10-item pagination; backend filters and empty state');
  checks.push('list and detail align on full/last pages, with expanded evidence and a single filtered finding');

  await explainView.click(); const form = surface.locator('.explain-form'); const result = surface.locator('.explain-result');
  await expect(result.getByText('等待一次访问诊断', { exact: true })).toBeVisible();
  await form.getByRole('button', { name: '开始诊断' }).click(); await expect(form.getByRole('alert')).toContainText('请输入用户标识');
  assert.equal(posts.length, 0);
  await form.getByLabel('用户标识', { exact: true }).fill(' review-user ');
  await form.getByLabel('知识库标识', { exact: true }).fill(' kb-review ');
  await form.getByRole('button', { name: '开始诊断' }).click();
  await expect(result.locator('.decision-hero')).toContainText('允许');
  assert.deepEqual(posts.at(-1).body, { user_id: 'review-user', resource_type: 'KNOWLEDGE_BASE', resource_id: 'kb-review', action: 'QUERY' });
  await page.screenshot({ path: path.join(output, 'access-explain-desktop.png'), fullPage: true });
  await form.getByRole('combobox', { name: '诊断资源类型' }).click(); await page.getByRole('option', { name: '数据库来源', exact: true }).click();
  await expect(result.locator('.decision-hero')).toHaveCount(0);
  await form.getByLabel('数据库来源标识', { exact: true }).fill('sales_db');
  await form.getByRole('button', { name: '开始诊断' }).click(); await expect(result.locator('.decision-hero')).toContainText('拒绝');
  assert.equal(posts.at(-1).body.resource_type, 'DATABASE_SOURCE');
  await form.getByRole('combobox', { name: '诊断资源类型' }).click(); await page.getByRole('option', { name: '数据查询规则', exact: true }).click();
  await form.getByLabel('查询规则标识', { exact: true }).fill('sales_amount_total');
  await form.getByRole('button', { name: '开始诊断' }).click(); await expect(result.getByText('规则授权', { exact: true })).toBeVisible();
  assert.equal(posts.at(-1).body.resource_type, 'DATA_QUERY_RULE');
  explainStatus = 403; await form.getByRole('button', { name: '开始诊断' }).click();
  await expect(form.getByRole('alert')).toContainText('没有查询该访问决策的权限'); await expect(result.locator('.decision-hero')).toHaveCount(0);
  explainStatus = 200; delayExplain = true; await form.getByRole('button', { name: '开始诊断' }).click();
  await expect.poll(() => Boolean(releaseExplain)).toBe(true);
  await form.getByLabel('查询规则标识', { exact: true }).fill('different-rule');
  releaseExplain(); delayExplain = false;
  await expect(result.getByText('等待一次访问诊断', { exact: true })).toBeVisible();
  await expect(result.locator('.decision-hero')).toHaveCount(0);
  checks.push('three resource types, unchanged QUERY payload, allow/deny, permission error and stale-target invalidation');

  await page.reload(); await expect(rows).toHaveCount(10);
  readiness.status = 'NOT_READY'; readiness.blocker_codes = ['ORGANIZATION_POLICY_UNRESOLVED'];
  await surface.getByRole('button', { name: '刷新', exact: true }).click();
  await expect(surface.locator('.readiness')).toHaveAttribute('open', '');
  await expect(surface.locator('.blockers')).toContainText('组织授权策略未明确');
  await surface.locator('.filters').getByLabel('问题编码', { exact: true }).fill('NO_MATCH');
  await surface.getByRole('button', { name: '应用筛选' }).click();
  await expect(surface.locator('.readiness')).toContainText('尚不可切换强制模式');
  await expect(surface.locator('.severity-stat strong')).toHaveText(['0', '0', '0', '0']);
  readiness.status = 'READY'; readiness.blocker_codes = []; await page.reload(); await expect(rows).toHaveCount(10);
  for (const width of [1280, 768, 390]) {
    await page.setViewportSize({ width, height: 1100 });
    for (const view of [reviewView, explainView]) { await view.click(); assert.equal(await surface.evaluate(el => el.scrollWidth <= el.clientWidth + 1), true, `overflow at ${width}`); }
    await reviewView.click(); await expect(reviewView).toHaveAttribute('aria-pressed', 'true');
    if (width <= 1100) {
      const paginationBox = await surface.locator('.review-pagination').boundingBox(); const detailBox = await detail.boundingBox();
      assert(detailBox.y >= paginationBox.y + paginationBox.height, 'narrow layout keeps pagination before detail');
    } else await checkAlignment();
    await page.screenshot({ path: path.join(output, `risk-review-${width}.png`), fullPage: true });
  }
  await page.setViewportSize({ width: 1600, height: 1800 });
  await page.evaluate(() => window.diagnosticsTheme.setColorTheme('butter'));
  await page.screenshot({ path: path.join(output, 'risk-review-butter.png'), fullPage: true });
  checks.push('readiness independent of review filters; blocker details expand; desktop/tablet/mobile and theme');

  reviewStatus = 503; await surface.getByRole('button', { name: '刷新', exact: true }).click();
  await expect(surface.getByText('授权运营接口不可用', { exact: true })).toBeVisible(); await expect(rows).toHaveCount(0);
  reviewStatus = 403; await surface.getByRole('button', { name: '重试', exact: true }).click();
  await expect(surface.getByText('当前账号没有读取授权诊断的权限。', { exact: true })).toBeVisible();
  await expect(surface.locator('.readiness')).toHaveCount(0);
  reviewStatus = 200; await surface.getByRole('button', { name: '刷新', exact: true }).click(); await expect(rows).toHaveCount(10);
  assert(posts.every(item => item.path === '/api/admin/authorization/explain'));
  assert.deepEqual(errors, []);
  checks.push('page errors and access denial hide prior data; recovery works; only read-only diagnostic POSTs');
  writeFileSync(path.join(output, 'checks.json'), JSON.stringify({ checks, browserErrors: errors, liveApiCalls: 0 }, null, 2));
  console.log(JSON.stringify({ checks, output }, null, 2));
} finally { await browser?.close(); await server.close(); }
