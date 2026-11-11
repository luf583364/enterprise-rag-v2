// Read owned history and computed styles through normal login; never sends a chat/model request.
import assert from "node:assert/strict";
import { mkdirSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { chromium } from "../apps/web/node_modules/@playwright/test/index.mjs";

process.loadEnvFile(new URL("../.env", import.meta.url));
assert(process.env.SMOKE_USERNAME && process.env.SMOKE_PASSWORD, "Local smoke credentials required");
assert.equal(process.env.FF_V2_ANALYTICS_SUMMARY_EGRESS_V1, "false");
const origin = "http://127.0.0.1:5173";
const output = new URL("../logs/adaptive-analysis-browser/", import.meta.url);
mkdirSync(output, { recursive: true });
const browser = await chromium.launch({ headless: true, executablePath: "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe" });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1080 } });
  const errors = [];
  let chats = 0;
  page.on("pageerror", error => errors.push(error.message));
  page.on("request", request => { if (request.method() === "POST" && new URL(request.url()).pathname === "/api/chat") chats++; });
  await page.goto(origin + "/login?redirect=/dialogue");
  await page.getByPlaceholder("请输入账号").fill(process.env.SMOKE_USERNAME);
  await page.getByPlaceholder("请输入密码").fill(process.env.SMOKE_PASSWORD);
  await page.locator('form button[type="submit"]').click();
  await page.locator(".dialogue-page.agent-report").waitFor();
  const availability = await page.evaluate(async () => {
    const value = await (await import("/src/api/networkPolicy.ts")).fetchNetworkAvailability();
    return value?.methods.map(item => ({ method: item.answer_method, available: item.available,
      reason: item.reason_code, models: item.answer_model_options?.length ?? 0 }));
  });
  writeFileSync(new URL("availability.json", output), JSON.stringify(availability, null, 2));
  const sessions = await page.evaluate(async () => {
    const store = (await import("/src/stores/sessions.ts")).useSessionsStore();
    await store.ensureHydrated();
    return store.sessions.filter(item => item.type === "dialogue" && !item.id.endsWith("default"))
      .sort((a, b) => Number(/销售/.test(b.title)) - Number(/销售/.test(a.title))).slice(0, 12).map(item => item.id);
  });
  let selected;
  for (const id of sessions) {
    await page.evaluate(async value => {
      const s = (await import("/src/stores/sessions.ts")).useSessionsStore();
      const d = (await import("/src/stores/dialogue.ts")).useDialogueStore();
      s.selectSession(value, false); d.selectSession(value);
    }, id);
    try {
      await page.waitForFunction(async value => {
        const d = (await import("/src/stores/dialogue.ts")).useDialogueStore();
        return d.sessionId === value && d.messages.some(item => item.answerView?.schema_version === "answer-view-model.v2");
      }, id, { timeout: 2500 });
      await page.locator(".answer-view:not([data-resources-only])").first().waitFor();
      selected = id; break;
    }
    catch { /* Older conversations may contain text or V1 answers only. */ }
  }
  assert(selected, "An owned V2 historical answer is required");
  const results = [];
  for (const width of [1440, 1680, 1920]) {
    await page.setViewportSize({ width, height: 1080 });
    await page.waitForFunction(() => {
      const element = document.querySelector(".answer-view:not([data-resources-only])");
      return element?.isConnected && getComputedStyle(element).backgroundColor !== "" && element.getBoundingClientRect().width > 0;
    });
    const style = await page.locator(".answer-view:not([data-resources-only])").first().evaluate(element => {
      const css = getComputedStyle(element), rect = element.getBoundingClientRect();
      return { background: css.backgroundColor, border: css.borderTopWidth, radius: css.borderTopLeftRadius,
        padding: css.paddingTop, shadow: css.boxShadow, right: rect.right, viewport: innerWidth };
    });
    assert.equal(style.background, "rgba(0, 0, 0, 0)");
    assert.equal(style.border, "0px"); assert.equal(style.radius, "0px");
    assert.equal(style.padding, "0px"); assert.equal(style.shadow, "none");
    assert(style.right <= style.viewport + 1);
    results.push({ width, ...style });
    await page.screenshot({ path: fileURLToPath(new URL(`history-${width}.png`, output)), fullPage: true });
  }
  assert.equal(chats, 0); assert.deepEqual(errors, []);
  writeFileSync(new URL("checks.json", output), JSON.stringify({ scope: "real authenticated owned history; no chat or model request", selected, chats, errors, results }, null, 2));
  console.log(JSON.stringify({ passed: true, widths: results.map(item => item.width), chats, errors }));
} finally { await browser.close(); }
