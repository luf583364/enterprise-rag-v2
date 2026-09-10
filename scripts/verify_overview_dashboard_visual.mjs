/** Phase-one dashboard visual acceptance: fixture data only, no production API calls. */
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "../apps/web/node_modules/@playwright/test/index.mjs";
import { createServer } from "../apps/web/node_modules/vite/dist/node/index.js";

const root = fileURLToPath(new URL("../", import.meta.url));
const outputDirectory = path.join(root, "docs/reports");
const virtualId = "\0overview-dashboard-visual";
const entry = `
import { createApp, h, ref } from 'vue';
import OverviewDashboardView from '/src/modules/console/components/overview/OverviewDashboardView.vue';
import { overviewDashboardFixture } from '/src/modules/console/api/mock/overviewDashboard.ts';
import '/src/styles/tokens.css';
import '/src/modules/console/styles/console.css';

createApp({
  setup() {
    const paused = ref(false);
    const refreshing = ref(false);
    const lastAction = ref('');
    window.dashboardFixture = { lastAction, paused };
    const refresh = () => { refreshing.value = true; lastAction.value = 'refresh'; setTimeout(() => refreshing.value = false, 240); };
    return () => h('div', { class: 'ai-console preview-shell' }, [
      h(OverviewDashboardView, {
        model: overviewDashboardFixture,
        preview: true,
        refreshing: refreshing.value,
        autoRefreshPaused: paused.value,
        onRefresh: refresh,
        onToggleAutoRefresh: () => { paused.value = !paused.value; lastAction.value = 'toggle'; },
        onOpenRequest: id => lastAction.value = 'request:' + id,
        onOpenBadCase: id => lastAction.value = 'case:' + id,
        onOpenKnowledgeBase: id => lastAction.value = 'kb:' + id,
        onSelectRoute: id => lastAction.value = 'route:' + id,
      }),
    ]);
  },
}).mount('#fixture');
`;

const server = await createServer({
  root: path.join(root, "apps/web"),
  configFile: path.join(root, "apps/web/vite.config.ts"),
  logLevel: "error",
  server: { host: "127.0.0.1", port: 0, open: false },
  plugins: [
    {
      name: "overview-dashboard-visual",
      resolveId(id) {
        return id === "/__overview-dashboard-entry.js" ? virtualId : null;
      },
      load(id) {
        return id === virtualId ? entry : null;
      },
      configureServer(vite) {
        vite.middlewares.use("/__overview-dashboard", (_request, response) => {
          response.setHeader("Content-Type", "text/html; charset=utf-8");
          response.end(
            `<!doctype html><html lang="zh-CN"><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>运行总览高保真原型</title><style>body{background:var(--app-canvas);}.preview-shell{min-height:100vh;padding:22px clamp(16px,2.2vw,34px);}</style></head><body><div id="fixture"></div><script type="module" src="/__overview-dashboard-entry.js"></script></body></html>`,
          );
        });
      },
    },
  ],
});

let browser;
try {
  await mkdir(outputDirectory, { recursive: true });
  await server.listen();
  const address = server.httpServer.address();
  const port = typeof address === "object" && address ? address.port : 0;
  browser = await chromium.launch({
    headless: true,
    executablePath: existsSync(chromium.executablePath())
      ? chromium.executablePath()
      : "C:/Program Files/Google/Chrome/Application/chrome.exe",
  });
  const page = await browser.newPage({
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 1,
  });
  const pageErrors = [];
  const remoteRequests = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    if (url.hostname !== "127.0.0.1" || url.port !== String(port)) {
      remoteRequests.push(url.href);
      await route.abort();
      return;
    }
    if (url.pathname.startsWith("/api/")) {
      await route.fulfill({
        status: 500,
        json: { detail: "visual fixture must not call APIs" },
      });
      return;
    }
    await route.continue();
  });
  await page.goto(`http://127.0.0.1:${port}/__overview-dashboard`, {
    waitUntil: "networkidle",
  });
  await page.getByRole("heading", { name: "运行总览", exact: true }).waitFor();
  assert.equal(
    await page.getByText("非拒绝请求占比", { exact: true }).count(),
    1,
  );
  assert.equal(
    await page.getByText("系统运行正常", { exact: true }).count(),
    0,
  );
  assert.equal(await page.locator(".waffle span").count(), 100);
  await page
    .getByRole("button", { name: /^知识库检索 文档与知识库问答 48%$/ })
    .click();
  assert.equal(
    await page.evaluate(() => window.dashboardFixture.lastAction.value),
    "route:doc",
  );
  await page.locator(".focus-column").first().focus();
  assert.equal(await page.getByRole("status").count(), 1);

  const targets = [
    { width: 1440, height: 900, name: "system-overview-dashboard-1440.png" },
    { width: 1024, height: 900, name: "system-overview-dashboard-1024.png" },
    { width: 899, height: 900, name: "system-overview-dashboard-899.png" },
  ];
  for (const target of targets) {
    await page.setViewportSize({ width: target.width, height: target.height });
    await page.evaluate(() => window.scrollTo(0, 0));
    assert.equal(
      await page.evaluate(
        () => document.documentElement.scrollWidth > innerWidth,
      ),
      false,
    );
    await page.screenshot({
      path: path.join(outputDirectory, target.name),
      fullPage: true,
    });
  }
  assert.deepEqual(remoteRequests, []);
  assert.deepEqual(pageErrors, []);
  console.log(
    "Passed: dashboard rendered at 1440/1024/899, no overflow, no API or remote requests.",
  );
} finally {
  if (browser) await browser.close();
  await server.close();
}
