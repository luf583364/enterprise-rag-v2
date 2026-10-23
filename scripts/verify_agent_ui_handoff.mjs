// Real AppShell/DialogueView components; explicitly synthetic, isolated visual acceptance.
// Reuses the existing theme-suite harness. Never contacts a business/model service.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync, unlinkSync } from 'node:fs';

const harness = readFileSync(new URL('./verify_theme_suite.mjs', import.meta.url), 'utf8');
const boundary = harness.indexOf('const checks = [];');
assert(boundary > 0);
const temporary = new URL(`./.agent-ui-handoff-${process.pid}.mjs`, import.meta.url);
const runOutput = `logs/agent-ui-handoff-20261020/browser-${Date.now()}`;
writeFileSync(temporary, harness.slice(0, boundary)
  .replace('logs/theme-suite-ui-20260911', runOutput) + String.raw`
const errors = [], writes = [], checks = [];
const binding = { claim_ids: [], data_view_ids: [], comparison_matrix_ids: [], calculation_ids: [], limitation_ids: [], evidence_ids: ['example-evidence'] };
const block = (id, kind, label, order) => ({ block_id: id, kind, label, order, binding, citation_ids: ['example-citation'], visibility: 'primary' });
const labels = ['净出库销量', '平均售价', '销售收入', '订单数'];
const before = ['1,170 吨', '7,538 元/吨', '881.95 万元', '78 笔'];
const after = ['1,280 吨', '7,380 元/吨', '944.64 万元', '86 笔'];
const changes = ['+110 吨', '−158 元/吨', '+62.69 万元', '+8 笔'];
const fixture = {
  schema_version: 'answer-view-model.v1', view_model_id: 'example-report',
  delivery_plan_ref: { artifact_id: 'example-plan', revision: 1, artifact_hash: 'a'.repeat(64) },
  request_id: 'example-request', trace_id: 'example-trace', status: 'ready',
  locale: 'zh-CN', timezone: 'Asia/Shanghai', data_as_of: null,
  blocks: [
    { ...block('heading', 'summary', '销售分析', 0), headline: 'PP T30S 九月销售分析 · 示例',
      body: '2026 年 9 月 · 对比 8 月全月 · 以下仅为界面示例，不代表正式业务结果。' },
    { ...block('metrics', 'metric_grid', '核心销售指标', 1), items: labels.map((label, i) => ({
      metric_id: 'example-metric-' + i, label, value: [1280, 7380, 944.64, 86][i],
      formatted_value: after[i], unit: null, trend: ['up', 'down', 'up', 'up'][i],
      comparison_text: changes[i], evidence_ids: ['example-evidence'],
    })) },
    { ...block('metric-reading', 'summary', '指标解读', 2), headline: '量、价与收入的关系',
      body: '销量从 1,170 吨增加到 1,280 吨，但每吨平均售价减少 158 元。示例收入增加约 62.69 万元（7.1%），低于销量 9.4% 的增幅；这些数据不能证明利润改善。' },
    { ...block('comparison', 'data_table', '上月对比与统计口径', 3), visibility: 'details',
      data_view_id: 'example-data', columns: ['指标', '8 月', '9 月', '变化'].map((label, i) => ({ column_id: 'col-' + i, label, value_type: 'string', width_hint: 'normal' })),
      rows: labels.map((label, i) => ({ row_id: 'example-row-' + i, cells: [label, before[i], after[i], changes[i]].map((value, c) => ({ column_id: 'col-' + c, value, formatted_value: value, status: 'supported', citation_ids: ['example-citation'] })) })),
      row_count: 4, preview_row_count: 4, overflow: 'horizontal_scroll', wrap_cells: true, sticky_header: false },
    { ...block('chart', 'chart', '销量变化', 4), chart_type: 'bar', title: '月内分段净出库量', unit: '吨',
      categories: ['1–7 日', '8–14 日', '15–21 日', '22 日–月底'],
      series: [{ series_id: 'aug', label: '8 月', values: [270, 260, 310, 330], data_view_id: 'example-data', evidence_ids: ['example-evidence'] },
        { series_id: 'sep', label: '9 月', values: [220, 285, 300, 475], data_view_id: 'example-data', evidence_ids: ['example-evidence'] }],
      accessible_summary: '示例：九月前三段合计 805 吨，低于八月同期 840 吨；最后一段为 475 吨，占全月约 37.1%。最后一段包含各月余下日期，不能直接比较日均值。', accessible_table_block_id: 'comparison' },
    { ...block('reading', 'summary', '图表解读', 5), headline: '增长集中在月底',
      body: '最后一段比上月多 145 吨，前三段少 35 吨，合计形成月增量 110 吨。这只是示例分布，不能据此确认市场需求在整个月持续走强。' },
    { ...block('limitations', 'limitations', '限制说明', 6), items: [{ limitation_id: 'example-limit', code: 'EXAMPLE_ONLY', severity: 'info', message: '示例数据未连接正式业务源；不用于业务判断。' }] },
    { ...block('sources', 'citations', '引用来源', 7), display: 'capsules' },
  ],
  citations: [{ schema_version: 'citation-item.v2', citation_id: 'example-citation', evidence_id: 'example-evidence', source_type: 'analytics_snapshot', file_name: '示例销售汇总（非正式业务数据）', preview_text: '示例来源：八月 1,170 吨，九月 1,280 吨。仅用于界面验证。' }],
  artifacts: [], capabilities: [], reason_codes: [], created_at: '2026-10-20T12:00:00Z', content_hash: 'b'.repeat(64),
};
try {
  await server.listen();
  const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
  browser = await chromium.launch({ headless: true, ...(existsSync('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe') ? { executablePath: 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' } : {}) });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1080 }, reducedMotion: 'reduce' });
  page.setDefaultTimeout(15000);
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', async route => {
    const url = new URL(route.request().url()), method = route.request().method();
    if (url.origin !== origin) return route.abort();
    if (!url.pathname.startsWith('/api/')) return route.continue();
    if (!['GET', 'HEAD'].includes(method)) { writes.push(method + ' ' + url.pathname); return route.abort(); }
    if (url.pathname === '/api/model-access/v1/availability') return route.fulfill({ status: 503, json: { detail: 'feature disabled: FF_V2_NETWORK_MODES_V1' } });
    if (url.pathname.endsWith('/pending-task')) return route.fulfill({ json: { enabled: true, status: 'none', task: null } });
    const data = fixtureFor(url.pathname + url.search, method);
    return route.fulfill({ status: data === undefined ? 503 : 200, json: data ?? { detail: 'Synthetic visual fixture unavailable' } });
  });
  mkdirSync(output, { recursive: true });
  await page.goto(origin + '/__theme-suite?route=/dialogue');
  await page.waitForFunction(() => window.themeTest?.dialogue.networkState === 'off');
  await page.evaluate(view => {
    const d = window.themeTest.dialogue;
    d.messagesBySession[d.sessionId] = [
      { id: 'example-question', role: 'user', content: '请分析九月 PP T30S 的销售情况，与八月对比。', citations: [], status: 'complete' },
      { id: 'example-answer', role: 'assistant', content: '以下是界面示例销售分析，不代表正式业务数据。', citations: [], answerView: view, status: 'complete', createdAt: '2026-10-20T12:00:00Z' },
    ];
  }, fixture);
  await page.getByRole('heading', { name: 'PP T30S 九月销售分析 · 示例' }).waitFor();
  const input = page.getByRole('combobox', { name: '输入对话问题' });
  const resize = page.getByRole('separator', { name: '调整一级侧边栏宽度' });
  const beforeResize = await page.locator('.sidebar').evaluate(el => el.getBoundingClientRect().width);
  assert.equal(Number(await resize.getAttribute('aria-valuenow')), beforeResize);
  await resize.press('ArrowRight');
  await page.waitForFunction(before => document.querySelector('.sidebar').getBoundingClientRect().width > before, beforeResize);
  await resize.press('ArrowLeft');
  await page.waitForFunction(before => document.querySelector('.sidebar').getBoundingClientRect().width === before, beforeResize);
  checks.push({ case: 'original sidebar preserves keyboard resizing and stored width', passed: true });
  for (const width of [1440, 1680, 1920]) {
    await page.setViewportSize({ width, height: 1080 });
    await page.waitForTimeout(180);
    await page.locator('.chat-scroll').evaluate(el => { el.scrollTop = 0; });
    const geometry = await page.evaluate(() => {
      const box = selector => document.querySelector(selector).getBoundingClientRect().toJSON();
      return { width: innerWidth, scrollWidth: document.documentElement.scrollWidth,
        main: box('.dialogue-main'), messages: box('.message-list'), composer: box('.composer-card'),
        sidebar: box('.sidebar'), answer: box('.answer-view'), historySeparate: Boolean(document.querySelector('.dialogue-page > .session-rail')) };
    });
    assert(geometry.scrollWidth <= width + 1, JSON.stringify(geometry));
    assert(geometry.historySeparate, 'The original separate history rail must be restored');
    assert(geometry.composer.right <= width && geometry.composer.bottom <= 1080, JSON.stringify(geometry));
    assert(geometry.answer.width <= 817 && geometry.messages.width > 250, JSON.stringify(geometry));
    assert(Math.abs(geometry.composer.x - geometry.messages.x) < 2, JSON.stringify(geometry));
    assert.equal(await input.isVisible(), true);
    await page.screenshot({ path: path.join(output, 'report-' + width + '.png') });
    checks.push({ layout: width, geometry });
  }
  await page.setViewportSize({ width: 1440, height: 1080 });
  const comparison = page.locator('details.delivery-section');
  assert.equal(await comparison.getAttribute('open'), null);
  await comparison.locator('summary').first().click();
  assert.equal(await comparison.locator('tbody tr').count(), 4);
  await page.locator('.chart-block').scrollIntoViewIfNeeded();
  await page.screenshot({ path: path.join(output, 'report-chart.png') });
  checks.push({ case: 'server-declared details open without a request; existing chart and equivalent table render', passed: true });
  await page.locator('.chat-scroll').evaluate(el => { el.scrollTop = 0; });
  const citation = page.locator('.inline-evidence').first();
  await citation.click();
  await page.locator('.evidence-column.drawer-open').waitFor();
  await page.waitForTimeout(220);
  assert.equal(await page.locator('.evidence-column').getAttribute('role'), 'dialog');
  const withEvidence = await page.evaluate(() => ({
    drawer: document.querySelector('.evidence-column').getBoundingClientRect().toJSON(),
    input: document.querySelector('.composer-card').getBoundingClientRect().toJSON(),
    page: { class: document.querySelector('.dialogue-page').className, padding: getComputedStyle(document.querySelector('.dialogue-page')).paddingRight, width: getComputedStyle(document.querySelector('.dialogue-page')).width },
  }));
  assert(withEvidence.drawer.right <= 1440 && withEvidence.drawer.left >= 0, JSON.stringify(withEvidence));
  await page.screenshot({ path: path.join(output, 'evidence-desktop.png') });
  await page.keyboard.press('Escape');
  assert.equal(await citation.evaluate(el => el === document.activeElement), true);
  await page.setViewportSize({ width: 1000, height: 900 });
  await citation.click();
  assert.equal(await page.locator('.evidence-column').getAttribute('aria-modal'), 'true');
  await page.screenshot({ path: path.join(output, 'evidence-medium.png') });
  await page.keyboard.press('Escape');
  for (const theme of ['original', 'slate', 'apricot', 'violet']) {
    await page.evaluate(async theme => {
      const { useColorTheme } = await import('/src/composables/useColorTheme.ts');
      useColorTheme().setColorTheme(theme);
    }, theme);
    const colors = await page.evaluate(() => ({
      root: getComputedStyle(document.documentElement).getPropertyValue('--c-brand').trim(),
      conversation: getComputedStyle(document.querySelector('.dialogue-page')).getPropertyValue('--c-brand').trim(),
    }));
    assert.equal(colors.conversation, colors.root, 'Agent must inherit the selected system palette');
    checks.push({ theme, colors });
  }
  assert.deepEqual(errors, []);
  assert.deepEqual(writes, []);
  writeFileSync(path.join(output, 'checks.json'), JSON.stringify({ scope: 'isolated real Vue components; synthetic complete AnswerView only; no incremental data acceptance', checks, errors, writes }, null, 2));
  console.log(JSON.stringify({ passed: true, output, checks: checks.length }));
} finally {
  if (browser) await browser.close();
  await server.close();
}
`);
try { await import(temporary.href); } finally { unlinkSync(temporary); }
