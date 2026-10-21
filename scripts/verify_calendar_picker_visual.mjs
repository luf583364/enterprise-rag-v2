/** Isolated, real Vue date-picker interaction checks; no business API or data. */
import assert from "node:assert/strict";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "../apps/web/node_modules/@playwright/test/index.mjs";
import { createServer } from "../apps/web/node_modules/vite/dist/node/index.js";

const root = fileURLToPath(new URL("../", import.meta.url));
const output = path.join(root, "logs/calendar-picker-20261020");
const moduleId = "\0calendar-preview";
const entry = `
import { createApp, reactive, watch } from 'vue';
import AppDatePicker from '/src/components/ui/AppDatePicker.vue';
import '/src/styles/tokens.css';
import '/src/styles/themes.css';
const state = reactive({ value: '2026-09-10T15:47', date: '', startMonth: '2025-01', endMonth: '2025-12', disabled: false, changes: 0 });
watch(() => state.value, () => state.changes++);
window.calendarState = state;
createApp({ components: { AppDatePicker }, setup: () => ({ state }), template: \`
<main class="fixture">
  <header><span class="seal">◇</span><div><small>访问控制</small><h1>设置有效期</h1></div></header>
  <section><h2>用户直接例外</h2><p>选择例外授权的到期时间</p>
    <div class="fields"><label>用户 ID<input value="演示用户 · 仅用于界面检查" readonly></label>
    <label>到期时间<AppDatePicker v-model="state.value" with-time aria-label="到期时间" :disabled="state.disabled" /></label></div>
  </section>
  <section class="month-fixture"><h2>查询期间</h2><p>月份组件演示 · 不连接业务数据</p><div class="fields">
    <label>开始月份<AppDatePicker v-model="state.startMonth" month-only min="2024-01" max="2025-12" aria-label="开始月份" /></label>
    <label>结束月份（含当月）<AppDatePicker v-model="state.endMonth" month-only min="2024-01" max="2025-12" aria-label="结束月份（含当月）" /></label>
  </div></section>
</main>
<aside class="fixture secondary"><label>开始日期<AppDatePicker v-model="state.date" aria-label="开始日期" /></label>
<button id="outside" type="button">其他表单操作</button></aside>\` }).mount('#app');
`;
let browser;
const server = await createServer({
  root: path.join(root, "apps/web"),
  resolve: { alias: { vue: path.join(root, "apps/web/node_modules/vue/dist/vue.esm-bundler.js") } },
  server: { host: "127.0.0.1", port: 0 },
  plugins: [{
    name: "calendar-preview",
    resolveId(id) { if (id === "virtual:calendar-preview") return moduleId; },
    load(id) { if (id === moduleId) return entry; },
    configureServer(vite) {
      vite.middlewares.use("/__calendar", async (_req, res) => {
        res.setHeader("Content-Type", "text/html");
        res.end(await vite.transformIndexHtml("/__calendar", `<!doctype html><html lang="zh-CN"><head><meta name="viewport" content="width=device-width, initial-scale=1"><title>日历组件界面检查</title><style>
body { background:var(--app-canvas);min-height:100vh;padding:1px 0; }
.fixture { width:min(1080px,calc(100% - 48px));margin:90px auto 0;background:var(--c-surface-soft);border:1px solid var(--c-border);border-radius:16px;overflow:hidden;box-shadow:var(--panel-shadow); }
.fixture header { display:flex;gap:14px;align-items:center;padding:22px 26px;background:linear-gradient(110deg,var(--c-brand-soft),transparent);border-bottom:1px solid var(--c-border); }
.seal { display:grid;place-items:center;width:42px;height:42px;border-radius:11px;background:var(--c-brand);color:white;font-size:25px; }
h1 { margin:2px 0 0;font-size:20px; } small { color:var(--c-brand);font-size:11px; } section { padding:26px; } h2 { font-size:15px;margin:0 0 4px; } p { color:var(--c-text-sub);font-size:12px;margin:0 0 20px; }
.fields { display:grid;grid-template-columns:1fr 1fr;gap:20px; } label { display:grid;gap:8px;font-size:12px;color:var(--c-text-sub); } .fields>label>input { width:100%;min-width:0;height:38px;padding:8px 12px;border:1px solid var(--c-border);border-radius:8px;background:white;color:var(--c-text-sub);font-size:12px; }
.secondary { margin-top:24px;padding:24px;display:flex;align-items:end;gap:20px; }.secondary>label{width:260px;}.secondary>button{border:1px solid var(--c-border);background:white;border-radius:8px;padding:8px 12px;white-space:nowrap;}
@media(max-width:600px){.fixture{width:calc(100% - 32px);margin-top:28px;} .fixture header{padding:18px;}section{padding:18px;}.fields{grid-template-columns:1fr;gap:16px;}.secondary{flex-wrap:wrap;padding:18px;}}
</style></head><body><div id="app"></div><script type="module" src="/@id/virtual:calendar-preview"></script></body></html>`));
      });
    },
  }],
});
try {
  await server.listen();
  const address = server.httpServer.address();
  const origin = `http://127.0.0.1:${address.port}`;
  const installedChrome = "C:/Program Files/Google/Chrome/Application/chrome.exe";
  const executablePath = existsSync(chromium.executablePath()) ? chromium.executablePath()
    : existsSync(installedChrome) ? installedChrome : undefined;
  browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
  const context = await browser.newContext({ timezoneId: "Asia/Shanghai", reducedMotion: "reduce" });
  await context.route("**/*", route => route.request().url().startsWith(origin + "/") && !new URL(route.request().url()).pathname.startsWith("/api/") ? route.continue() : route.abort());
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  mkdirSync(output, { recursive: true });
  const results = [];
  const trigger = () => page.getByRole("button", { name: /^到期时间，/ });
  const panel = () => page.getByRole("dialog", { name: "到期时间 · 选择日期与时间" });
  const value = () => page.evaluate(() => window.calendarState.value);
  for (const width of [1440, 1680, 1920, 390, 320]) {
    await page.setViewportSize({ width, height: 960 });
    await page.goto(origin + "/__calendar");
    await trigger().click();
    await panel().waitFor();
    const rect = await panel().boundingBox();
    assert(rect.x >= 0 && rect.x + rect.width <= width + 1 && rect.y >= 0 && rect.y + rect.height <= 961);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    assert(await panel().evaluate(el => el.matches(":popover-open")));
    await page.screenshot({ path: path.join(output, `calendar-${width}.png`) });
    if (width === 1440) await panel().screenshot({ path: path.join(output, "calendar-detail.png") });
    await page.keyboard.press("Escape");
    assert(await trigger().evaluate(el => el === document.activeElement));
    assert.equal(await value(), "2026-09-10T15:47");
    results.push({ width, bounds: rect, noOverflow: true, topLayer: true });
  }
  await page.setViewportSize({ width: 1440, height: 960 });
  await page.goto(origin + "/__calendar");
  await trigger().click();
  await panel().waitFor();
  await trigger().click();
  await panel().waitFor({ state: "hidden" });
  await trigger().focus();
  await page.keyboard.press("Enter");
  await panel().waitFor();
  await page.keyboard.press("ArrowRight");
  assert.equal(await page.evaluate(() => document.activeElement.dataset.date), "2026-09-11");
  await page.keyboard.press(" ");
  await panel().getByRole("button", { name: "取消", exact: true }).click();
  assert.equal(await value(), "2026-09-10T15:47");
  await trigger().click();
  await panel().getByRole("button", { name: "2026 年 9 月", exact: true }).click();
  await panel().getByLabel("年份", { exact: true }).fill("2028");
  await panel().getByRole("button", { name: "2 月", exact: true }).click();
  await panel().getByRole("button", { name: "2028年2月29日", exact: true }).click();
  await panel().getByLabel("小时", { exact: true }).fill("24");
  assert(await panel().getByRole("button", { name: "确定", exact: true }).isDisabled());
  await panel().getByLabel("小时", { exact: true }).fill("9");
  await panel().getByLabel("分钟", { exact: true }).fill("5");
  await panel().getByRole("button", { name: "确定", exact: true }).click();
  assert.equal(await value(), "2028-02-29T09:05");
  await trigger().click();
  await page.getByRole("button", { name: "其他表单操作" }).click();
  assert.equal(await panel().count(), 0);
  assert.equal(await value(), "2028-02-29T09:05");
  await trigger().click();
  await panel().getByRole("button", { name: "清空", exact: true }).click();
  assert.equal(await value(), "");
  await trigger().click();
  assert(await panel().getByRole("button", { name: "确定", exact: true }).isDisabled());
  await panel().getByRole("button", { name: "今天", exact: true }).click();
  const expectedToday = await page.evaluate(() => {
    const now = new Date(); return `${now.getFullYear()}-${String(now.getMonth()+1).padStart(2,'0')}-${String(now.getDate()).padStart(2,'0')}`;
  });
  await panel().getByRole("button", { name: "确定", exact: true }).click();
  assert((await value()).startsWith(expectedToday + "T"));
  await page.getByRole("button", { name: /^开始日期，/ }).click();
  const datePanel = page.getByRole("dialog", { name: "开始日期 · 选择日期" });
  assert.equal(await datePanel.getByLabel("小时", { exact: true }).count(), 0);
  await datePanel.getByRole("button", { name: "今天", exact: true }).click();
  await datePanel.getByRole("button", { name: "确定", exact: true }).click();
  assert.equal(await page.evaluate(() => window.calendarState.date), expectedToday);
  await page.evaluate(() => { window.calendarState.disabled = true; });
  assert(await trigger().isDisabled());
  await page.evaluate(() => { window.calendarState.disabled = false; });
  await page.setViewportSize({ width: 390, height: 420 });
  await trigger().click();
  await panel().waitFor();
  await page.screenshot({ path: path.join(output, "calendar-short.png") });
  const small = await panel().boundingBox();

  assert(small.y >= 0 && small.y + small.height <= 421);
  await panel().getByRole("button", { name: "关闭日历" }).focus();
  await page.keyboard.press("Shift+Tab");
  assert.equal(await page.evaluate(() => document.activeElement.textContent.trim()), "确定");
  await page.keyboard.press("Tab");
  assert.equal(await page.evaluate(() => document.activeElement.getAttribute("aria-label")), "关闭日历");
  await page.keyboard.press("Escape");
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.goto(origin + "/__calendar");
  await page.evaluate(() => { document.documentElement.dataset.colorTheme = "violet"; });
  const monthTrigger = () => page.getByRole("button", { name: /^开始月份，/ });
  const monthPanel = () => page.getByRole("dialog", { name: "开始月份 · 选择月份" });
  await monthTrigger().click();
  await monthPanel().waitFor();
  await page.waitForFunction(() => {
    const anchor = document.querySelector('.date-picker__trigger[aria-expanded="true"]')?.getBoundingClientRect();
    const popover = document.querySelector('.date-picker__panel.is-month-only:popover-open')?.getBoundingClientRect();
    return anchor && popover && Math.abs(anchor.left - popover.left) < 2 && popover.top > anchor.bottom;
  });
  assert(await monthPanel().getByRole("button", { name: "下一年", exact: true }).isDisabled());
  const monthBounds = await monthPanel().boundingBox();
  assert.equal(monthBounds.width, 288);
  assert(monthBounds.height <= 300);
  await monthPanel().screenshot({ path: path.join(output, "month-start-detail.png") });
  await page.screenshot({ path: path.join(output, "month-start-1920.png") });
  await page.keyboard.press("ArrowRight");
  assert.equal(await page.evaluate(() => document.activeElement.dataset.month), "2025-02");
  await page.keyboard.press(" ");
  assert.equal(await page.evaluate(() => window.calendarState.startMonth), "2025-01");
  await monthPanel().getByRole("button", { name: "取消", exact: true }).click();
  assert.equal(await page.evaluate(() => window.calendarState.startMonth), "2025-01");
  assert(await monthTrigger().evaluate(el => el === document.activeElement));
  await monthTrigger().click();
  await monthPanel().getByRole("button", { name: "上一年", exact: true }).click();
  assert(await monthPanel().getByRole("button", { name: "上一年", exact: true }).isDisabled());
  await monthPanel().getByRole("button", { name: "2024年12月", exact: true }).click();
  await page.keyboard.press("ArrowRight");
  assert.equal(await page.evaluate(() => document.activeElement.dataset.month), "2025-01");
  await monthPanel().getByRole("button", { name: "确定", exact: true }).click();
  assert.equal(await page.evaluate(() => window.calendarState.startMonth), "2024-12");
  await monthTrigger().click();
  await monthPanel().getByRole("button", { name: "清空", exact: true }).click();
  assert.equal(await page.evaluate(() => window.calendarState.startMonth), "");
  await monthTrigger().click();
  assert(await monthPanel().getByRole("button", { name: "确定", exact: true }).isDisabled());
  await monthPanel().getByRole("button", { name: "2025年1月", exact: true }).click();
  await monthPanel().getByRole("button", { name: "确定", exact: true }).click();
  assert.equal(await page.evaluate(() => window.calendarState.startMonth), "2025-01");
  const endTrigger = page.getByRole("button", { name: /^结束月份（含当月），/ });
  await endTrigger.click();
  const endPanel = page.getByRole("dialog", { name: "结束月份（含当月） · 选择月份" });
  assert.equal(await endPanel.getByRole("button", { name: "2025年12月", exact: true }).getAttribute("aria-pressed"), "true");
  assert(await endPanel.getByRole("button", { name: "本月", exact: true }).isDisabled());
  await endPanel.screenshot({ path: path.join(output, "month-end-detail.png") });
  await page.keyboard.press("Escape");
  assert(await endTrigger.evaluate(el => el === document.activeElement));
  assert.deepEqual(errors, []);
  writeFileSync(path.join(output, "results.json"), JSON.stringify({ results, shortViewport: small, monthBounds, monthInteractions: "passed", interactions: "passed", browserErrors: errors }, null, 2));
  console.log(JSON.stringify({ scenes: results.length + 3, monthBounds, monthInteractions: "passed", interactions: "passed", browserErrors: errors, output }, null, 2));
} finally {
  await browser?.close();
  await server.close();
}
