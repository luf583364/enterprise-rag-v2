/** Real composer interaction checks with synthetic state; all API access is blocked. */
import assert from "node:assert/strict";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "../apps/web/node_modules/@playwright/test/index.mjs";
import { createServer } from "../apps/web/node_modules/vite/dist/node/index.js";

const root = fileURLToPath(new URL("../", import.meta.url));
const output = path.join(root, "logs/composer-action-20261020");
const moduleId = "\0composer-preview";
const entry = `
import { createApp, reactive } from 'vue';
import DialogueComposer from '/src/components/dialogue/DialogueComposer.vue';
import '/src/styles/tokens.css';
import '/src/styles/themes.css';
const state = reactive({ draft: '介绍一下企业知识库', busy: false, disabled: false, sends: 0, stops: 0, queued: [] });
window.composerState = state;
createApp({ components: { DialogueComposer }, setup() {
  return { state, send() { state.sends++; state.busy = true; }, stop() { state.stops++; state.busy = false; },
    queue(content) { state.queued.push({ id: String(state.queued.length), content, editing: false, error: null, bindingRevision: null }); } };
}, template: \`
<main><header><p>DHE · 智能对话</p><h1>{{ state.busy ? '正在回答' : '开始一段对话' }}</h1>
<span>本地交互检查 · 使用演示状态</span></header>
<DialogueComposer v-model="state.draft" :busy="state.busy" :can-stop="state.busy" :disabled="state.disabled"
  queue-enabled :queued-messages="state.queued" @send-message="send" @stop="stop" @queue-message="queue" />
</main>\` }).mount('#app');
`;
const server = await createServer({
  root: path.join(root, "apps/web"),
  resolve: { alias: { vue: path.join(root, "apps/web/node_modules/vue/dist/vue.esm-bundler.js") } },
  server: { host: "127.0.0.1", port: 0, open: false },
  plugins: [{
    name: "composer-preview",
    resolveId(id) { if (id === "virtual:composer-preview") return moduleId; },
    load(id) { if (id === moduleId) return entry; },
    configureServer(vite) {
      vite.middlewares.use("/__composer", async (_req, res) => {
        res.setHeader("Content-Type", "text/html");
        res.end(await vite.transformIndexHtml("/__composer", `<!doctype html><html lang="zh-CN"><head>
<meta name="viewport" content="width=device-width, initial-scale=1"><title>对话操作检查</title><style>
body { margin:0; min-height:100vh; background:var(--app-canvas); }
main { width:1040px; margin:160px auto 0; } header { margin-bottom:48px; }
header p { color:var(--c-brand-link);font-size:14px; } h1 { font-size:26px;margin:12px 0; }
header span { color:var(--c-text-sub);font-size:14px; }
</style></head><body><div id="app"></div><script type="module" src="/@id/virtual:composer-preview"></script></body></html>`));
      });
    },
  }],
});
let browser;
try {
  await server.listen();
  const origin = `http://127.0.0.1:${server.httpServer.address().port}`;
  const chrome = "C:/Program Files/Google/Chrome/Application/chrome.exe";
  const executablePath = existsSync(chromium.executablePath()) ? chromium.executablePath() : existsSync(chrome) ? chrome : undefined;
  browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
  const context = await browser.newContext({ viewport: { width: 1680, height: 960 }, reducedMotion: "no-preference" });
  const blocked = [];
  await context.route("**/*", route => {
    const url = route.request().url();
    if (url.startsWith(origin + "/") && !new URL(url).pathname.startsWith("/api/")) return route.continue();
    blocked.push(url);
    return route.abort();
  });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  mkdirSync(output, { recursive: true });
  await page.goto(origin + "/__composer");
  const button = page.locator(".send-btn");
  const draft = page.getByRole("textbox", { name: "输入对话问题" });
  await page.getByRole("button", { name: "发送消息", exact: true }).waitFor();
  await button.evaluate(el => { window.originalActionButton = el; });
  await page.locator("main").screenshot({ path: path.join(output, "send.png") });
  await button.click();
  await page.getByRole("button", { name: "停止回答", exact: true }).waitFor();
  await page.waitForFunction(() => !document.querySelector('.composer-action-enter-active, .composer-action-leave-active'));
  assert.equal(await button.count(), 1);
  assert.equal(await page.locator(".stop-btn").count(), 0);
  assert(await button.evaluate(el => el === window.originalActionButton));
  assert.equal(await button.getAttribute("type"), "button");
  assert.equal(await page.evaluate(() => window.composerState.sends), 1);
  await page.locator("main").screenshot({ path: path.join(output, "stop.png") });
  await draft.fill("回答完成后查看使用说明");
  await draft.press("Enter");
  assert.equal(await draft.inputValue(), "");
  assert.deepEqual(await page.evaluate(() => window.composerState.queued.map(item => item.content)), ["回答完成后查看使用说明"]);
  assert.equal(await page.evaluate(() => window.composerState.sends), 1);
  await draft.fill("保留的下一条草稿");
  await button.click();
  await page.getByRole("button", { name: "发送消息", exact: true }).waitFor();
  assert.deepEqual(await page.evaluate(() => ({ sends: window.composerState.sends, stops: window.composerState.stops })), { sends: 1, stops: 1 });
  assert.equal(await draft.inputValue(), "保留的下一条草稿");
  assert.equal(await page.evaluate(() => window.composerState.queued.length), 1);
  await page.evaluate(() => { window.composerState.queued = []; });
  await draft.press("Enter");
  await page.getByRole("button", { name: "停止回答", exact: true }).waitFor();
  assert.equal(await page.evaluate(() => window.composerState.sends), 2);
  await page.evaluate(() => { window.composerState.disabled = true; });
  assert(await button.isEnabled());
  await button.focus();
  await page.keyboard.press("Enter");
  assert.equal(await page.evaluate(() => window.composerState.stops), 2);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.evaluate(() => { window.composerState.disabled = false; window.composerState.busy = true; });
  await page.getByRole("button", { name: "停止回答", exact: true }).waitFor();
  await page.waitForFunction(() => !document.querySelector('.composer-action-enter-active, .composer-action-leave-active'));
  const reducedMotion = await button.locator("svg").evaluate(el => {
    el.classList.add("composer-action-enter-active", "composer-action-enter-from");
    const style = getComputedStyle(el);
    const result = { transform: style.transform, property: style.transitionProperty, duration: style.transitionDuration };
    el.classList.remove("composer-action-enter-active", "composer-action-enter-from");
    return result;
  });
  assert.equal(reducedMotion.transform, "none");
  assert.equal(reducedMotion.property, "opacity");
  assert(parseFloat(reducedMotion.duration) <= 0.08);
  await button.click();
  assert.equal(await page.evaluate(() => window.composerState.stops), 3);
  assert.deepEqual(errors, []);
  assert.deepEqual(blocked, []);
  const results = { interactions: "passed", singleStableButton: true, queueAndDraftRetained: true, reducedMotion, browserErrors: errors, apiRequests: 0, output };
  writeFileSync(path.join(output, "results.json"), JSON.stringify(results, null, 2));
  console.log(JSON.stringify(results, null, 2));
} finally {
  await browser?.close();
  await server.close();
}
