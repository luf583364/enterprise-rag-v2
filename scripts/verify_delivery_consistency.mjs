// Mount real answer components with synthetic Analysis projections; never call business APIs.
import assert from "node:assert/strict";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "../apps/web/node_modules/@playwright/test/index.mjs";
import { createServer } from "../apps/web/node_modules/vite/dist/node/index.js";

const root = fileURLToPath(new URL("../", import.meta.url));
const output = path.join(root, "logs/delivery-implementation-20261017");
const entry = `
import { createApp, h, reactive } from 'vue';
import { createPinia } from 'pinia';
import MessageBubble from '/src/components/MessageBubble.vue';
import '/src/styles/tokens.css';
const binding = { claim_ids: [], data_view_ids: [], comparison_matrix_ids: [], calculation_ids: [], limitation_ids: [], evidence_ids: [] };
const block = { binding, citation_ids: [], visibility: 'primary' };
const view = { schema_version: 'answer-view-model.v1', view_model_id: 'view', request_id: 'request', trace_id: 'request', status: 'partial',
  locale: 'zh-CN', timezone: 'Asia/Shanghai', citations: [], artifacts: [], capabilities: [], reason_codes: [],
  blocks: [
    { ...block, kind: 'summary', block_id: 'summary', order: 1, label: '结论', headline: '已核验结果', body: '这段文字来自结构化答案。' },
    { ...block, kind: 'data_table', block_id: 'table', order: 2, label: '订单明细', columns: [
      { column_id: 'price', label: '销售单价', value_type: 'decimal', width_hint: 'normal' },
      { column_id: 'count', label: '数量', value_type: 'integer', width_hint: 'normal' }],
      rows: [{ row_id: 'line', cells: [
        { column_id: 'price', value: '123456789012345.67', status: 'ready', citation_ids: [] },
        { column_id: 'count', value: 0, status: 'ready', citation_ids: [] }]}], row_count: 1 },
    { ...block, kind: 'limitations', block_id: 'limitations', order: 3, label: '限制说明', items: [
      { limitation_id: 'missing', code: 'UNMAPPED_FIELD', severity: 'warning', message: '缺少采购单价，不能据此计算采购总额。' } ] }
  ] };
const message = reactive({ id: 'message', role: 'assistant', status: 'complete', citations: [], content: '旧兼容文本不能代替结构化答案。', answerView: view });
window.fixture = message;
createApp({ render: () => h(MessageBubble, { message }) }).use(createPinia()).mount('#fixture');
`;
const server = await createServer({
  root: path.join(root, "apps/web"), configFile: path.join(root, "apps/web/vite.config.ts"),
  logLevel: "error", server: { host: "127.0.0.1", port: 0, open: false },
  plugins: [{ name: "delivery-consistency", resolveId(id) { return id === "/__delivery-entry.js" ? "\0delivery-entry" : null; },
    load(id) { return id === "\0delivery-entry" ? entry : null; },
    configureServer(vite) { vite.middlewares.use("/__delivery-check", (_req, res) => {
      res.setHeader("Content-Type", "text/html; charset=utf-8");
      res.end('<!doctype html><html lang="zh-CN"><body><div id="fixture"></div><script type="module" src="/__delivery-entry.js"></script></body></html>');
    }); },
  }],
});
let browser;
try {
  mkdirSync(output, { recursive: true });
  await server.listen();
  const origin = `http://127.0.0.1:${server.httpServer.address().port}`;
  browser = await chromium.launch({ headless: true, executablePath: process.env.UI_BROWSER_PATH || "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe" });
  const page = await browser.newPage({ reducedMotion: "reduce" });
  const errors = [], requests = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/*", route => {
    const url = new URL(route.request().url());
    if (url.origin !== origin || url.pathname.startsWith("/api/")) {
      requests.push(url.origin === origin ? url.pathname : url.origin);
      return route.abort();
    }
    return route.continue();
  });
  await page.addInitScript(() => {
    window.copied = null;
    Object.defineProperty(navigator, "clipboard", { value: { writeText: async value => { window.copied = value; } } });
  });
  const checks = [];
  for (const width of [1440, 1920, 3840]) {
    await page.setViewportSize({ width, height: 1080 });
    await page.goto(origin + "/__delivery-check");
    await page.getByText("这段文字来自结构化答案。", { exact: true }).waitFor();
    assert.equal(await page.locator(".answer-view").count(), 1);
    assert.equal(await page.getByText("旧兼容文本不能代替结构化答案。", { exact: true }).count(), 0);
    const before = await page.locator(".answer-view").innerHTML();
    await page.getByRole("button", { name: "复制助手回答" }).click();
    const copied = await page.evaluate(() => window.copied);
    assert.ok(copied?.includes("这段文字来自结构化答案。"));
    assert.ok(copied.includes("123456789012345.67"));
    assert.match(copied, /\b0\b/);
    assert.ok(copied.includes("缺少采购单价，不能据此计算采购总额。"));
    assert.ok(!copied.includes("旧兼容文本"));
    assert.equal(await page.locator(".answer-view").innerHTML(), before);
    assert.equal(await page.locator(".limitation-details[open]").count(), 0);
    checks.push({ width, structuredCopy: true, limitationsRetained: true, exactAmount: true, layoutUnchanged: true });
    await page.screenshot({ path: path.join(output, `answer-${width}.png`), fullPage: true });
  }
  await page.evaluate(() => { window.fixture.content = ''; });
  await page.getByRole("button", { name: "复制助手回答" }).click();
  assert.ok((await page.evaluate(() => window.copied)).includes("缺少采购单价"));
  await page.evaluate(() => { window.fixture.answerView = null; window.fixture.content = '普通回答保留原有 **Markdown**。'; });
  await page.getByRole("button", { name: "复制助手回答" }).click();
  assert.equal(await page.evaluate(() => window.copied), "普通回答保留原有 **Markdown**。");
  assert.deepEqual(errors, []);
  assert.deepEqual(requests, []);
  writeFileSync(path.join(output, "browser.json"), JSON.stringify({ checks, viewOnlyCopy: true, plainCopyUnchanged: true, errors, requests }, null, 2));
  console.log(JSON.stringify({ checks, viewOnlyCopy: true, plainCopyUnchanged: true, errors, requests }));
} finally {
  await browser?.close();
  await server.close();
}
