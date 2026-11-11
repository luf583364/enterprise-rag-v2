// Synthetic content only; mount the production components without calling model or business APIs.
import assert from 'node:assert/strict';
import { mkdirSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { chromium } from '../apps/web/node_modules/@playwright/test/index.mjs';
import { createServer } from '../apps/web/node_modules/vite/dist/node/index.js';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = path.join(root, 'artifacts/answer-typography-20261026/alignment');
const entry = `
import { createApp, h } from 'vue';
import Narrative from '/src/components/delivery/DeliveryNarrativeBlock.vue';
import Markdown from '/src/components/chat-home/SafeMarkdownContent.vue';
import '/src/styles/tokens.css';
import '/src/styles/agentConversation.css';
const base = { binding: { claim_ids: [], data_view_ids: [], comparison_matrix_ids: [], calculation_ids: [], limitation_ids: [], evidence_ids: [] }, citation_ids: [], visibility: 'primary' };
const blocks = [
  { ...base, block_id: 'summary', kind: 'summary', order: 0, label: '结论', headline: '工作内容概览', body: '以下为合成排版材料，用于检查正文、列表和长段落的阅读效果。' },
  { ...base, block_id: 'findings', kind: 'key_findings', order: 1, label: '核心发现', items: [
    { finding_id: 'one', claim_id: 'one', text: '日常检查与记录：\\n\\n每天检查设备运行状态，记录发现的问题、处理过程与后续安排。对于尚未确认的事项，保留待核对状态，并注明具体原因，避免将未完成的工作误写为已经完成。', statement_kind: 'fact', citation_ids: [] },
    { finding_id: 'two', claim_id: 'two', text: '月度复核与协调：\\n\\n核对记录是否完整，确认相关人员的处理进展。跨部门事项应保留原始记录和沟通依据，确保后续能够找到对应来源。', statement_kind: 'fact', citation_ids: [] },
    { finding_id: 'three', claim_id: 'three', text: '分项说明：\\n- 保留原始记录。\\n- 标注未解决事项。\\n- 核对完成情况。', statement_kind: 'fact', citation_ids: [] }
  ] }
];
createApp({ render: () => h('main', { class: 'dialogue-page agent-report' }, [
  h('div', { class: 'outside-answer' }, '辅助区域保持原有字号'),
  h('div', { class: 'answer-view block-stack', style: 'display:grid' }, blocks.map(block => h(Narrative, { block, documentMode: true }))),
  h('div', { class: 'message--assistant' }, [h(Markdown, { content: '普通回答同样使用清晰的正文大小，支持 **重点内容** 和自然换行。' })])
]) }).mount('#app');
`;
const server = await createServer({
  root: path.join(root, 'apps/web'), configFile: path.join(root, 'apps/web/vite.config.ts'), logLevel: 'error',
  server: { host: '127.0.0.1', port: 5276, strictPort: true, open: false },
  plugins: [{ name: 'typography-check', resolveId: id => id === '/__typography.js' ? '\0typography' : null,
    load: id => id === '\0typography' ? entry : null,
    configureServer(vite) { vite.middlewares.use((req, res, next) => {
      if (req.url !== '/__typography') return next();
      res.setHeader('Content-Type', 'text/html; charset=utf-8');
      res.end('<!doctype html><html lang="zh-CN"><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{margin:0}main{max-width:1128px;margin:32px auto;padding:0 24px}.outside-answer{margin-bottom:24px}.message--assistant{margin-top:32px}</style><div id="app"></div><script type="module" src="/__typography.js"></script></html>');
    }); },
  }],
});
let browser;
try {
  mkdirSync(output, { recursive: true });
  await server.listen();
  browser = await chromium.launch({ headless: true, executablePath: 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' });
  const page = await browser.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const checks = [];
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 1000 });
    await page.goto('http://127.0.0.1:5276/__typography');
    await page.locator('.finding-copy').first().waitFor();
    const check = await page.evaluate(() => {
      const styles = selector => [...document.querySelectorAll(selector)].map(el => ({ font: getComputedStyle(el).fontSize, line: getComputedStyle(el).lineHeight }));
      return { body: styles('.finding-copy, .summary-copy, .message--assistant > .safe-markdown'), headings: styles('.narrative-block:not(.is-conclusion) h2'), numbers: styles('.item-index'), outside: styles('.outside-answer'), overflow: document.documentElement.scrollWidth > innerWidth };
    });
    assert.equal(check.body.length, 5);
    assert.ok(check.body.every(style => style.font === '16px' && style.line === '27.2px'));
    assert.ok(check.headings.every(style => style.font === '18px'));
    assert.ok(check.numbers.every(style => style.font === '16px'));
    assert.equal(check.outside[0].font, '14px');
    assert.equal(check.overflow, false);
    const alignment = await page.evaluate(() => {
      const answer = document.querySelector('.answer-view').getBoundingClientRect();
      const reference = document.querySelector('.message--assistant').getBoundingClientRect();
      return { answerWidth: answer.width, referenceWidth: reference.width, leftDelta: answer.left - reference.left, rightDelta: answer.right - reference.right };
    });
    assert.equal(alignment.leftDelta, 0);
    assert.equal(alignment.rightDelta, 0);
    assert.equal(await page.locator('.finding-prose').first().evaluate(el => getComputedStyle(el).marginTop), '8px');
    assert.ok(!(await page.locator('.finding-prose').first().textContent()).startsWith('\n'));
    await page.screenshot({ path: path.join(output, `answer-${width}.png`), fullPage: true });
    checks.push({ width, ...check, alignment });
  }
  assert.deepEqual(errors, []);
  writeFileSync(path.join(output, 'checks.json'), JSON.stringify({ checks, errors }, null, 2));
  console.log(JSON.stringify({ checks, errors }));
} finally {
  await browser?.close();
  await server.close();
}
