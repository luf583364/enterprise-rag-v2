import { chromium } from "@playwright/test";
import { readFile } from "node:fs/promises";
import path from "node:path";

const APP_URL = process.env.LF_CHAT_APP_URL ?? "http://127.0.0.1:5174";
const API_URL = process.env.LF_CHAT_API_URL ?? "http://127.0.0.1:5104";
const SCREENSHOT_PATH =
  process.env.LF_CHAT_SCREENSHOT_PATH ??
  path.resolve(process.cwd(), "../../docs/reports/lf-chat-runtime-v1.png");

const envText = await readFile(path.resolve(process.cwd(), "../../.env"), "utf8");
const apiKey = envText.match(/^API_KEY=(.*)$/m)?.[1]?.trim();
if (!apiKey) throw new Error("API_KEY is missing from the repository .env");

const runId = Date.now().toString(36);
const username = `lf_ui_${runId}`;
const initialPassword = `LfUi-${runId}-Initial!`;
const finalPassword = `LfUi-${runId}-Verified!`;
const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });

const created = await context.request.post(`${API_URL}/api/admin/users`, {
  headers: { "X-API-Key": apiKey },
  data: {
    username,
    display_name: "LF 页面真实验收",
    password: initialPassword,
    role: "analyst",
  },
});
if (!created.ok()) throw new Error(`create user failed: ${created.status()}`);

const page = await context.newPage();
const browserErrors = [];
const chatResponses = [];
page.on("console", (message) => {
  if (message.type() === "error") browserErrors.push(message.text());
});
page.on("pageerror", (error) => browserErrors.push(error.message));
page.on("response", async (response) => {
  if (response.url().endsWith("/api/chat")) {
    try {
      chatResponses.push(await response.text());
    } catch (error) {
      chatResponses.push(`response unreadable: ${String(error)}`);
    }
  }
});
await page.goto(`${APP_URL}/login?redirect=/dialogue`, { waitUntil: "networkidle" });
await page.getByLabel("账号", { exact: true }).fill(username);
await page.getByLabel("密码", { exact: true }).fill(initialPassword);
await page.getByRole("button", { name: "进入工作台" }).click();
await page.waitForURL(/\/change-password$/, { timeout: 30_000 });
await page.getByLabel("当前密码").fill(initialPassword);
await page.getByLabel("新密码", { exact: true }).fill(finalPassword);
await page.getByLabel("确认新密码").fill(finalPassword);
await page.getByRole("button", { name: "保存并重新登录" }).click();
await page.waitForURL(/\/login\?passwordChanged=1$/, { timeout: 30_000 });
await page.getByLabel("账号", { exact: true }).fill(username);
await page.getByLabel("密码", { exact: true }).fill(finalPassword);
await page.getByRole("button", { name: "进入工作台" }).click();
await page.waitForURL(new RegExp(`${APP_URL.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}/?$`), {
  timeout: 30_000,
});
await page.goto(`${APP_URL}/dialogue`, { waitUntil: "networkidle" });
try {
  await page.getByLabel("输入对话问题").waitFor({ state: "visible", timeout: 30_000 });
} catch (error) {
  throw new Error(
    `dialogue composer unavailable at ${page.url()}: ${(await page.locator("body").innerText()).slice(0, 500)}`,
    { cause: error },
  );
}

const cases = [
  { question: "2025 年销售订单数是多少？", expected: "24378", chart: false },
  { question: "2025 年销售总额是多少？", expected: "14204779443.75", chart: false },
  { question: "按月展示 2025 年销售总额趋势。", expected: "14204779443.75", chart: true },
  { question: "2025 年实际应付金额是多少？", expected: "14204779443.75", chart: false },
  { question: "2025 年物流运单数是多少？", expected: "65522", chart: false },
  { question: "2025 年实际出库吨数是多少？", expected: "1890916.125", chart: false },
  { question: "按月展示 2025 年实际出库吨数趋势。", expected: "1890916.125", chart: true },
];

const evidence = [];
for (const item of cases) {
  const previous = await page.locator(".answer-view").count();
  const composer = page.getByLabel("输入对话问题");
  await composer.fill(item.question);
  await page.getByRole("button", { name: "发送消息" }).click();
  const answer = page.locator(".answer-view").nth(previous);
  try {
    await answer.waitFor({ state: "visible", timeout: 60_000 });
  } catch (error) {
    throw new Error(
      `answer view missing for ${item.question}; url=${page.url()}; errors=${JSON.stringify(browserErrors)}; sse=${JSON.stringify(chatResponses.slice(-1))}; body=${(await page.locator("body").innerText()).slice(-2000)}`,
      { cause: error },
    );
  }
  await answer.locator(".metric-block").waitFor({ state: "visible", timeout: 60_000 });
  await answer.locator(".metric-block strong", { hasText: item.expected }).first().waitFor({
    timeout: 60_000,
  });
  await answer.locator(".table-block").waitFor({ state: "visible" });
  await answer.locator(".narrative-block.is-limitation").waitFor({ state: "visible" });
  await answer.locator(".citation-block").waitFor({ state: "visible" });
  if (item.chart) await answer.locator(".chart-block canvas").waitFor({ state: "visible" });
  await page.getByRole("button", { name: "发送消息" }).waitFor({ state: "visible" });

  evidence.push({
    question: item.question,
    expected: item.expected,
    schemaVersion: await answer.evaluate((node) =>
      node.textContent?.includes("数据截止") ? "answer-view-model.v2" : "unknown",
    ),
    metric: await answer.locator(".metric-block strong").first().textContent(),
    tableRows: await answer.locator(".table-block tbody tr").count(),
    limitations: await answer.locator(".limitation-list li").count(),
    citations: await answer.locator(".citation-block li, .citation-block button").count(),
    chartCanvas: await answer.locator(".chart-block canvas").count(),
  });
}

await page.locator(".answer-view").last().scrollIntoViewIfNeeded();
await page.screenshot({ path: SCREENSHOT_PATH, fullPage: true });
const answerCountBeforeRefresh = await page.locator(".answer-view").count();
await page.reload({ waitUntil: "networkidle" });
await page.locator(".answer-view").last().waitFor({ state: "visible", timeout: 30_000 });
await page.locator(".metric-block strong", { hasText: "1890916.125" }).last().waitFor({
  timeout: 30_000,
});
const answerCountAfterRefresh = await page.locator(".answer-view").count();

console.log(
  JSON.stringify(
    {
      appUrl: APP_URL,
      apiUrl: API_URL,
      userRole: "analyst",
      cases: evidence,
      refreshRecovery: {
        answerCountBeforeRefresh,
        answerCountAfterRefresh,
        lastMetricRecovered: true,
      },
      screenshot: SCREENSHOT_PATH,
    },
    null,
    2,
  ),
);

await browser.close();
