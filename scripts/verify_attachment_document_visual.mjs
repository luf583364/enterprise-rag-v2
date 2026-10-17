/** Real delivery components; synthetic data, isolated browser, no business API access.
 * Run: node scripts/verify_attachment_document_visual.mjs
 * Uses installed web dependencies and Chromium/Chrome. Never installs a browser.
 */
import assert from "node:assert/strict";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { chromium } from "../apps/web/node_modules/@playwright/test/index.mjs";
import { createServer } from "../apps/web/node_modules/vite/dist/node/index.js";

const root = fileURLToPath(new URL("../", import.meta.url));
// Optional local, synthetic AnswerView produced by the real Analysis/Delivery code.
const fixturePath = process.argv[2];
const onlineReplay = process.argv[3] === "--online-replay";
const output = fixturePath ? path.join(path.dirname(fixturePath), onlineReplay ? "visual-online" : "visual")
  : path.join(root, "logs", "attachment-document-visual");
const moduleId = "\0attachment-document-visual-entry";
const evidenceId = "synthetic-evidence";
const citationId = "synthetic-citation";
const binding = {
  claim_ids: [], data_view_ids: [], comparison_matrix_ids: [],
  calculation_ids: [], limitation_ids: [], evidence_ids: [evidenceId],
};
const block = (id, kind, label, order) => ({
  block_id: id, kind, label, order, binding,
  citation_ids: [citationId], visibility: "primary",
});
const item = (id, text, statement_kind = "fact") => ({
  finding_id: id, claim_id: "claim-" + id, text, statement_kind,
  evidence_ids: [evidenceId], citation_ids: [citationId],
});
const documentTable = (id, label, order, rows) => ({
  ...block(id, "data_table", label, order),
  binding: { ...binding, claim_ids: [`claim-${id}`] },
  data_view_id: `view-${id}`,
  columns: [
    { column_id: "category", label: "category", value_type: "string", width_hint: "normal" },
    { column_id: "requirement", label: "requirement", value_type: "string", width_hint: "wide" },
  ],
  rows: rows.map((values, index) => ({ row_id: `row-${index}`, cells: values.map((value, column) => ({
    column_id: column === 0 ? "category" : "requirement", value, status: "supported", citation_ids: [citationId],
  })) })),
  row_count: rows.length, preview_row_count: rows.length,
  overflow: "horizontal_scroll", wrap_cells: true, sticky_header: true,
});
const fixture = fixturePath ? JSON.parse(readFileSync(fixturePath, "utf8")) : {
  schema_version: "answer-view-model.v1", view_model_id: "synthetic-view",
  delivery_plan_ref: { artifact_id: "synthetic-plan", revision: 1, artifact_hash: "a".repeat(64) },
  request_id: "synthetic-request", trace_id: "synthetic-trace", status: "ready",
  locale: "zh-CN", timezone: "Asia/Shanghai", data_as_of: null,
  blocks: [
    { ...block("conclusion", "summary", "结论", 0), headline: null,
      body: "**明确交接记录与归还安排。** 文件说明设备领取、检查、延期与归还的记录要求，办理借用时应确保设备信息与交接记录对应。" },
    { ...block("findings", "key_findings", "核心发现", 1), items: [
      item("one", "领取登记：借用设备前登记型号、领取日期与预计归还时间；记录应与实际领取设备一致。"),
      item("two", "设备检查：领取与归还时检查设备外观和配件，发现异常应记录具体情况，避免只填写笼统结论。"),
      item("three", "归还安排：使用结束后及时归还。需要延期时，先确认新的归还日期，并更新对应登记记录。"),
      item("four", "**记录追溯**：交接记录应保留原设备编号；不得用另一设备的记录代替本次交接信息。"),
    ] },
    documentTable("short-table", "不同借用情形的办理要求", 2, [
      ["临时借用", "登记设备编号与预计归还日期"],
      ["长期借用（超过一个自然月）", "补充使用计划，并由负责人确认"],
      ["跨部门借用（涉及多个项目组）", "明确交接人和负责部门"],
      ["延期借用（原借用期限已届满）", "更新归还安排并保留原记录"],
    ]),
    documentTable("long-table", "交接材料与提交要求", 3, [
      ["设备领取、归还", "办理设备交接时，提交完整的设备清单（包括型号、编号、配件及外观情况），由交接双方逐项核对后签字确认，并将原始记录交至设备管理部门留存。"],
      ["延期", "说明延期原因，并补充预计归还时间。\n保留原借用单编号，方便核对同一设备的完整借用记录。"],
      ["异常情况", "记录发现日期、具体情况和相关说明；保留原始记录，不以其他设备的材料代替。"],
    ]),
    { ...block("actions", "key_findings", "行动建议", 4), items: [
      item("action-1", "领取前：检查设备与配件，并确认交接登记信息完整。", "recommendation"),
      item("action-2", "需要延期时：及时确认新日期，在设备借用登记中更新归还安排。", "recommendation"),
    ] },
    { ...block("citations", "citations", "引用来源", 6), display: "capsules" },
  ],
  citations: [{ schema_version: "citation-item.v2", citation_id: citationId,
    evidence_id: evidenceId, source_type: "temporary_attachment",
    file_name: "合成验收样例_设备借用与归还流程_仅用于视觉测试_不包含真实业务数据.png",
    page: 1, preview_text: "合成引用：领取设备时填写登记记录，归还时核对设备与配件。" }],
  artifacts: [], capabilities: [], reason_codes: [],
  created_at: "2026-09-05T04:00:00Z", content_hash: "b".repeat(64),
};
const limitation = {
  ...block("limitations", "limitations", "限制说明", 5),
  items: [{ limitation_id: "synthetic-limitation", severity: "warning",
    code: "ATTACHMENT_CHUNKS_UNPROCESSED", message: "ATTACHMENT_CHUNKS_UNPROCESSED" }],
};
const entry = [
  "import { createApp, h, reactive } from 'vue';",
  "import { createPinia } from 'pinia';",
  "import Renderer from '/src/components/delivery/AnswerViewRenderer.vue';",
  "import '/src/styles/tokens.css';",
  "const original = " + JSON.stringify(fixture) + ";",
  "const state = reactive({ viewModel: original, state: 'ready' });",
  "window.setVisualState = (mode) => {",
  "  const next = structuredClone(original);",
  "  if (mode === 'partial') { next.status = 'partial';",
  "    next.blocks.splice(next.blocks.findIndex((block) => block.kind === 'citations'), 0, " + JSON.stringify(limitation) + ");",
  "    next.blocks.forEach((block, order) => { block.order = order; }); }",
  "  state.viewModel = mode === 'empty' ? null : next;",
  "  state.state = ['empty', 'loading', 'error'].includes(mode) ? mode : 'ready';",
  "};",
  "createApp({ render: () => h(Renderer, state) }).use(createPinia()).mount('#fixture');",
].join("\n");
const html = [
  '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">',
  '<meta name="viewport" content="width=device-width,initial-scale=1">',
  "<title>附件报告视觉验收（合成数据）</title><style>",
  "body { background: var(--app-canvas) !important; }",
  "main { width: min(780px, calc(100% - 48px)); margin: 32px auto; }",
  ".fixture-note { color: var(--c-text-sub); font-size: 12px; margin: 0 0 12px; }",
  "article { padding: 28px; background: var(--c-surface); border-radius: var(--r-lg);",
  "box-shadow: var(--panel-shadow); min-width: 0; }",
  "@media(max-width: 720px) { main { width: calc(100% - 24px); margin: 16px auto; }",
  "article { padding: 16px; } }",
  "</style></head><body><main>",
  '<p class="fixture-note">' + (onlineReplay
    ? '《考勤4.png》授权在线复验结果 · 隔离渲染 · 引用为复验元数据'
    : '组件视觉验收 · 合成数据 · 不连接业务接口') + '</p>',
  '<article id="fixture"></article></main>',
  '<script type="module" src="/__attachment-document-visual-entry.js"></script>',
  "</body></html>",
].join("\n");
const server = await createServer({
  root: path.join(root, "apps/web"), configFile: path.join(root, "apps/web/vite.config.ts"),
  logLevel: "error", server: { host: "127.0.0.1", port: 0, open: false },
  plugins: [{ name: "synthetic-attachment-document-visual",
    resolveId(id) { return id === "/__attachment-document-visual-entry.js" ? moduleId : null; },
    load(id) { return id === moduleId ? entry : null; },
    configureServer(viteServer) {
      viteServer.middlewares.use("/__attachment-document-visual", (_req, res) => {
        res.setHeader("Content-Type", "text/html; charset=utf-8");
        res.end(html);
      });
    },
  }],
});
let browser;
try {
  await server.listen();
  const port = server.httpServer.address().port;
  const installedChrome = "C:/Program Files/Google/Chrome/Application/chrome.exe";
  const executablePath = existsSync(chromium.executablePath()) ? chromium.executablePath()
    : existsSync(installedChrome) ? installedChrome : undefined;
  browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
  const context = await browser.newContext({ reducedMotion: "reduce" });
  const requests = [];
  await context.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (url.hostname !== "127.0.0.1" || url.port !== String(port) || url.pathname.startsWith("/api/")) {
      requests.push(url.origin + url.pathname);
      return route.abort();
    }
    return route.continue();
  });
  const page = await context.newPage();
  const cdp = await context.newCDPSession(page);
  await cdp.send("DOM.enable");
  await cdp.send("CSS.enable");
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  mkdirSync(output, { recursive: true });
  const results = [];
  for (const width of (onlineReplay ? [1440, 390] : [1440, 1680, 1920, 390])) {
    await page.setViewportSize({ width, height: 1000 });
    await page.goto("http://127.0.0.1:" + port + "/__attachment-document-visual", { waitUntil: "networkidle" });
    await page.getByRole("region", { name: "附件分析报告" }).waitFor();
    await page.evaluate(() => document.fonts.ready);
    for (const mode of (onlineReplay ? ["ready"] : ["ready", "partial"])) {
      await page.evaluate((next) => window.setVisualState(next), mode);
      await page.waitForTimeout(80);
      const metrics = await page.evaluate(() => ({
        width: window.innerWidth, documentWidth: document.documentElement.scrollWidth,
        headings: [...document.querySelectorAll("h2")].map((el) => el.textContent),
        hasDashboardBadges: /已验证交付|结构化分析|分析要点/.test(document.body.innerText),
        fontFamily: getComputedStyle(document.body).fontFamily,
        bodyFontSize: getComputedStyle(document.body).fontSize,
        bodyColor: getComputedStyle(document.body).color,
        emphasizedText: [...document.querySelectorAll(".finding-list strong")].map((el) => el.textContent),
        clipped: [...document.querySelectorAll(".answer-view p, .answer-view h2, .citation-capsules button")]
          .filter((el) => el.scrollWidth > el.clientWidth + 1).map((el) => el.textContent),
      }));
      assert.equal(metrics.documentWidth, width, "No page horizontal overflow");
      assert.deepEqual(metrics.clipped, [], "No clipped text");
      assert.equal(metrics.hasDashboardBadges, false, "No dashboard labels");
      assert.match(metrics.fontFamily, /Microsoft YaHei/, "Uses the same global tokens/reset as main.ts");
      assert.equal(metrics.bodyFontSize, "14px", "Global body font reset applies");
      assert.equal(metrics.bodyColor, "rgb(36, 38, 33)", "Global text color applies");
      if (fixturePath) {
        assert.deepEqual(metrics.headings.slice(0, 4), ["结论", "文件概览", "核心发现", "行动建议"]);
        const findings = fixture.blocks.find((block) => block.label === "核心发现");
        const firstText = findings.items[0].text;
        const typedTables = fixture.blocks.filter((block) => block.kind === "data_table");
        if (!onlineReplay && !typedTables.length) assert.ok(firstText.length > 160, "Exercises the former detail limit");
        const renderedFinding = await page.locator(".finding-list li").first().innerText();
        for (const line of firstText.split("\n").map((line) => line.trim().replace(/^[-*+] |^\d+[.)] /, "")).filter(Boolean)) {
          assert.ok(renderedFinding.includes(line), "Retains every finding line after formatting");
        }
        for (const table of typedTables) {
          const renderedTable = page.locator(".table-block").filter({ hasText: table.label });
          await renderedTable.waitFor();
          if (table.columns.length <= 3 && width >= 720) {
            assert.ok(await renderedTable.locator(".result-table__scroll").evaluate((el) => el.scrollWidth <= el.clientWidth + 1), "Document table fits its container with wrapped cells");
          }
          for (const column of table.columns) assert.ok((await renderedTable.innerText()).includes(({ category: "类别", requirement: "要求" })[column.label] ?? column.label));
          for (const row of table.rows) for (const cell of row.cells) {
            if (cell.status === "supported") assert.ok((await renderedTable.innerText()).includes(String(cell.formatted_value ?? cell.value)));
          }
        }
        assert.equal(await page.locator(".finding-list .finding-copy").first().evaluate((el) => getComputedStyle(el).whiteSpace), "pre-wrap");
      } else {
        assert.ok(metrics.emphasizedText.includes("领取登记："), "Plain strategy output retains topic emphasis");
        assert.ok(metrics.emphasizedText.includes("记录追溯"), "Historical explicit Markdown emphasis is retained");
      }
      for (const table of await page.locator(".result-table--document").all()) {
        assert.equal(await table.locator(".result-table__head").count(), 0, "No redundant table heading");
        const geometry = await table.evaluate((el) => {
          const scroll = el.querySelector(".result-table__scroll");
          const cells = [...el.querySelectorAll("tbody td")];
          const headers = el.querySelectorAll("thead th");
          return {
            fits: scroll.scrollWidth <= scroll.clientWidth + 1,
            clippedCells: cells.filter((cell) => cell.scrollWidth > cell.clientWidth + 1).length,
            firstColumnRatio: headers[0].getBoundingClientRect().width / el.querySelector("table").getBoundingClientRect().width,
          };
        });
        assert.equal(geometry.clippedCells, 0, "Every cell retains its complete text");
        if (width >= 720) assert.equal(geometry.fits, true, "Desktop document tables fit the message");
        assert.ok(geometry.firstColumnRatio >= 0.30, "Long categories receive enough width");
        const scroll = table.locator(".result-table__scroll");
        await page.keyboard.press("Tab");
        await scroll.focus();
        assert.equal(await scroll.evaluate((el) => getComputedStyle(el).outlineStyle !== "none"), true);
        if (width < 720) {
          await page.keyboard.press("End");
          await scroll.evaluate((el) => { el.scrollLeft = el.scrollWidth; });
          assert.ok(await scroll.evaluate((el) => el.scrollLeft > 0), "Narrow tables scroll inside the message");
          await scroll.evaluate((el) => { el.scrollLeft = 0; });
        }
      }
      const documentNode = await cdp.send("DOM.getDocument");
      const summaryNode = await cdp.send("DOM.querySelector", {
        nodeId: documentNode.root.nodeId, selector: ".summary-copy",
      });
      const platformFonts = (await cdp.send("CSS.getPlatformFontsForNode", {
        nodeId: summaryNode.nodeId,
      })).fonts;
      if (mode === "partial") {
        await page.getByText("部分交付", { exact: true }).waitFor();
        await page.locator(".limitation-details summary").click();
        await page.getByText("附件仍有未完成处理的内容，本次结果只覆盖已成功读取的部分。").waitFor();
      }
      const citation = page.locator(".citation-capsules button").first();
      assert.ok((await citation.getAttribute("title")).includes(fixture.citations[0].preview_text));
      await page.keyboard.press("Tab");
      await citation.focus();
      assert.equal(await citation.evaluate((el) => el === document.activeElement), true);
      const citationHasVisibleFocus = await citation.evaluate((el) => {
        const style = getComputedStyle(el);
        return style.outlineStyle !== "none" && parseFloat(style.outlineWidth) > 0;
      });
      assert.equal(citationHasVisibleFocus, true, "Citation keyboard focus must be visible");
      await page.locator("h2").first().click();
      const screenshot = path.join(output, mode + "-" + width + ".png");
      await page.screenshot({ path: screenshot, fullPage: true });
      results.push({ mode, ...metrics, platformFonts, citationHasVisibleFocus, screenshot });
    }
  }
  for (const state of ["loading", "empty", "error"]) {
    await page.evaluate((next) => window.setVisualState(next), state);
    await page.waitForTimeout(80);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  }
  assert.deepEqual(requests, [], "Fixture must not access APIs or remote resources");
  assert.deepEqual(errors, [], "No browser runtime errors");
  const report = { results, errors, blockedRequests: requests, limitations: [
    onlineReplay ? "Authorized online model output; isolated Evidence metadata and local projection, not a live chat record."
      : "Synthetic component fixture, not the logged-in application shell.",
    "Citation capsule exposes the existing native title tooltip; no click handler exists.",
    onlineReplay ? "No new upload, live app request, print or export verification."
      : "No real upload/model output, print, or export verification.",
  ] };
  writeFileSync(path.join(output, "results.json"), JSON.stringify(report, null, 2));
  console.log(JSON.stringify(report, null, 2));
} finally {
  await browser?.close();
  await server.close();
}
