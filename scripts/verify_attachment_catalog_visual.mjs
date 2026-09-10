/** One-page attachment smoke test. Synthetic accounts/files; all API traffic intercepted. */
import assert from "node:assert/strict";
import { existsSync, mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "../apps/web/node_modules/@playwright/test/index.mjs";
import { createServer } from "../apps/web/node_modules/vite/dist/node/index.js";

const root = fileURLToPath(new URL("../", import.meta.url));
const output = path.join(root, "logs/attachment-catalog-visual");
const id = "\0attachment-catalog-smoke";
const entry = `
import { createApp } from 'vue';
import { createPinia } from 'pinia';
import { createRouter, createMemoryHistory } from 'vue-router';
import View from '/src/views/MyAttachmentsView.vue';
import { useAuthStore } from '/src/stores/auth';
import '/src/styles/tokens.css';
const app = createApp(View), pinia = createPinia();
app.use(pinia);
const auth = useAuthStore();
auth.user = { user_id: 'synthetic-owner', username: 'synthetic', status: 'ACTIVE' };
const router = createRouter({ history: createMemoryHistory(), routes: [{path:'/',component:View},{path:'/dialogue',component:View}] });
app.use(router); await router.isReady(); app.mount('#fixture');
`;
const server = await createServer({
  root: path.join(root, "apps/web"), configFile: path.join(root, "apps/web/vite.config.ts"),
  logLevel: "error", server: { host: "127.0.0.1", port: 0, open: false },
  plugins: [{ name: "attachment-catalog-smoke", resolveId(key) { return key === "/__catalog-entry.js" ? id : null; },
    load(key) { return key === id ? entry : null; },
    configureServer(vite) { vite.middlewares.use("/__catalog-smoke", (_req, res) => {
      res.setHeader("Content-Type", "text/html; charset=utf-8");
      res.end('<!doctype html><html lang="zh-CN"><meta name="viewport" content="width=device-width,initial-scale=1"><title>附件中心合成验收</title><body><div id="fixture"></div><script type="module" src="/__catalog-entry.js"></script></body></html>');
    }); },
  }],
});
let browser;
try {
  await server.listen();
  const port = server.httpServer.address().port;
  const chrome = "C:/Program Files/Google/Chrome/Application/chrome.exe";
  const executablePath = existsSync(chromium.executablePath()) ? chromium.executablePath() : chrome;
  browser = await chromium.launch({ headless: true, executablePath });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  let records = [1, 2].map(n => ({ attachment_ref: `att_${String(n).repeat(32)}`,
    file_name: `合成验收_${n === 1 ? '设备借用说明' : '会议纪要'}.txt`, content_type: "text/plain",
    source_type: "document", size_bytes: 128, created_at: "2026-09-08T02:00:00Z",
    source_session_id: `s${n}`, source_session_title: n === 1 ? "设备管理咨询" : "月度工作安排", status: "ready" }));
  await page.route("**/*", async route => {
    const url = new URL(route.request().url());
    if (url.hostname !== "127.0.0.1" || url.port !== String(port)) return route.abort();
    if (!url.pathname.startsWith("/api/")) return route.continue();
    if (url.pathname === "/api/chat/attachment-assets/capability") return route.fulfill({ json: { schema_version: "chat-attachment-catalog.v1", enabled: true } });
    if (url.pathname === "/api/sessions") return route.fulfill({ json: [{ session_id: "s1", title: "设备管理咨询" }, { session_id: "s2", title: "月度工作安排" }] });
    if (route.request().method() === "DELETE") { records = records.filter(r => !url.pathname.endsWith(r.attachment_ref)); return route.fulfill({ status: 204 }); }
    if (url.pathname.endsWith("/content")) return route.fulfill({ body: "Synthetic attachment content", contentType: "text/plain" });
    if (url.pathname === "/api/chat/attachment-assets") return route.fulfill({ json: {
      schema_version: "chat-attachment-catalog.v1", items: records.filter(r => r.file_name.includes(url.searchParams.get("q") || "")), next_cursor: null,
    } });
    return route.abort();
  });
  await page.goto(`http://127.0.0.1:${port}/__catalog-smoke`);
  await page.getByText("合成验收_设备借用说明.txt", { exact: true }).waitFor();
  mkdirSync(output, { recursive: true });
  await page.screenshot({ path: path.join(output, "desktop.png"), fullPage: true });
  await page.getByRole("button", { name: "预览", exact: true }).first().click();
  await page.getByRole("dialog").waitFor();
  await page.getByRole("button", { name: "关闭预览" }).click();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "下载", exact: true }).first().click();
  assert.match((await download).suggestedFilename(), /设备借用说明/);
  await page.getByPlaceholder("查找上传的文件").fill("设备");
  await page.getByRole("button", { name: "查找", exact: true }).click();
  await page.getByText("合成验收_会议纪要.txt", { exact: true }).waitFor({ state: "hidden" });
  page.once("dialog", dialog => dialog.accept());
  await page.getByRole("button", { name: "删除", exact: true }).click();
  await page.getByText("附件已删除", { exact: true }).waitFor();
  await page.getByPlaceholder("查找上传的文件").fill("");
  await page.getByRole("button", { name: "查找", exact: true }).click();
  await page.getByText("合成验收_会议纪要.txt", { exact: true }).waitFor();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: path.join(output, "mobile.png"), fullPage: true });
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  assert.deepEqual(errors, []);
  console.log("PASS: find, preview, download, delete; desktop/mobile; no page errors or external API access.");
} finally {
  await browser?.close();
  await server.close();
}
