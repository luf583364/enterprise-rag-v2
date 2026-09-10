/** Focused chat progress smoke; synthetic events, all API requests intercepted. */
import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "../apps/web/node_modules/@playwright/test/index.mjs";
import { createServer } from "../apps/web/node_modules/vite/dist/node/index.js";

const root = fileURLToPath(new URL("../", import.meta.url));
const id = "\0execution-progress-smoke";
const entry = `
import { createApp, h } from 'vue';
import { createPinia } from 'pinia';
import MessageBubble from '/src/components/MessageBubble.vue';
import { useChatStore } from '/src/stores/chat';
import '/src/styles/tokens.css';
const app = createApp({ components: {MessageBubble}, setup() {
  const store = useChatStore();
  window.fixture = { start(session, request) { store.beginTurn(session, '合成资料处理验证', {persist:false});
    store.applyEvent({type:'start',session_id:session,request_id:request,timestamp:'2026-09-08T04:00:00Z'}); },
    event(value) {store.applyEvent(value);}, abort() {store.abortStream();} };
  return () => h('main', {style:'max-width:760px;margin:32px auto;padding:20px'}, [
    h('h1', '任务处理进度'), ...store.messages.map(m => h(MessageBubble, {key:m.id,message:m}))]);
} });
app.use(createPinia()); app.mount('#fixture');
`;
const server = await createServer({
  root: path.join(root, "apps/web"), configFile: path.join(root, "apps/web/vite.config.ts"),
  logLevel: "error", server: { host: "127.0.0.1", port: 0, open: false },
  plugins: [{ name: "execution-progress-smoke",
    resolveId(key) { return key === "/__execution-entry.js" ? id : null; },
    load(key) { return key === id ? entry : null; },
    configureServer(vite) { vite.middlewares.use("/__execution-smoke", (_req, res) => {
      res.setHeader("Content-Type", "text/html; charset=utf-8");
      res.end('<!doctype html><html lang="zh-CN"><meta name="viewport" content="width=device-width,initial-scale=1"><title>执行进度合成验收</title><body><div id="fixture"></div><script type="module" src="/__execution-entry.js"></script></body></html>');
    }); },
  }],
});
let browser;
try {
  await server.listen();
  const port = server.httpServer.address().port;
  browser = await chromium.launch({ headless: true, executablePath: existsSync(chromium.executablePath())
    ? chromium.executablePath() : "C:/Program Files/Google/Chrome/Application/chrome.exe" });
  const page = await browser.newPage({ viewport: { width: 1100, height: 760 } });
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/*", route => {
    const url = new URL(route.request().url());
    if (url.hostname !== "127.0.0.1" || url.port !== String(port)) return route.abort();
    if (url.pathname.startsWith("/api/")) return route.fulfill({ json: {} });
    return route.continue();
  });
  await page.goto(`http://127.0.0.1:${port}/__execution-smoke`);
  await page.waitForFunction(() => Boolean(window.fixture));
  const progress = { schema_version: "execution-task-progress.v2", request_id: "r1", agent_run_id: "run1",
    sequence: 4, plan_revision: 1, phase: "analysis", status: "running",
    nodes: [1, 2].map(n => ({ node_id: `step-${String(n).repeat(16)}`, ordinal: n, status: "completed" })) };
  await page.evaluate(p => { window.fixture.start("s1", "r1"); window.fixture.event({type: "task_progress", progress: p}); }, progress);
  await page.getByText("正在分析并核验结论", {exact: true}).waitFor();
  await page.locator("summary").filter({hasText: "查看 2 个处理步骤"}).click();
  assert.equal(await page.getByText("回答已核验", {exact: true}).count(), 0);
  await page.screenshot({ path: path.join(root, "docs/reports/task6-execution-progress.desktop.png"), fullPage: true });
  await page.setViewportSize({width: 390, height: 760});
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  await page.screenshot({ path: path.join(root, "docs/reports/task6-execution-progress.mobile.png"), fullPage: true });
  await page.evaluate(p => {
    window.fixture.event({type: "task_progress", progress: {...p, sequence: 5, status: "completed"}});
    window.fixture.event({type: "answer_delta", content: "这是合成验证回答。"});
    window.fixture.event({type: "done", request_id: "r1", latency_ms: 10});
  }, progress);
  await page.getByText("回答已核验", {exact: true}).waitFor();
  await page.evaluate(p => {
    window.fixture.start("s1", "r2");
    window.fixture.event({type: "task_progress", progress: {...p, request_id: "r2", agent_run_id: "run2"}});
    window.fixture.abort();
    window.fixture.event({type: "task_progress", progress: {...p, request_id: "r2", sequence: 9, status: "completed"}});
  }, progress);
  await page.getByText("进度已停止更新", {exact: true}).waitFor();
  await page.evaluate(p => {
    window.fixture.start("s2", "r3");
    window.fixture.event({type: "task_progress", progress: {...p, request_id: "r2", sequence: 10}});
  }, progress);
  assert.equal(await page.getByLabel("任务处理进度").count(), 0);
  assert.deepEqual(errors, []);
  console.log("Passed: verified completion, tool/answer separation, cancel, stale session, narrow viewport. Synthetic only.");
} finally {
  if (browser) await browser.close();
  await server.close();
}
