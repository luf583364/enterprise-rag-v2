// Exercise the real pages and shell with isolated view-model fixtures; no live writes.
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { chromium, expect } from '@playwright/test';
import { createServer } from 'vite';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = process.argv[2] ?? path.join(root, '.audit/operations-workspaces');
mkdirSync(output, { recursive: true });
const ts = '2026-10-22T08:00:00Z';
const queries = Array.from({ length: 12 }, (_, i) => ({ request_id: `fixture-request-${i}-4481-9272-3f7ded165b50`, ts,
  route: i % 3 ? 'doc' : 'route_guard', query_type: 'multi_goal', latency_ms: 57562 - i * 2000,
  table_fact_hits: 0, vector_hits: i % 3 ? 4 : 0, rerank_hits: 0, refused: i % 3 === 0,
  reason_codes: ['GOAL_EVIDENCE_INSUFFICIENT', 'SOURCE_NOT_RECORDED'], schema_version: 6,
  standalone_query: ['公司的年休假制度是什么？', '生成2025年6月销售月报', '供应商对账需要哪些材料？'][i % 3],
  answer_preview: i === 0 ? '' : '已核实的内容与资料缺口分别列出，保留资料适用范围说明。',
  actor_id: 'fixture-user', actor_username: 'zhangsan', actor_display_name: '张三', actor_department: '人事部',
}));
const cases = Array.from({ length: 12 }, (_, i) => ({ case_id: `fixture-case-${i}-e6cd-4df9-b8cd-5cf10861ea2b`,
  query: i === 0 ? queries[0].request_id : queries[i].standalone_query, label: i === 0 ? 'evidence.document_content_policy' : 'query_routing',
  status: 'pending', created_at: ts, promoted_at: null, schema_version: 1,
  metadata: { source_request_id: queries[i].request_id, query_missing_from_log: i === 0, target_module: 'evidence_mapping',
    expected_answer: '解释已授权发布版本的制度内容，保留日期未审核限制。', review_note: '需人工确认根因与预期结果。',
    route: queries[i].route, candidate_reason: 'refused', reason_codes: ['GOAL_EVIDENCE_INSUFFICIENT'] },
}));
const knowledgeBases = ['企业制度', '数据相关', 'PP发货', '采购款', '市场资料', '采购款知识库 V2', '企业制度知识库 V2'].map((name, i) => ({
  kbId: `kb-${i}`, name, ownerActorId: null, ownerDisplayName: null, health: i < 5 ? 'ready' : 'empty',
  healthNote: i < 5 ? '10 个文件 · 活动 Chunk 2899' : '0 个文件 · 空知识库', fileCount: i < 5 ? 10 : 0,
  readyFileCount: i < 5 ? 9 : 0, processingFileCount: 0, attentionFileCount: i < 5 ? 1 : 0,
  activeChunkCount: 2899, storedChunkCount: 2900, uniqueChunkCount: 2899, createdAt: ts, updatedAt: ts,
  activeCollection: 'active-fixture', registryCollection: 'registry-fixture', stagingCollection: 'staging-fixture', indexes: [],
  documents: i < 5 ? Array.from({ length: 10 }, (_, j) => ({ fileId: `fixture-document-${j}-f1234567f1234567`, jobId: `job-${j}`,
    filename: ['2025年企业员工年休假管理制度及实施细则.docx', '全球碳纤维复合材料市场报告.xlsx', '采购业务往来函件与验收记录.pdf'][j % 3],
    contentType: '', status: j === 0 ? 'failed' : 'ready', progress: j === 0 ? 0 : 100,
    dataState: j === 0 ? 'failed' : 'active', retrievable: j !== 0, activeChunkCount: 115, storedChunkCount: 115,
    updatedAt: ts, error: j === 0 ? '文档解析失败，请检查文件内容。' : null })) : [],
}));
const fixtures = {
  overview: { metrics: ['今日请求', '成功率', 'P95 延迟', '待复核问题', '今日拒绝'].map((label, i) => ({ id: String(i), label,
    value: ['0', '—', '—', '70', '0'][i], delta: '—', deltaUp: false, tone: 'blue', icon: 'list' })),
    trend: [68, 0, 1, 47, 14, 14, 0].map((requests, i) => ({ date: `2026-10-${17 + i}`, requests, p95: requests ? 57000 - i * 4000 : 0, avg: requests ? 30000 : 0 })),
    routeShare: [{ route: 'doc', label: '文档检索', value: 38 }, { route: 'db', label: '数据库查询', value: 14 }, { route: 'clarify', label: '澄清追问', value: 6 }, { route: 'chat', label: '普通对话', value: 42 }],
    anomalies: queries.slice(0, 4), pendingBadCases: cases.slice(1, 5), kbHealth: knowledgeBases.map(k => ({ ...k, status: k.health, indexNote: k.healthNote })) },
  queries, cases,
  knowledge: { generatedAt: ts, source: 'runtime_state', persistenceBackend: 'fixture', embeddingModel: 'fixture-embedding',
    kpis: { totalKnowledgeBases: 7, healthyKnowledgeBases: 5, indexingKnowledgeBases: 0, attentionDocuments: 5 }, knowledgeBases },
  snapshot: { schemaVersion: 'operation-snapshot.v1', requestId: queries[0].request_id, traceId: 'fixture-trace', generatedAt: ts, overallStatus: 'partial',
    runtime: { releaseId: 'fixture-release', capabilityRegistryVersion: null, dataProfileVersion: null },
    stages: ['query_routing', 'execution', 'evidence', 'analysis', 'delivery'].map((layer, i) => ({ layer, status: i === 0 ? 'succeeded' : 'not_recorded',
      authority: i === 0 ? 'primary' : 'none', sourceKinds: [], durationMs: i === 0 ? 0 : null, artifactRefs: [], metrics: [], reasonCodes: [] })),
    availability: [{ sourceKind: 'query_log', status: 'available', reasonCodes: [] }, { sourceKind: 'audit', status: 'not_recorded', reasonCodes: ['AUDIT_NOT_RECORDED'] }],
    auditSummary: { recordCount: 0, allowedCount: 0, deniedCount: 0, failedCount: 0, reasonCodes: [] } },
};
const mockApi = `
const f = () => window.operationsFixtures;
async function read(key) { if (window.fixtureFailure) throw Object.assign(new Error('隔离验证：数据暂不可用'), { kind: window.fixtureFailure }); return f()[key]; }
export const isConsoleApiError = e => !!e.kind;
export const getOverview = () => read('overview');
export const getKnowledgeBaseRuntime = () => read('knowledge');
export const getBadCases = () => read('cases');
export const getBadCandidates = async () => [];
export const getTraceQueries = () => read('queries');
export const getQueryActors = async () => [];
export const getQueryDetail = async id => ({ query: f().queries.find(q => q.request_id === id), audit: [], conversation: { question: f().queries.find(q => q.request_id === id)?.standalone_query, answer: '经核实的回答内容。'.repeat(50) } });
export const getOperationSnapshot = async id => ({ ...await read('snapshot'), requestId: id });
export const getOperationReview = async () => { throw new Error('隔离验证：无复核投影'); };
export const downloadOperationDiagnostic = async () => {};
export const updateBadCaseReview = async (id, input) => { window.reviewWrites.push({ id, input }); const row = f().cases.find(c => c.case_id === id); return { ...row, metadata: { ...row.metadata, ...input } }; };
export const promoteBadCase = async () => { throw new Error('隔离门未通过'); };
export const rejectBadCase = async () => { throw new Error('未启用隔离写入'); };
export const captureBadCandidate = async () => { throw new Error('未启用隔离写入'); };
`;
const names = { overview: 'OverviewPage', traces: 'TracesPage', 'bad-cases': 'BadCasesPage', 'knowledge-bases': 'KnowledgeBasesPage' };
const entry = `
import { createApp } from 'vue'; import { createPinia } from 'pinia'; import { createRouter, createWebHistory } from 'vue-router';
import AppShell from '/src/components/AppShell.vue'; import ConsoleLayout from '/src/modules/console/layout/ConsoleLayout.vue';
import AppSelect from '/src/components/ui/AppSelect.vue';
import { useAuthStore } from '/src/stores/auth.ts'; import { initializeColorTheme } from '/src/composables/useColorTheme.ts';
import '/src/styles/tokens.css'; import '/src/styles/themes.css';
${Object.values(names).map(name => `import ${name} from '/src/modules/console/pages/${name}.vue';`).join('\n')}
window.operationsFixtures = ${JSON.stringify(fixtures)}; window.reviewWrites = [];
const pinia = createPinia(); const auth = useAuthStore(pinia);
auth.user = { user_id: 'fixture-user', username: 'admin', display_name: '管理账号', role: 'admin', status: 'ACTIVE', is_active: true };
auth.accessContext = { user_id: 'fixture-user', status: 'ACTIVE', roles: [{ key: 'super_admin', name: '超级管理员', type: 'BUILTIN' }], capabilities: ['system.platform.manage', 'knowledge.kb.manage', 'report.read', 'report.schedule.manage', 'system.runtime.read', 'system.audit.read', 'evaluation.bad_case.manage'], authorization_revision: 48 }; auth.initialized = true;
const router = createRouter({ history: createWebHistory(), routes: [{ path: '/admin', component: ConsoleLayout, children: [${Object.entries(names).map(([route, name]) => `{ path: '${route}', component: ${name} }`).join(',')}] }] });
initializeColorTheme(); createApp(AppShell).component('AppSelect', AppSelect).use(pinia).use(router).mount('#app');`;
const server = await createServer({ root, mode: 'test', cacheDir: path.join(output, 'vite-cache'), server: { host: '127.0.0.1', port: 0, open: false },
  plugins: [{ name: 'isolated-operations-review', enforce: 'pre',
    resolveId(id) { if (id === 'virtual:operations-review' || id === 'virtual:operations-api') return '\0' + id; },
    load(id) { if (id === '\0virtual:operations-review') return entry; if (id === '\0virtual:operations-api') return mockApi; },
    transform(code, id) { if (/\/pages\/(OverviewPage|TracesPage|BadCasesPage|KnowledgeBasesPage)\.vue$/.test(id.replaceAll('\\', '/'))) return code.replaceAll('"@/modules/console/api"', '"virtual:operations-api"'); },
    configureServer(vite) { vite.middlewares.use(async (req, res, next) => {
      if (!Object.keys(names).some(route => req.url?.split('?')[0] === '/admin/' + route)) return next();
      res.setHeader('Content-Type', 'text/html');
      res.end(await vite.transformIndexHtml(req.url, '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head><body><div id="app"></div><script type="module" src="/@id/virtual:operations-review"></script></body></html>'));
    }); },
  }],
});
let browser;
const errors = [], checks = [];
try {
  await server.listen(); const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
  browser = await chromium.launch({ headless: true, ...(existsSync('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe') ? { executablePath: 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' } : {}) });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1100 }, reducedMotion: 'reduce' });
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', message => { if (message.text().includes('Failed to resolve component')) errors.push(message.text()); });
  await page.addInitScript(() => { localStorage.setItem('app_primary_sidebar_collapsed', 'false'); localStorage.setItem('dhe.color-theme', 'rose'); });
  await page.route('**/*', route => { const url = new URL(route.request().url()); if (url.origin !== origin) return route.abort();
    if (!url.pathname.startsWith('/api/')) return route.continue();
    return route.fulfill({ json: url.pathname === '/api/report-notifications' ? { items: [], unread_count: 0 } : {} }); });
  const roots = { overview: '.overview-page', traces: '.traces-page', 'bad-cases': '.bad-cases-page', 'knowledge-bases': '.knowledge-health-page' };
  for (const route of Object.keys(names)) {
    await page.setViewportSize({ width: 1440, height: 1100 });
    await page.goto(origin + '/admin/' + route);
    const surface = page.locator(roots[route]);
    await expect(surface.locator('.kpis, .case-hero').first()).toBeVisible();
    for (const width of [1440, 1680, 1920, 390]) {
      await page.setViewportSize({ width, height: 1100 });
      await page.waitForTimeout(1200);
      const overflow = await page.evaluate(() => [...document.querySelectorAll('body, .app-content, .content, .main')].filter(e => e.scrollWidth > e.clientWidth + 2).map(e => ({ class: e.className, width: e.clientWidth, scroll: e.scrollWidth })));
      if (overflow.length) {
        await page.screenshot({ path: path.join(output, `${route}-${width}-overflow.png`), fullPage: true });
        console.log(await surface.locator('*').evaluateAll(nodes => nodes.filter(e => e.scrollWidth > e.clientWidth + 2 && getComputedStyle(e).overflowX === 'visible').map(e => ({ tag: e.tagName, class: e.className, width: e.clientWidth, scroll: e.scrollWidth }))));
      }
      if (overflow.length) errors.push(route + ' overflow at ' + width);
      if (width !== 390 && route !== 'overview') {
        const selectors = route === 'traces' ? ['.request-panel', '.request-detail'] : route === 'bad-cases' ? ['.queue-panel', '.case-detail'] : ['.list-panel', '.detail-panel'];
        const [left, right] = await Promise.all(selectors.map(s => surface.locator(s).boundingBox()));
        assert(Math.abs(left.y - right.y) < 1, route + ' top alignment');
        assert(Math.abs(left.y + left.height - right.y - right.height) < 2, route + ' bottom alignment');
        assert(right.width > left.width, route + ' main work area wider than queue');
        if (route === 'knowledge-bases') assert((await surface.getByLabel('搜索文档', { exact: true }).boundingBox()).width > 200, 'document search has usable width');
      }
      await page.screenshot({ path: path.join(output, `${route}-${width}.png`), fullPage: true });
      if (route === 'overview' && width >= 1440) {
        const panels = surface.locator('.row-3 > .panel:not(.anomalies-panel)');
        const [left, right] = await Promise.all([panels.nth(0).boundingBox(), panels.nth(1).boundingBox()]);
        assert(Math.abs(left.y - right.y) < 2 && Math.abs(left.height - right.height) < 2, 'overview paired panels align');
      }
    }
    checks.push(route + ': 1440 / 1680 / 1920 / 390 px, overflow and alignment');
    await page.setViewportSize({ width: 1440, height: 1100 });
    await page.getByRole('button', { name: '展开侧边栏', exact: true }).click();
    const fullHeight = Math.min(4500, Math.ceil(await surface.evaluate(e => e.scrollHeight)) + 120);
    await page.setViewportSize({ width: 1440, height: fullHeight });
    await page.waitForTimeout(500);
    await page.screenshot({ path: path.join(output, `${route}-full.png`), fullPage: true });
    await page.setViewportSize({ width: 1440, height: 1100 });
    if (route === 'overview') {
      await expect(surface.locator('.route-legend li')).toHaveCount(4);
      await expect(surface.locator('.anomaly-summary').first()).toHaveText('未记录回答摘要');
      await expect(surface.locator('.chart-state--error')).toHaveCount(0);
    } else if (route === 'traces') {
      const rows = surface.locator('.request-row'); await rows.nth(1).focus(); await page.keyboard.press('Enter');
      await expect(rows.nth(1)).toHaveAttribute('aria-pressed', 'true');
      await expect(surface.locator('.snapshot')).toContainText(queries[1].request_id);
      await expect(surface.locator('.evidence-panel')).not.toHaveAttribute('open');
      await surface.locator('.evidence-panel > summary').click(); await expect(surface.locator('.evidence-panel .summary')).toContainText('张三');
      await surface.getByRole('button', { name: '展开全部信息', exact: true }).click();
      await expect(surface.locator('.conversation-panel')).toHaveClass(/is-expanded/);
      const [queue, detail] = await Promise.all(['.request-panel', '.request-detail'].map(s => surface.locator(s).boundingBox()));
      assert(Math.abs(queue.y + queue.height - detail.y - detail.height) < 2, 'expanded trace bottom alignment');
    } else if (route === 'bad-cases') {
      await expect(surface.locator('.current-case h2')).toHaveText('原始问题未记录');
      await expect(surface.locator('.diagnosis-panel')).not.toHaveAttribute('open');
      await surface.locator('.diagnosis-panel > summary').click(); await expect(surface.locator('.metadata')).toContainText(queries[0].request_id);
      const [queue, detail] = await Promise.all(['.queue-panel', '.case-detail'].map(s => surface.locator(s).boundingBox()));
      assert(Math.abs(queue.y + queue.height - detail.y - detail.height) < 2, 'expanded case bottom alignment');
      await surface.getByRole('button', { name: '保存标注', exact: true }).click();
      await expect(surface.locator('.promote-message')).toContainText('人工标注已保存');
      assert.equal(await page.evaluate(() => window.reviewWrites[0].id), cases[0].case_id);
      await surface.getByRole('button', { name: '下一页', exact: true }).click();
      await expect(surface.locator('.current-case h2')).toHaveText(cases[5].query);
    } else {
      await expect(surface.locator('.error-text')).toContainText('文档解析失败');
      await surface.getByLabel('搜索文档', { exact: true }).fill('采购业务');
      await expect(surface.locator('tbody tr')).toHaveCount(3);
      await surface.getByLabel('搜索文档', { exact: true }).fill('无此文档');
      await expect(surface.getByText('当前筛选下没有真实文档记录。', { exact: true })).toBeVisible();
      await surface.locator('.kb-card').nth(5).click(); await expect(surface.locator('.detail-title')).toContainText('采购款知识库 V2');
    }
    await page.evaluate(() => { window.fixtureFailure = 'permission-denied'; });
    await surface.getByRole('button', { name: '刷新', exact: true }).click();
    await expect(surface.locator('.state-panel').first()).toBeVisible();
    await expect(surface.locator('.kpis, .case-hero')).toHaveCount(0);
    checks.push(route + ': interaction and permission state');
  }
  assert.deepEqual(errors, []);
  writeFileSync(path.join(output, 'result.json'), JSON.stringify({ checks, errors }, null, 2));
  console.log(JSON.stringify({ checks, errors, output }, null, 2));
} finally { await browser?.close(); await server.close(); }
