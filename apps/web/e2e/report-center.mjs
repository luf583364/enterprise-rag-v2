// Exercise the real report page with isolated fixtures and intercepted downloads.
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium, expect } from '@playwright/test';
import { createServer } from 'vite';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = process.argv[2] ?? path.join(root, '.audit/report-center');
const user = { user_id: 'report-review', username: 'review', display_name: '报告评审', role: 'admin', status: 'ACTIVE', is_active: true, must_change_password: false };
const access = { user_id: user.user_id, status: 'ACTIVE', roles: [{ key: 'analyst', name: '分析人员', type: 'BUILTIN' }], capabilities: ['report.read', 'report.export', 'report.generate'], authorization_revision: 1 };
const groups = [
  ['销售经营月报', 'sales_standard_v1', '2026 年 9 月', 'complete', false, []],
  ['物流经营周报', 'logistics_standard_v1', '2026-10-12 — 2026-10-18', 'limited', false, ['部分运输记录缺少签收时间，相关时效指标不完整。']],
  ['历史销售月报', 'fixed_sales_monthly', '2025-06-01 — 2025-06-30', 'unknown', true, []],
  ['analysis_result报告', 'analysis_result', '2020-01-01 — 2020-12-31', 'unknown', true, []],
  ['客户结构专题分析', 'ad_hoc', '2026 年第三季度', 'complete', false, []],
].map(([title, family, period, quality, legacy, limitations], index) => {
  const latest = { report_id: `report-${index}`, revision: 2, schema_version: 'report-snapshot.v4', definition_id: `definition-${index}`,
    report_family: family, report_profile_id: `profile-${index}`, report_profile_revision: 1, title, granularity: index === 1 ? 'week' : 'month',
    period_mode: 'completed', period_label: period, period_start: '2026-09-01', period_end_exclusive: '2026-10-01', quality,
    limitation_codes: [], material_limitations: limitations, data_as_of: '2026-10-20T08:42:00Z', created_at: '2026-10-20T08:45:00Z',
    created_by: user.user_id, status: 'generated', is_latest: true, is_archived: false, legacy_read_only: legacy,
    available_formats: ['html', 'pdf', 'xlsx', 'csv'] };
  return { group_key: `group-${index}`, ...latest, latest, versions: [latest, { ...latest, revision: 1, is_latest: false, created_at: '2026-10-19T08:45:00Z' }] };
});
const jobs = Array.from({ length: 11 }, (_, i) => ({ artifact_id: `export-${i}`, report_id: `report-${i % 5}`, report_revision: 2,
  format: ['pdf', 'xlsx', 'html', 'csv'][i % 4], status: ['ready', 'running', 'queued', 'failed', 'denied'][i % 5],
  created_at: '2026-10-22T04:36:00Z', created_by: user.user_id, file_size_bytes: 1024,
  error_message: i % 5 === 3 ? '文件生成失败，请重新导出。' : i % 5 === 4 ? '当前资源授权已失效。' : null }));
const analyses = [{ analysis_output_ref: { artifact_id: 'analysis-review', artifact_schema_version: 'analysis-output-envelope.v2', revision: 1, artifact_hash: 'a'.repeat(64) }, metric_ids: ['销售收入'], dimension_ids: [], outcome: 'deliverable', limitation_codes: [], data_as_of: '2026-10-20T00:00:00Z', produced_at: '2026-10-21T00:00:00Z' }];
let failJobs = false, failDownload = false, failPreview = false, failReports = false, failAnalyses = false;
const requests = [], writes = [], checks = [], errors = [];
const entry = `
import { createApp } from 'vue'; import { createPinia } from 'pinia'; import { createRouter, createWebHistory } from 'vue-router';
import AppShell from '/src/components/AppShell.vue'; import ConsoleLayout from '/src/modules/console/layout/ConsoleLayout.vue';
import ExportsPage from '/src/modules/console/pages/ExportsPage.vue';
import { useAuthStore } from '/src/stores/auth.ts'; import { initializeColorTheme, useColorTheme } from '/src/composables/useColorTheme.ts';
import '/src/styles/tokens.css'; import '/src/styles/themes.css';
const pinia = createPinia(); const auth = useAuthStore(pinia);
auth.user = ${JSON.stringify(user)}; auth.accessContext = ${JSON.stringify(access)}; auth.initialized = true;
const router = createRouter({ history: createWebHistory(), routes: [{ path: '/admin', component: ConsoleLayout, children: [{ path: 'exports', component: ExportsPage }] }, { path: '/:pathMatch(.*)*', component: { template: '<p>隔离验证目标页面</p>' } }] });
window.reportAuth = auth; window.reportRouter = router; window.reportTheme = useColorTheme();
initializeColorTheme(); createApp(AppShell).use(pinia).use(router).mount('#app');`;
const server = await createServer({ root, mode: 'test', cacheDir: path.join(output, 'vite-cache'), server: { host: '127.0.0.1', port: 0, open: false },
  plugins: [{ name: 'report-review', resolveId(id) { if (id === 'virtual:report-review') return '\0report-review'; }, load(id) { if (id === '\0report-review') return entry; },
    configureServer(vite) { vite.middlewares.use(async (req, res, next) => {
      if (req.url?.split('?')[0] !== '/admin/exports') return next();
      res.setHeader('Content-Type', 'text/html');
      res.end(await vite.transformIndexHtml(req.url, '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>报告中心 · 隔离验证</title></head><body><div id="app"></div><script type="module" src="/@id/virtual:report-review"></script></body></html>'));
    }); },
  }],
});
let browser;
try {
  await server.listen(); const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
  browser = await chromium.launch({ headless: true, ...(existsSync('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe') ? { executablePath: 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' } : {}) });
  const page = await browser.newPage({ viewport: { width: 1600, height: 1400 }, reducedMotion: 'reduce' });
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) return route.abort();
    if (!url.pathname.startsWith('/api/')) return route.continue();
    requests.push(url.pathname + url.search);
    const method = route.request().method(); const body = route.request().postDataJSON();
    if (method !== 'GET') writes.push({ path: url.pathname, query: url.search, body });
    const reply = (json, status = 200) => route.fulfill({ json, status });
    if (url.pathname === '/api/reports/center') {
      if (failReports) return reply({ detail: '报告暂时无法加载' }, 503);
      const items = groups.filter(group => (!url.searchParams.get('q') || group.title.includes(url.searchParams.get('q'))) && (!url.searchParams.get('family') || group.report_family === url.searchParams.get('family')));
      return reply({ items, total_groups: items.length, total_versions: items.length * 2, page: 1, page_size: 12, integrity_failure_count: null });
    }
    if (url.pathname === '/api/reports/export-jobs') return failJobs ? reply({ detail: '导出任务暂时无法加载' }, 503) : reply({ items: jobs });
    if (url.pathname === '/api/reports/analysis-outputs') return failAnalyses ? reply({ detail: '历史分析暂时无法加载' }, 503) : reply({ items: analyses });
    if (url.pathname.endsWith('/preview.html')) return failPreview ? reply({ detail: '预览暂时无法加载' }, 503) : route.fulfill({ contentType: 'text/html', body: '<html lang="zh-CN"><body><h1>隔离测试报告</h1><p>版本预览验证</p></body></html>' });
    if (url.pathname.endsWith('/export') && method === 'POST') return reply({ artifact_id: 'created-export', report_id: url.pathname.split('/')[3], format: body.format, status: 'ready' });
    if (url.pathname.endsWith('/download')) return failDownload ? reply({ detail: '下载授权已失效' }, 403) : route.fulfill({ contentType: 'application/octet-stream', headers: { 'content-disposition': 'attachment; filename="review.txt"' }, body: 'Isolated export fixture' });
    if (url.pathname.endsWith('/archive')) { groups.find(group => url.pathname.includes(group.latest.report_id)).latest.is_archived = body.archived; return reply({ archived: body.archived }); }
    if (url.pathname === '/api/report-notifications') return reply({ items: [], unread_count: 0 });
    return reply({ detail: 'Isolated report review: endpoint not mocked' }, 503);
  });
  mkdirSync(output, { recursive: true });
  await page.goto(origin + '/admin/exports');
  const report = page.locator('.report-center'); const first = report.locator('.report-card').first();
  const reportsView = report.getByRole('button', { name: '报告列表', exact: true });
  const jobsView = report.getByRole('button', { name: /导出任务/ });
  await expect(report.locator('.report-card')).toHaveCount(5);
  await expect(report.getByRole('heading', { name: '分析结果报告', exact: true })).toBeVisible();
  await expect(report.locator('.limitations')).toBeVisible();
  await expect(report.locator('.report-card').nth(2).getByText('历史兼容', { exact: true })).toHaveClass(/tone-neutral/);
  assert.equal(writes.length, 0);
  await page.screenshot({ path: path.join(output, 'reports-desktop.png'), fullPage: true });

  await first.getByRole('button', { name: '预览', exact: true }).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await expect(page.locator('iframe')).toHaveAttribute('sandbox', '');
  await page.getByRole('button', { name: '关闭正式报告预览' }).click();
  await first.locator('summary').click();
  await first.getByRole('button', { name: /r1 ·/ }).click();
  assert(requests.some(url => url.endsWith('report-0/preview.html?revision=1')));
  await page.getByRole('button', { name: '关闭正式报告预览' }).click();
  await first.locator('summary').click();
  failPreview = true; await first.getByRole('button', { name: '预览', exact: true }).click();
  await expect(page.getByText('预览暂时无法加载', { exact: true })).toBeVisible();
  failPreview = false; await page.getByRole('button', { name: '重新加载', exact: true }).click();
  await expect(page.locator('iframe')).toBeVisible();
  await page.getByRole('button', { name: '关闭正式报告预览' }).click();
  for (const format of ['HTML', 'PDF', 'XLSX', 'CSV']) {
    await first.getByRole('combobox').click();
    const download = page.waitForEvent('download');
    await page.getByRole('option', { name: `导出 ${format}`, exact: true }).click();
    await download;
  }
  assert.deepEqual(writes.filter(item => item.path.endsWith('/export')).map(item => item.body.format), ['html', 'pdf', 'xlsx', 'csv']);
  assert(writes.filter(item => item.path.endsWith('/export')).every(item => item.query === '?revision=2'));
  await first.locator('summary').click(); await first.getByRole('button', { name: '归档', exact: true }).click();
  await expect(first.getByText('已归档', { exact: true })).toBeVisible();
  await first.locator('summary').click();
  await first.getByRole('button', { name: '恢复', exact: true }).click();
  await expect(first.getByText('已归档', { exact: true })).toHaveCount(0);
  const legacy = report.locator('.report-card').nth(2); await legacy.locator('summary').click();
  await expect(legacy.getByRole('button', { name: '归档', exact: true })).toBeDisabled(); await legacy.locator('summary').click();
  checks.push('preview, revision-specific history, preview retry, all four exports, archive/restore and historical read-only');

  await report.getByRole('searchbox').fill('客户'); await report.getByRole('button', { name: '搜索', exact: true }).click();
  await expect(report.locator('.report-card')).toHaveCount(1);
  await report.getByRole('searchbox').fill('不存在'); await report.getByRole('searchbox').press('Enter');
  await expect(report.getByText('暂无符合条件的报告', { exact: true })).toBeVisible();
  await report.getByRole('searchbox').fill(''); await report.getByRole('searchbox').press('Enter');
  await expect(report.locator('.report-card')).toHaveCount(5);
  await jobsView.click(); await expect(report.locator('.job-row')).toHaveCount(8);
  await expect(report.getByText('生成失败', { exact: true }).first()).toBeVisible();
  await page.screenshot({ path: path.join(output, 'jobs-desktop.png'), fullPage: true });
  await report.getByRole('navigation', { name: '导出任务分页' }).getByRole('button', { name: '下一页' }).click();
  await expect(report.locator('.job-row')).toHaveCount(3);
  failDownload = true; await report.getByRole('button', { name: '下载', exact: true }).click();
  await expect(report.getByText('下载授权已失效', { exact: true })).toBeVisible(); failDownload = false;
  failJobs = true; await report.getByRole('button', { name: '恢复状态', exact: true }).click();
  await expect(report.getByText('导出任务暂时无法加载', { exact: true })).toBeVisible(); failJobs = false;
  await report.getByRole('button', { name: '恢复状态', exact: true }).click(); await expect(report.locator('.job-row')).toHaveCount(3);
  checks.push('search, empty results, job status labels, job pagination, download denial and task retry');

  for (const width of [1280, 768, 390]) {
    await page.setViewportSize({ width, height: 1100 });
    for (const view of [reportsView, jobsView]) { await view.click(); assert.equal(await report.evaluate(el => el.scrollWidth <= el.clientWidth + 1), true, `report overflow at ${width}`); }
    await reportsView.click();
    await expect(reportsView).toHaveAttribute('aria-pressed', 'true');
    await expect(report.locator('.jobs')).toBeHidden();
    await page.screenshot({ path: path.join(output, `reports-${width}.png`), fullPage: true });
  }
  await page.setViewportSize({ width: 1600, height: 1200 });
  await page.evaluate(() => window.reportTheme.setColorTheme('butter'));
  await page.screenshot({ path: path.join(output, 'reports-butter.png'), fullPage: true });
  await report.locator('.analysis-conversion summary').click();
  await report.getByRole('button', { name: '在对话中生成报告', exact: true }).click();
  await expect(page).toHaveURL(/analysis=selected/);
  assert.equal(await page.evaluate(() => JSON.parse(sessionStorage.getItem('report-analysis-selection-v1')).artifact_id), 'analysis-review');
  await page.evaluate(() => window.reportRouter.push('/admin/exports'));
  await expect(report.locator('.report-card')).toHaveCount(5);
  await report.getByRole('button', { name: '在对话中创建', exact: true }).click(); await expect(page).toHaveURL(/dialogue\?q=/);
  checks.push('desktop/tablet/mobile layouts, theme, existing chat creation and selected-analysis handoff');

  await page.evaluate(() => { window.reportAuth.accessContext.capabilities = ['report.read']; });
  const beforeReadOnly = writes.length;
  const requestStart = requests.length;
  await page.evaluate(() => window.reportRouter.push('/admin/exports'));
  await expect(report.locator('.report-card')).toHaveCount(5);
  await expect(report.getByRole('button', { name: '在对话中创建', exact: true })).toHaveCount(0);
  await expect(report.locator('.actions [role="combobox"]')).toHaveCount(0);
  await expect(jobsView).toHaveCount(0);
  await first.locator('summary').click(); await expect(first.getByRole('button', { name: '归档', exact: true })).toHaveCount(0);
  assert.equal(writes.length, beforeReadOnly);
  assert(!requests.slice(requestStart).some(url => url.includes('analysis-outputs') || url.includes('export-jobs')));
  checks.push('read-only account retains preview without create/export/archive actions');

  await page.evaluate(() => { window.reportAuth.accessContext.capabilities = ['report.read', 'report.generate', 'report.export']; });
  failReports = true; await report.getByRole('button', { name: '刷新', exact: true }).click();
  await expect(report.getByText('报告暂时无法加载', { exact: true })).toBeVisible();
  failReports = false; await report.getByRole('button', { name: '刷新', exact: true }).click();
  failAnalyses = true; await page.evaluate(() => window.reportRouter.push('/dialogue'));
  await page.evaluate(() => window.reportRouter.push('/admin/exports')); await report.locator('.analysis-conversion summary').click();
  await expect(report.getByText('历史分析暂时无法加载', { exact: false })).toBeVisible();
  failAnalyses = false; await report.getByRole('button', { name: '重试', exact: true }).click();
  await expect(report.getByRole('button', { name: '在对话中生成报告', exact: true })).toBeEnabled();
  checks.push('report and historical-analysis failures remain explicit and recoverable');
  assert.deepEqual(errors, []);
  writeFileSync(path.join(output, 'checks.json'), JSON.stringify({ checks, browserErrors: errors, liveApiCalls: 0 }, null, 2));
  console.log(JSON.stringify({ checks, output }, null, 2));
} finally { await browser?.close(); await server.close(); }
