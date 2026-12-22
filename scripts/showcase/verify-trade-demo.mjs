import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { resolve } from "node:path";
const web = fileURLToPath(new URL("../../apps/web/", import.meta.url));
const requireWeb = createRequire(resolve(web, "package.json"));
const { chromium } = requireWeb("playwright");
const { preview } = requireWeb("vite");
const routes = new Set([
  "/admin/profile",
  ...Array.from(
    readFileSync(resolve(web, "src/router/index.ts"), "utf8").matchAll(
      /path: "(\/[^"]*)",\s*name:/g,
    ),
    (m) => m[1],
  ),
  ...Array.from(
    readFileSync(
      resolve(web, "src/modules/console/routes.ts"),
      "utf8",
    ).matchAll(/"(\/admin\/[^"]+)":/g),
    (m) => m[1],
  ),
]);
routes.delete("/login");
const target = process.env.SHOWCASE_URL;
const server = target
  ? null
  : await preview({
      configFile: resolve(web, "showcase/vite.config.mjs"),
      preview: { host: "127.0.0.1", port: 0 },
    });
const origin = target ?? "http://127.0.0.1:" + server.httpServer.address().port;
let browser;
try {
  browser = await chromium.launch({
    executablePath:
      process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
  });
  const page = await browser.newPage({
    viewport: { width: 1440, height: 940 },
    reducedMotion: "reduce",
  });
  const errors = [],
    missing = new Set(),
    unexpected = [];
  page.setDefaultTimeout(8000);
  page.on("pageerror", (e) => {
    errors.push(e.message);
    console.error("pageerror", new URL(page.url()).pathname, e.message);
  });
  page.on("console", (m) => {
    if (m.text().startsWith("[showcase]")) missing.add(m.text());
  });
  page.on("request", (req) => {
    const u = new URL(req.url());
    if (
      ["http:", "https:"].includes(u.protocol) &&
      (u.origin !== origin || u.pathname.startsWith("/api/"))
    )
      unexpected.push(u.origin + u.pathname);
  });
  await page.goto(origin);
  const login = page.getByRole("button", { name: "进入工作台" });
  await login.waitFor();
  assert.equal(
    await page.locator('input[autocomplete="username"]').inputValue(),
    "visitor",
  );
  await page
    .locator('input[autocomplete="current-password"]')
    .fill("incorrect");
  await login.click();
  await page.getByRole("alert").waitFor();
  await page
    .locator('input[autocomplete="current-password"]')
    .fill("TradeDemo26");
  await login.click();
  await page.waitForURL((url) => url.pathname === "/dialogue");
  for (const path of routes) {
    await page.goto(origin + path);
    await page.locator("main h1,main h2,main textarea").first().waitFor();
    await page.waitForLoadState("networkidle");
    assert.equal(new URL(page.url()).pathname, path);
    const heading = (
      await page.locator("main h1,main h2").allTextContents()
    )[0];
    console.log(path, heading || "对话");
    assert.deepEqual(await page.getByRole("alert").allTextContents(), [], path);
  }
  console.log("missing", Array.from(missing));
  assert.deepEqual(errors, []);
  assert.deepEqual([...missing], []);
  assert.deepEqual(unexpected, []);
  await page.goto(origin + "/foreign-trade");
  await page.getByRole("button", { name: "查看记录" }).first().click();
  await page.locator("#trade-evidence").waitFor();
  await page.goto(origin + "/dialogue?new=1");
  const question = page.getByLabel("输入对话问题", { exact: true });
  await question.fill("运输延误怎么处理？");
  await question.press("Enter");
  await page
    .getByText(/运输延误超过两个工作日/)
    .filter({ visible: true })
    .first()
    .waitFor();
  await page.goto(origin + "/dialogue?new=1");
  await page.getByRole("button", { name: "跨库知识问答", exact: true }).click();
  await question.press("Enter");
  const progress = page.getByRole("region", { name: "任务处理进度" }).last();
  await progress.getByRole("button", { name: "已完成", exact: true }).click();
  await progress.getByRole("button", { name: "从授权目录自动选择知识库", exact: true }).click();
  await progress.getByText(/选中贸易运营知识库.*报告治理知识库/).waitFor();
  await page.getByRole("heading", { name: "月报怎么记录" }).waitFor();

  await page.goto(origin + "/dialogue?new=1");
  const picker = page.getByRole("button", { name: "回答模型", exact: true });
  await picker.click();
  await page.getByRole("menuitem", { name: /模型/ }).click();
  await page.getByRole("menuitemradio", { name: "示例 Planner" }).click();
  await picker.getByText("示例 Planner").waitFor();
  await picker.click();
  await page.getByRole("menuitem", { name: /推理等级/ }).click();
  await page.getByRole("menuitemradio", { name: "增强 High" }).click();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "多 Agent 生成报告", exact: true }).click();
  await question.press("Enter");
  await progress.getByRole("button", { name: "已完成", exact: true }).click();
  await progress.getByRole("button", { name: "主 Agent 拆分任务与选择模型", exact: true }).click();
  await progress.getByText(/回答生成使用示例 Planner，推理等级为增强 High/).waitFor();
  await progress.getByRole("button", { name: "委派报表子助手生成经营报告", exact: true }).waitFor();
  await progress.getByRole("button", { name: "销售子助手计算期间指标", exact: true }).waitFor();
  await progress.getByRole("button", { name: "物流子助手汇总发运与在途", exact: true }).waitFor();
  await page.getByRole("heading", { name: "2025 年第四季度经营报告" }).waitFor();

  await page.goto(origin + "/dialogue?new=1");
  await page.getByRole("button", { name: "缺少期间时先澄清", exact: true }).click();
  await question.press("Enter");
  await page.getByText(/你想查哪个期间的销售额/).first().waitFor();
  const clarification = page.getByRole("textbox", { name: "你的补充" });
  await clarification.fill("2025 年第四季度");
  await clarification.press("Enter");
  await page.getByText(/2025 年第四季度销售额合计/).first().waitFor();

  await page.goto(origin + "/admin/model-config");
  await page.getByText("本地合成服务", { exact: true }).first().waitFor();
  await page.getByRole("tab", { name: "用途分配", exact: true }).click();
  const analysisModel = page.getByRole("combobox", { name: "分析规划 内网问答" });
  await analysisModel.click();
  await page.getByRole("option", { name: /示例 Flash/ }).click();
  await page.getByRole("button", { name: "保存用途分配", exact: true }).click();
  await page.getByText("用途分配已保存为草稿，尚未发布。", { exact: true }).waitFor();
  await page.reload();
  await page.getByRole("tab", { name: "用途分配", exact: true }).click();
  await analysisModel.getByText("示例 Flash · showcase-flash", { exact: true }).waitFor();
  for (const path of ["/sales-bi", "/logistics-bi"]) {
    await page.goto(origin + path);
    await page.getByRole("button", { name: "查询数据", exact: true }).click();
    await page.locator(".period-result tbody tr").first().waitFor();
    await page.getByRole("button", { name: "原月报", exact: true }).click();
    await page
      .getByRole("button", {
        name: path === "/sales-bi" ? "查询数据" : "查询总览",
        exact: true,
      })
      .click();
    const rows = page.locator("main table tbody tr");
    await rows.first().waitFor({ state: "attached" });
    const collapsed = page
      .locator("main details:not([open])")
      .filter({ has: page.locator("table tbody tr") })
      .first();
    if (await collapsed.count())
      await collapsed.locator("summary").first().click();
    await rows.filter({ visible: true }).first().waitFor();
  }
  await page.goto(origin + "/knowledge");
  await page
    .getByText("贸易运营知识库（合成）", { exact: true })
    .first()
    .click();
  await page.getByRole("button", { name: "试检索", exact: true }).click();
  await page.getByLabel("测试问题").fill("出口交接单需要哪些材料？");
  await page.locator("dialog form").evaluate((f) => f.requestSubmit());
  await page
    .locator("dialog")
    .getByText(/商业发票/)
    .first()
    .waitFor();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(origin + "/foreign-trade");
  await page.getByRole("heading", { name: "外贸数据库" }).waitFor();
  const result = await page.evaluate(async () => {
    const blocked = await fetch("/api/admin/roles", {
      method: "POST",
      body: "{}",
    });
    await fetch("/api/auth/logout", { method: "POST" });
    return [blocked.status, (await fetch("/api/auth/me")).status];
  });
  assert.deepEqual(result, [403, 401]);
  await page.goto(origin + "/admin/overview");
  await login.waitFor();
  assert.deepEqual(errors, []);
  assert.deepEqual([...missing], []);
  assert.deepEqual(unexpected, []);
  console.log(
    `PASS ${routes.size + 1} native routes, read-only guard, chat, knowledge, sales, logistics, trade, mobile, no external API requests`,
  );
} finally {
  await browser?.close();
  await new Promise((done) =>
    server ? server.httpServer.close(done) : done(),
  );
}
