// Local design preview of the real component. No production source is written.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { createServer } from '../../../apps/web/node_modules/vite/dist/node/index.js';
import { fixtureFor } from '../../../scripts/fixtures/theme-suite-api.mjs';

const root = fileURLToPath(new URL('../../../', import.meta.url));
const sourcePath = path.join(root, 'apps/web/src/modules/console/pages/BadCasesPage.vue');
export const original = readFileSync(sourcePath, 'utf8').replaceAll('\r\n', '\n');
export const screenshotCase = {
  case_id: '776fd1f5-f4f5-4511-adeb-1d69b0a39110', status: 'pending',
  query: '请比较知识库中的《20251222宣传页.docx》和《事业合伙人协议谈判与修改建议汇总.docx》，分别归纳文档用途、核心内容和关注重点，并说明差异、引用原文。仅比较文档写了什么，不判断其当前有效性，不提供法律建议。',
  label: 'governed_route_terminal_failure', created_at: '2026-10-17T07:02:56Z', promoted_at: null, schema_version: 1,
  metadata: { source_request_id: '492f42f4-d5c5-4f71-9a26-0844783dc43d', candidate_reason: 'governed_route_terminal_failure',
    target_module: 'routing', terminal_stage: 'routing', disposition: 'reject', authorization_outcome: 'unavailable',
    retrieval_invoked: false, execution_invoked: false, route: 'route_guard', query_type: 'route_terminal', kb_id: null,
    latency_ms: 32812, reason_codes: ['ROUTE_PLAN_UNAVAILABLE', 'PER_GOAL_RESOURCE_BINDING_UNAVAILABLE'],
    trigger_code: 'ROUTE_PLAN_UNAVAILABLE', auto_detected: true, requires_human_review: true },
};
export const extendedCase = { case_id: 'synthetic-extended-metadata', status: 'pending',
  query: '【合成样本】扩展元数据字段保留检查', label: 'latency', created_at: '2026-10-17T06:00:00Z', promoted_at: null, schema_version: 1,
  metadata: { target_module: 'execution', source_request_id: 'synthetic-extended-request', db_query_id: 'synthetic-query',
    table_fact_hits: 0, vector_hits: 6, rerank_hits: 4, extra_field_from_backend: { purpose: '未知字段展示验证', nested: [0, false, null] } },
};

function once(source, from, to) {
  assert.equal(source.split(from).length, 2, 'Expected one presentation anchor: ' + from.slice(0, 70));
  return source.replace(from, to);
}

export function presentPage(source) {
  const before = source.replaceAll('\r\n', '\n');
  const script = before.match(/<script[\s\S]*?<\/script>/)[0];
  let result = once(before, '<template>\n  <div>', '<template>\n  <div class="bad-case-preview">');
  const aside = result.match(/        <aside class="panel diagnosis-panel">[\s\S]*?        <\/aside>/)?.[0];
  assert(aside, 'Original full metadata panel must exist');
  result = once(result, aside, '');
  const header = result.match(/            <div class="case-head">[\s\S]*?(?=            <div class="review-grid">)/)?.[0];
  assert(header, 'Original case header must exist');
  const summary = `
            <div class="review-head"><h2>样本复核</h2><StatusBadge :tone="statusTone(selectedCase.status)">{{ statusLabel(selectedCase.status) }}</StatusBadge></div>
            <p class="record-id">样本 ID · {{ selectedCase.case_id }}</p>
            <dl class="record-meta"><div><dt>创建时间</dt><dd>{{ formatTime(selectedCase.created_at) }}</dd></div><div><dt>数据结构版本</dt><dd>v{{ selectedCase.schema_version }}</dd></div><div><dt>提升时间</dt><dd>{{ formatTime(selectedCase.promoted_at) }}</dd></div></dl>
            <section class="request-block"><h3>原始问题</h3><p>{{ selectedCase.query }}</p></section>
            <section class="key-evidence" aria-label="关键证据">
              <div class="key-heading"><h3>关键证据</h3><span>当前人审判断：{{ rootCauseLabel(reviewForm.rootCause) }}</span></div>
              <dl class="key-facts"><div v-for="item in [{ key: 'terminal_stage', label: '终止阶段' }, { key: 'disposition', label: '处理结论' }, { key: 'authorization_outcome', label: '授权结果' }, { key: 'retrieval_invoked', label: '是否发生检索' }, { key: 'execution_invoked', label: '是否进入执行' }, { key: 'latency_ms', label: '耗时（毫秒）' }]" :key="item.key"><dt>{{ item.label }}</dt><dd :class="{ 'is-missing': !metadataRows.some(row => row.key === item.key) }">{{ metadataRows.find(row => row.key === item.key)?.value ?? '未记录' }}</dd></div></dl>
            </section>
            <details class="full-evidence"><summary><strong>完整字段</strong><span>{{ metadataRows.length }} 项元数据</span><span class="disclosure closed">展开完整字段</span><span class="disclosure opened">收起完整字段</span><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 5 7 7-7 7"/></svg></summary>
              ${aside.replace('class="panel diagnosis-panel"', 'class="diagnosis-inline"')}
            </details>
            <h3 class="review-form-title">人工复核</h3>

`;
  result = once(result, header, summary);
  result = once(result, '<section class="panel current-case">\n          <template v-if="selectedCase">', '<section class="panel current-case">\n          <template v-if="selectedCase">\n            <div class="case-scroll">');
  result = once(result, '            <div class="action-strip">', '            </div>\n            <div class="action-strip">');
  assert.equal(result.match(/<script[\s\S]*?<\/script>/)[0], script, 'Business script stays unchanged');
  assert(result.includes('v-for="row in metadataRows"'), 'Full dynamic metadata loop stays unchanged');
  for (const action of ['saveReview()', 'rejectSelected', 'promoteSelected', 'openCaptureCandidate(item)', 'submitCandidateCapture', 'setQueuePage(queuePage + 1)', 'setCandidatePage(candidatePage + 1)']) {
    assert(result.includes(action), 'Existing action retained: ' + action);
  }
  return result;
}

export async function createPreview() {
  // Reuse the existing local AppShell harness, including its synthetic identity.
  const harness = readFileSync(path.join(root, 'scripts/verify_theme_suite.mjs'), 'utf8').replaceAll('\r\n', '\n');
  const entryMatch = harness.match(/const entry = `([\s\S]*?)`;\nconst server/);
  assert(entryMatch, 'Existing theme-suite mount entry must exist');
  const capabilities = [...readFileSync(path.join(root, 'apps/web/src/types/identity.ts'), 'utf8').matchAll(/\| "([a-z_.]+)"/g)].map(match => match[1]);
  const entry = entryMatch[1].replace('${JSON.stringify(capabilities)}', JSON.stringify(capabilities))
    .replace('initializeColorTheme();', "localStorage.setItem('dhe.color-theme','violet'); initializeColorTheme();")
    .replace("get('route') || '/'", "get('route') || '/admin/bad-cases'") + "\nimport '/__design.css';\n";
  const server = await createServer({ root: path.join(root, 'apps/web'), mode: 'test',
    define: { 'import.meta.env.VITE_AI_CONSOLE_MOCK': '"true"' },
    server: { host: '127.0.0.1', port: 0, open: false, proxy: {} },
    plugins: [{ name: 'badcase-design-preview', enforce: 'pre',
      resolveId(id) {
        if (id === 'virtual:theme-suite') return '\0theme-suite';
        if (id === '/__design.css') return fileURLToPath(new URL('./preview.css', import.meta.url));
      },
      load(id) { if (id === '\0theme-suite') return entry; },
      transform(code, id) {
        const filename = id.replaceAll('\\', '/');
        if (filename.endsWith('/pages/BadCasesPage.vue')) return presentPage(code);
        if (filename.endsWith('/api/mock/observability.ts')) {
          return once(code, 'export const badCasesMock: BadCaseRecord[] = [',
            'export const badCasesMock: BadCaseRecord[] = [' + JSON.stringify(screenshotCase) + ',' + JSON.stringify(extendedCase) + ',');
        }
      },
      configureServer(vite) {
        vite.middlewares.use(async (req, res, next) => {
          const pathname = new URL(req.url, 'http://127.0.0.1').pathname;
          if (pathname === '/__design.css') {
            res.setHeader('Content-Type', 'text/css; charset=utf-8'); return res.end(readFileSync(new URL('./preview.css', import.meta.url), 'utf8'));
          }
          if (pathname === '/') {
            res.setHeader('Content-Type', 'text/html; charset=utf-8');
            return res.end(await vite.transformIndexHtml('/', '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>问题闭环 · 完整能力预览</title><div id="app"></div><script type="module" src="/@id/virtual:theme-suite"></script></html>'));
          }
          if (pathname.startsWith('/api/')) {
            // Never proxy preview traffic to any real service. Console actions use its existing in-memory mocks.
            const allowed = ['GET', 'HEAD'].includes(req.method);
            const body = allowed ? fixtureFor(req.url, req.method) : undefined;
            res.statusCode = body === undefined ? (allowed ? 503 : 405) : 200;
            res.setHeader('Content-Type', 'application/json; charset=utf-8');
            return res.end(JSON.stringify(body ?? { detail: 'Design preview: real APIs are blocked' }));
          }
          next();
        });
      },
    }],
  });
  await server.listen();
  return { server, origin: 'http://127.0.0.1:' + server.httpServer.address().port };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const { server, origin } = await createPreview();
  console.log('LOCAL_PREVIEW=' + origin);
  console.log('仅本机可访问；演示数据和操作仅在预览内存中，刷新不等于真实数据保存，真实 API 全部阻断。');
  process.on('SIGINT', async () => { await server.close(); process.exit(0); });
}
