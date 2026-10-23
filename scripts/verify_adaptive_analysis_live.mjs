// Explicit live acceptance. Uses normal login/session APIs and preserves all created evidence.
import assert from "node:assert/strict";
import { mkdirSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { chromium } from "../apps/web/node_modules/@playwright/test/index.mjs";

process.loadEnvFile(new URL("../.env", import.meta.url));
assert(process.env.SMOKE_USERNAME && process.env.SMOKE_PASSWORD);
assert.equal(process.env.FF_V2_ANALYTICS_SUMMARY_EGRESS_V1, "false");
const output = new URL("../logs/adaptive-analysis-live/", import.meta.url);
mkdirSync(output, { recursive: true });
const browser = await chromium.launch({ headless: true, executablePath: "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe" });
const results = [];
try {
  const page = await browser.newPage({ viewport: { width: 1680, height: 1080 } });
  await page.goto("http://127.0.0.1:5173/login?redirect=/dialogue");
  await page.getByPlaceholder("请输入账号").fill(process.env.SMOKE_USERNAME);
  await page.getByPlaceholder("请输入密码").fill(process.env.SMOKE_PASSWORD);
  await page.locator('form button[type="submit"]').click();
  await page.locator(".dialogue-page.agent-report").waitFor();
  await page.evaluate(() => {
    const original = window.fetch;
    window.fetch = async (...args) => {
      const response = await original(...args);
      if (!String(args[0]).endsWith("/api/chat") || !response.body || !response.headers.get("content-type")?.includes("text/event-stream")) return response;
      const [ui, probe] = response.body.tee();
      const wire = window.adaptiveWire = { chunks: 0, events: [], done: false };
      void (async () => {
        const reader = probe.getReader(), decoder = new TextDecoder();
        let buffer = "";
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          wire.chunks++; buffer += decoder.decode(value, { stream: true });
          let end;
          while ((end = buffer.indexOf("\n\n")) >= 0) {
            const frame = buffer.slice(0, end); buffer = buffer.slice(end + 2);
            const type = frame.match(/^event: ?([^\r\n]+)/m)?.[1];
            if (type) wire.events.push(type);
          }
        }
        wire.done = true;
      })();
      return new Response(ui, { status: response.status, statusText: response.statusText, headers: response.headers });
    };
  });
  for (const [name, query] of [
    ["direct", "2025年销售总额是多少？请只要总额，用一句话回答。"],
    ["overview", "帮我分析一下2025年全年的销售额情况。"],
    ["comparison", "对比2025年上半年和下半年的销售额。"],
  ]) {
    const sessionId = await page.evaluate(async () => {
      const s = (await import("/src/stores/sessions.ts")).useSessionsStore();
      const d = (await import("/src/stores/dialogue.ts")).useDialogueStore();
      await s.ensureHydrated();
      const availability = await (await import("/src/api/networkPolicy.ts")).fetchNetworkAvailability();
      const method = availability.methods.find(item => item.answer_method === "cloud" && item.available);
      if (!method) throw new Error("Normally authorized cloud answer method is unavailable");
      const model = method.answer_model_options?.find(item => item.is_default) ?? method.answer_model_options?.[0];
      const session = await s.createNetworkSession({ contract_version: "network-policy.v1", answer_method: "cloud",
        answer_model_entry_id: model?.model_entry_id, expected_availability_revision: availability.availability_revision });
      s.selectSession(session.id, false); d.selectSession(session.id); await d.loadNetworkAvailability();
      return session.id;
    });
    await page.waitForFunction(async id => {
      const d = (await import("/src/stores/dialogue.ts")).useDialogueStore();
      return d.sessionId === id && !d.messages.length && d.networkState === "ready" && !d.networkBlocked && !d.inputLocked;
    }, sessionId);
    const composer = page.getByRole("combobox", { name: "输入对话问题" });
    await page.evaluate(() => { window.adaptiveWire = null; });
    await composer.fill(query); await composer.press("Enter");
    await page.waitForFunction(() => window.adaptiveWire?.done, undefined, { timeout: 180000 });
    await page.waitForFunction(async () => {
      const d = (await import("/src/stores/dialogue.ts")).useDialogueStore();
      return d.messages.some(item => item.role === "assistant" && item.status !== "streaming") && !d.isStreaming;
    }, undefined, { timeout: 30000 });
    const result = await page.evaluate(async () => {
      const d = (await import("/src/stores/dialogue.ts")).useDialogueStore();
      const message = d.messages.filter(item => item.role === "assistant").at(-1);
      return { sessionId: d.sessionId, status: message?.status, requestId: message?.traceSnapshot?.requestId,
        error: message?.business?.diagnostics?.error_code, view: message?.answerView, wire: window.adaptiveWire };
    });
    results.push({ name, ...result });
    writeFileSync(new URL("results.json", output), JSON.stringify(results, null, 2));
    console.log(JSON.stringify({ name, sessionId, status: result.status, error: result.error,
      schema: result.view?.schema_version, blocks: result.view?.blocks.map(item => item.kind), events: result.wire.events.length }));
    await page.screenshot({ path: fileURLToPath(new URL(`${name}.png`, output)), fullPage: true });
    assert.equal(result.view?.schema_version, "answer-view-model.v2", `${name} did not produce a verified view`);
    assert(result.wire.events.includes("delivery_chunk"));
    assert.equal(result.wire.events.filter(item => item === "answer_view").length, 1);
    assert.equal(result.wire.events.at(-1), "done");
    if (name === "direct") assert(!result.view.blocks.some(item => item.kind === "chart"));
    else assert(result.view.blocks.some(item => item.kind === "key_findings"));
  }
} finally { await browser.close(); }
