import { expect, test, type Page } from "@playwright/test";

const rule = (ruleId = "sales_amount_total") => ({
  rule_id: ruleId, source_id: "synthetic-lf", source_version: "lf-2024-2025.synthetic-v1", data_as_of: "2025-12-31T23:59:59+08:00",
  display_name: ruleId === "sales_amount_total" ? "销售总额" : "销售订单数", metric_id: ruleId,
  rule_version: "1", definition_hash: "a".repeat(64), enabled: true, ready: true, source_ready: true, revision: 4, can_execute: true, reason_code: "allowed",
});
const binding = { claim_ids: [], data_view_ids: [], comparison_matrix_ids: [], calculation_ids: [], limitation_ids: [], evidence_ids: [] };
function answerView() {
  const base = { binding, citation_ids: [], visibility: "primary" };
  return {
    schema_version: "answer-view-model.v2", view_model_id: "synthetic-lf", revision: 1,
    delivery_plan_ref: { schema_version: "versioned-artifact-ref.v1", artifact_id: "synthetic-plan", artifact_schema_version: "delivery-plan.v2", revision: 1, artifact_hash: "b".repeat(64) },
    request_id: "synthetic-query", trace_id: "synthetic-trace", status: "partial", locale: "zh-CN", timezone: "Asia/Shanghai",
    data_as_of: "2025-12-31T23:59:59+08:00", citations: [], artifacts: [], capabilities: [], reason_codes: [], created_at: "2026-10-19T12:00:00+08:00", content_hash: "c".repeat(64),
    blocks: [
      { ...base, block_id: "metrics", kind: "metric_grid", order: 1, label: "销售指标", items: [{ metric_id: "sales_amount_total", label: "销售总额", value_type: "decimal", value: "9007199254740993.0100", formatted_value: "9007199254740993.0100", unit: null, trend: "unknown", evidence_ids: [] }] },
      { ...base, block_id: "table", kind: "data_table", order: 3, label: "月度销售数据", data_view_id: "synthetic-data", columns: [{ column_id: "month", label: "月份", value_type: "string", width_hint: "compact" }, { column_id: "amount", label: "销售总额", value_type: "decimal", width_hint: "normal" }], rows: [{ row_id: "2025-01", cells: [{ column_id: "month", value_type: "string", value: "2025-01", formatted_value: "2025-01", status: "supported", citation_ids: [] }, { column_id: "amount", value_type: "decimal", value: "9007199254740993.0100", formatted_value: "9007199254740993.0100", status: "supported", citation_ids: [] }] }], row_count: 1, preview_row_count: 1, overflow: "horizontal_scroll", wrap_cells: true, sticky_header: true },
      { ...base, block_id: "chart", kind: "chart", order: 2, label: "月度销售趋势", chart_type: "line", title: "月度销售趋势", unit: null, categories: ["2025-01"], series: [{ series_id: "amount", label: "销售总额", value_type: "decimal", values: ["9007199254740993.0100"], data_view_id: "synthetic-data", evidence_ids: [] }], accessible_summary: "月度销售趋势，精确值见数据表。", accessible_table_block_id: "table" },
      { ...base, block_id: "limits", kind: "limitations", order: 4, label: "数据限制", items: [{ limitation_id: "unit", code: "SOURCE_CURRENCY_UNCONFIRMED", message: "金额单位尚未确认。", severity: "warning" }] },
    ],
  };
}
function summaryAnswerView() {
  const view = answerView();
  const values = ["1418332346", "914421936", "994068490", "967212548.25", "1239708177", "1133068677.5", "1585355492.25", "1330971801.5", "1431684817", "921304711", "1110489140", "1158161307.25"];
  const months = values.map((_, index) => `2025-${String(index + 1).padStart(2, "0")}`);
  const metrics = [
    ["sales_amount_total", "metric.sales_amount_total", "14204779443.75", null],
    ["monthly_summary.mean", "月均", "1183731620.3125", null],
    ["monthly_summary.half_change", "期间变化 · 后 6 个月较前 6 个月", "13.0670", "percent"],
    ["monthly_summary.peak", "最高月份 · 2025-07", values[6], null],
    ["monthly_summary.low", "最低月份 · 2025-02", values[1], null],
    ["monthly_summary.latest", "末月 · 2025-12", values[11], null],
    ["monthly_summary.latest_change", "末月环比 · 2025-12 较 2025-11", "4.2929", "percent"],
    ["monthly_summary.peak_vs_mean", "最高月较月均", "33.9286", "percent"],
    ["monthly_summary.low_vs_mean", "最低月较月均", "-22.7509", "percent"],
    ["monthly_summary.peak_share", "最高月占期间合计", "11.1607", "percent"],
    ["monthly_summary.largest_decline.2025-10", "最大月度回落 · 2025-10 较 2025-09", "-35.6489", "percent"],
    ["monthly_summary.quarter.2025-Q1", "季度合计 · 2025-Q1", "3326822772", null],
    ["monthly_summary.quarter.2025-Q2", "季度合计 · 2025-Q2", "3339989402.75", null],
    ["monthly_summary.quarter.2025-Q3", "季度合计 · 2025-Q3", "4348012110.75", null],
    ["monthly_summary.quarter.2025-Q4", "季度合计 · 2025-Q4", "3189955158.25", null],
    ["monthly_summary.quarter_change.2025-Q4", "季度变化 · 2025-Q4 较上个完整季度", "-26.6342", "percent"],
  ] as const;
  const grid = view.blocks.find(block => block.kind === "metric_grid")!;
  grid.items = metrics.map(([metric_id, label, value, unit]) => ({ metric_id, label, value, unit: unit ?? "CNY", value_type: "decimal", formatted_value: unit === "percent" ? `${Number(value).toFixed(2)}%` : `${value} CNY`, trend: "unknown", evidence_ids: [] }));
  const table = view.blocks.find(block => block.kind === "data_table")!;
  table.rows = values.map((value, index) => ({ ...table.rows![0], row_id: months[index], cells: [{ ...table.rows![0].cells[0], value: months[index], formatted_value: months[index] }, { ...table.rows![0].cells[1], value, formatted_value: value }] }));
  table.row_count = table.preview_row_count = 12;
  const chart = view.blocks.find(block => block.kind === "chart")!;
  chart.categories = months; chart.series![0].values = values; chart.unit = "CNY";
  return view;
}
async function authenticate(page: Page, capabilities = ["business.analytics.execute"]): Promise<void> {
  await page.addInitScript(() => localStorage.setItem("enterprise-rag-v2:session-present", "1"));
  // All API responses are synthetic; no real identity or business rows are obtained.
  await page.route("**/*", async route => {
    const path = new URL(route.request().url()).pathname;
    if (!path.startsWith("/api/")) return route.fallback();
    if (path === "/api/auth/me") await route.fulfill({ json: { user_id: "synthetic-user", username: "tester", role: "admin", status: "ACTIVE", must_change_password: false } });
    else if (path === "/api/auth/me/access-context") await route.fulfill({ json: { user_id: "synthetic-user", status: "ACTIVE", capabilities, authorization_revision: 1, roles: ["admin"] } });
    else if (path === "/api/auth/me/preferences") await route.fulfill({ json: { default_kb_id: null, page_size: 20, streaming_output: true } });
    else if (path === "/api/report-notifications") await route.fulfill({ json: { items: [], unread_count: 0 } });
    else await route.fulfill({ status: 404, json: { detail: "SIMULATED_API_UNAVAILABLE" } });
  });
}

async function chooseMonth(page: Page, label: "开始月份" | "结束月份（含当月）", year: number, month: number): Promise<void> {
  await page.getByRole("button", { name: label === "开始月份" ? /^开始月份，/ : /^结束月份（含当月），/ }).click();
  const calendar = page.getByRole("dialog", { name: `${label} · 选择月份`, exact: true });
  const current = parseInt(await calendar.locator(".date-picker__year-navigation strong").innerText(), 10);
  for (let step = 0; step < Math.abs(year - current); step++) {
    await calendar.getByRole("button", { name: year < current ? "上一年" : "下一年", exact: true }).click();
  }
  await calendar.getByRole("button", { name: `${year}年${month}月`, exact: true }).click();
  await calendar.getByRole("button", { name: "确定", exact: true }).click();
}

test("sales BI month picker follows the theme, supports keyboard cancellation and preserves query bounds", async ({ page }, testInfo) => {
  await authenticate(page);
  await page.route("**/api/data/query-rules", route => route.fulfill({ json: [rule()] }));
  let queries = 0;
  await page.route("**/api/data/sales/query", route => {
    queries++;
    const input = route.request().postDataJSON();
    return route.fulfill({ json: { ...input, schema_version: "sales-data-result.v1", source_id: "synthetic-lf", request_id: "synthetic-query", trace_id: "synthetic-trace", answer_view: answerView() } });
  });
  await page.goto("/sales-bi");
  await expect(page.getByRole("status")).toContainText("点击“查询数据”");
  expect(queries).toBe(0);
  await page.getByRole("button", { name: "查询数据", exact: true }).click();
  await expect(page.getByLabel("销售数据结果")).toBeVisible();
  const trigger = page.getByRole("button", { name: /^开始月份，/ });
  const calendar = page.getByRole("dialog", { name: "开始月份 · 选择月份", exact: true });
  for (const width of [1440, 1920, 3840]) {
    await page.setViewportSize({ width, height: 1080 });
    await trigger.focus(); await trigger.press("ArrowDown");
    await expect(calendar.getByRole("button", { name: "2025年1月", exact: true })).toBeFocused();
    await expect(calendar.getByRole("button", { name: "下一年", exact: true })).toBeDisabled();
    const bounds = (await calendar.boundingBox())!;
    expect(bounds.x).toBeGreaterThanOrEqual(12);
    expect(bounds.x + bounds.width).toBeLessThanOrEqual(width - 12);
    await page.screenshot({ path: testInfo.outputPath(`month-picker-${width}.png`) });
    if (width === 1920) {
      const chosen = calendar.getByRole("button", { name: "2025年1月", exact: true });
      const original = await chosen.evaluate(element => getComputedStyle(element).backgroundColor);
      await page.evaluate(() => { document.documentElement.dataset.colorTheme = "violet"; });
      await expect.poll(() => chosen.evaluate(element => getComputedStyle(element).backgroundColor)).not.toBe(original);
      await page.screenshot({ path: testInfo.outputPath("month-picker-violet-1920.png") });
      await page.evaluate(() => { document.documentElement.dataset.colorTheme = "original"; });
    }
    await page.keyboard.press("ArrowRight"); await page.keyboard.press("Enter");
    await expect(calendar.getByRole("button", { name: "2025年2月", exact: true })).toHaveAttribute("aria-pressed", "true");
    await page.keyboard.press("Escape");
    await expect(calendar).toBeHidden(); await expect(trigger).toBeFocused();
    await expect(trigger).toContainText("2025 年 01 月");
    await expect(page.getByLabel("销售数据结果")).toBeVisible();
  }
  await trigger.click(); await calendar.getByRole("button", { name: "上一年", exact: true }).click();
  await expect(calendar.getByRole("button", { name: "上一年", exact: true })).toBeDisabled();
  await calendar.getByRole("button", { name: "2024年2月", exact: true }).click();
  await calendar.getByRole("button", { name: "确定", exact: true }).click();
  await expect(trigger).toContainText("2024 年 02 月");
  await expect(page.getByLabel("销售数据结果")).toHaveCount(0);
  expect(queries).toBe(1);
  await trigger.click(); await calendar.getByRole("button", { name: "清空", exact: true }).click();
  await expect(page.getByRole("button", { name: "查询数据", exact: true })).toBeDisabled();
  await expect(page.getByRole("alert")).toContainText("有效月份范围");
});

test("sales BI redirects anonymous users to the existing login", async ({ page }) => {
  await page.route("**/*", route => new URL(route.request().url()).pathname.startsWith("/api/")
    ? route.fulfill({ status: 401, json: {} }) : route.fallback());
  await page.goto("/sales-bi");
  await expect(page).toHaveURL(url => url.pathname === "/login" && url.searchParams.get("redirect") === "/sales-bi");
});

test("empty and unready sales catalogs show explicit states without report requests", async ({ page }) => {
  await authenticate(page);
  const queries: string[] = []; page.on("request", request => { if (request.url().includes("/api/data/sales/query") || request.url().includes("/api/reports/")) queries.push(request.url()); });
  await page.route("**/api/data/query-rules", route => route.fulfill({ json: [] }));
  await page.goto("/");
  const salesLink = page.getByRole("link", { name: "销售 BI", exact: true });
  await expect(salesLink).toHaveAttribute("href", "/sales-bi");
  await salesLink.click();
  await expect(page).toHaveURL(/\/sales-bi$/);
  await expect(page.getByRole("heading", { name: "销售分析" })).toBeVisible();
  await expect(page.getByRole("status")).toContainText("暂无获准的销售查询规则");
  await page.route("**/api/data/query-rules", route => route.fulfill({ json: [{ ...rule(), can_execute: false, ready: false }] }));
  await page.getByRole("button", { name: "刷新规则列表" }).click();
  await expect(page.getByRole("status")).toContainText("销售规则暂未就绪");
  expect(queries).toEqual([]); await expect(page.locator("iframe")).toHaveCount(0);
});

test("a role label without analytics capability cannot request sales data", async ({ page }) => {
  await authenticate(page, ["report.read"]);
  const requests: string[] = []; page.on("request", request => { if (request.url().includes("/api/data/")) requests.push(request.url()); });
  await page.goto("/sales-bi"); await expect(page).toHaveURL(/127\.0\.0\.1:5173\/$/); expect(requests).toEqual([]);
  await expect(page.getByRole("link", { name: "销售 BI", exact: true })).toHaveCount(0);
});

test("sales BI renders verified metrics, trends and a table; changed filters clear old data", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 1000 }); await authenticate(page);
  await page.route("**/api/data/query-rules", route => route.fulfill({ json: [rule(), rule("sales_order_count")] }));
  const inputs: Record<string, string>[] = []; let fail = false;
  await page.route("**/api/data/sales/query", async route => {
    const input = route.request().postDataJSON() as Record<string, string>; inputs.push(input);
    if (fail) return route.fulfill({ status: 403, json: { detail: "拒绝授权" } });
    return route.fulfill({ json: { ...input, schema_version: "sales-data-result.v1", source_id: "synthetic-lf", request_id: "synthetic-query", trace_id: "synthetic-trace", answer_view: answerView() } });
  });
  await page.goto("/sales-bi");
  await page.getByRole("button", { name: "查询数据", exact: true }).click();
  await expect(page.getByLabel("销售数据结果")).toContainText("9007199254740993.0100");
  await expect(page.getByRole("table")).toBeVisible();
  await page.getByLabel("销售数据结果").locator(".limitation-details > summary").click();
  await expect(page.getByText("金额单位尚未确认。")).toBeVisible();
  await expect(page.getByLabel("数据范围")).toContainText("lf-2024-2025.synthetic-v1");
  expect(inputs[0]).toEqual({ schema_version: "sales-data-query.v1", rule_id: "sales_amount_total", rule_version: "1", definition_hash: "a".repeat(64), period_start: "2025-01-01", period_end_exclusive: "2026-01-01", granularity: "month" });
  await chooseMonth(page, "开始月份", 2024, 1); await chooseMonth(page, "结束月份（含当月）", 2024, 3);
  await expect(page.getByLabel("销售数据结果")).toHaveCount(0);
  await page.getByRole("button", { name: "查询数据", exact: true }).click();
  await expect(page.getByLabel("销售数据结果")).toBeVisible(); expect(inputs.at(-1)?.period_end_exclusive).toBe("2024-04-01");
  await page.getByRole("combobox", { name: "查询规则", exact: true }).click(); await page.getByRole("option", { name: "销售订单数", exact: true }).click();
  await expect(page.getByLabel("销售数据结果")).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath("sales-bi-filters.png"), fullPage: true });
  fail = true; await page.getByRole("button", { name: "查询数据", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("没有此规则的查询权限"); await expect(page.getByLabel("销售数据结果")).toHaveCount(0);
});

test("sales BI summary follows desktop tokens, keeps exact details and queries card and quarter selections", async ({ page }, testInfo) => {
  await authenticate(page);
  await page.route("**/api/data/query-rules", route => route.fulfill({ json: [rule()] }));
  const inputs: Record<string, string>[] = [];
  await page.route("**/api/data/sales/query", route => {
    const input = route.request().postDataJSON(); inputs.push(input);
    return route.fulfill({ json: { ...input, schema_version: "sales-data-result.v1", source_id: "synthetic-lf", request_id: "synthetic-query", trace_id: "synthetic-trace", answer_view: summaryAnswerView() } });
  });
  const errors: string[] = []; page.on("pageerror", error => errors.push(error.message));
  await page.goto("/sales-bi");
  await expect(page.locator(".bi-card")).toHaveCount(0);
  expect(inputs).toEqual([]);
  await page.getByRole("button", { name: "查询数据", exact: true }).click();
  await expect(page.locator(".bi-card")).toHaveCount(6);
  await expect(page.locator('[data-metric="total"] .bi-card__value')).toHaveText("142.05亿元");
  await expect(page.getByText("金额单位：人民币（CNY）", { exact: true })).toBeVisible();
  await expect(page.locator('[data-metric="half_change"]')).toContainText("13.07%");
  await expect(page.getByRole("table")).toBeHidden();
  for (const width of [1440, 1680, 1920]) {
    await page.setViewportSize({ width, height: 1080 });
    await expect.poll(() => page.locator(".bi-trend canvas").count()).toBeGreaterThan(0);
    const cards = await page.locator(".bi-card").evaluateAll(elements => elements.map(element => { const box = element.getBoundingClientRect(); return { x: box.x, y: box.y, width: box.width }; }));
    expect(cards[0].y).toBe(cards[2].y); expect(cards[3].y).toBe(cards[5].y);
    expect(cards[0].x).toBe(cards[3].x); expect(Math.abs(cards[0].width - cards[2].width)).toBeLessThan(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`sales-bi-summary-${width}.png`), fullPage: true });
  }
  const hero = page.locator(".bi-card--total");
  await page.setViewportSize({ width: 1680, height: 1700 });
  await page.screenshot({ path: testInfo.outputPath("sales-bi-summary-full.png"), fullPage: true });
  const original = await hero.evaluate(element => getComputedStyle(element).backgroundColor);
  await page.getByRole("button", { name: /^选择配色，当前：/ }).click();
  await page.getByRole("menuitemradio", { name: /^木紫米白/ }).click();
  await expect.poll(() => hero.evaluate(element => getComputedStyle(element).backgroundColor)).not.toBe(original);
  await page.screenshot({ path: testInfo.outputPath("sales-bi-summary-violet.png"), fullPage: true });
  const disclosure = page.locator(".bi-details > summary"); await disclosure.focus(); await page.keyboard.press("Enter");
  await expect(page.getByRole("table")).toBeVisible();
  await expect(page.getByRole("cell", { name: "1585355492.25", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "查看最高月份 · 2025-07", exact: true }).click();
  await expect.poll(() => inputs.at(-1)?.period_start).toBe("2025-07-01");
  expect(inputs.at(-1)?.period_end_exclusive).toBe("2025-08-01");
  await page.getByRole("button", { name: /季度合计 · 2025-Q4/ }).click();
  await expect.poll(() => inputs.at(-1)?.period_start).toBe("2025-10-01");
  expect(inputs.at(-1)?.period_end_exclusive).toBe("2026-01-01");
  expect(errors).toEqual([]);
});

test("sales BI stays unchanged while idle and rechecks permission without remounting its charts", async ({ page }) => {
  await authenticate(page);
  let metadataReads = 0, queries = 0, release: (() => void) | undefined;
  await page.route("**/api/data/query-rules", async route => {
    metadataReads++;
    if (metadataReads === 2) await new Promise<void>(resolve => { release = resolve; });
    await route.fulfill({ json: [rule()] });
  });
  await page.route("**/api/data/sales/query", route => {
    queries++; const input = route.request().postDataJSON();
    return route.fulfill({ json: { ...input, schema_version: "sales-data-result.v1", source_id: "synthetic-lf", request_id: "synthetic-query", trace_id: "synthetic-trace", answer_view: summaryAnswerView() } });
  });
  await page.goto("/sales-bi");
  await expect(page.getByRole("button", { name: "查询数据", exact: true })).toBeEnabled();
  expect(queries).toBe(0);
  await page.getByRole("button", { name: "查询数据", exact: true }).click();
  const region = page.getByLabel("销售数据结果");
  await expect(region).toBeVisible();
  await expect.poll(() => page.locator(".bi-trend canvas").count()).toBeGreaterThan(0);
  const dashboard = (await page.locator(".bi-dashboard").elementHandle())!;
  await page.locator(".bi-details > summary").click();
  await page.clock.install();
  await page.clock.fastForward(300_000);
  expect(metadataReads).toBe(1); expect(queries).toBe(1);
  await expect(page.getByRole("table")).toBeVisible();
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect.poll(() => metadataReads).toBe(2);
  await expect(region).toHaveAttribute("aria-busy", "true");
  await expect(region).toBeVisible();
  expect(await dashboard.evaluate(element => element.isConnected)).toBe(true);
  release!();
  await expect(region).toHaveAttribute("aria-busy", "false");
  expect(await dashboard.evaluate(element => element.isConnected)).toBe(true);
  await expect(page.getByRole("table")).toBeVisible();
  expect(queries).toBe(1);
});

test("query catalog manages rule state and department and personal grants with revisions", async ({ page }) => {
  await authenticate(page, ["authorization.grant.read", "authorization.grant.manage", "identity.department.read", "identity.user.read"]);
  await page.route("**/api/admin/query-catalog", route => route.fulfill({ status: 403, json: { detail: "旧查询目录无权读取" } }));
  await page.route("**/api/admin/departments", route => route.fulfill({ json: [{ department_id: "dept-sales", display_name: "销售部", status: "ACTIVE" }] }));
  await page.route("**/api/admin/users?**", route => route.fulfill({ json: { items: [{ user_id: "person-1", username: "synthetic-person", display_name: "验证人员" }], total: 1 } }));
  let current = rule(); const grants: Record<string, unknown>[] = []; const writes: Record<string, unknown>[] = [];
  await page.route("**/api/admin/data-query-rules", route => route.fulfill({ json: [current] }));
  await page.route("**/api/admin/data-query-rules/sales_amount_total", async route => {
    const input = route.request().postDataJSON(); writes.push(input); current = { ...current, enabled: input.enabled, revision: current.revision + 1 };
    await route.fulfill({ json: current });
  });
  await page.route("**/api/admin/data-query-rules/sales_amount_total/grants", async route => {
    if (route.request().method() === "POST") {
      const input = route.request().postDataJSON(); writes.push(input);
      const grant = { ...input, grant_id: `grant-${grants.length + 1}`, resource_type: "DATA_QUERY_RULE", resource_id: "sales_amount_total", capability: "QUERY", status: "ACTIVE", valid_from: null, revision: 1 }; grants.push(grant);
      return route.fulfill({ json: grant });
    }
    return route.fulfill({ json: grants });
  });
  await page.route("**/api/admin/data-query-rules/sales_amount_total/grants/grant-1", async route => {
    writes.push(route.request().postDataJSON()); grants[0].status = "REVOKED"; grants[0].revision = 2; await route.fulfill({ json: grants[0] });
  });
  await page.goto("/admin/query-catalog");
  await expect(page.getByRole("heading", { name: "数据查询规则与权限" })).toBeVisible();
  await page.getByLabel("操作原因").fill("开发阶段规则验证"); await page.getByRole("button", { name: "停用规则", exact: true }).click();
  await expect(page.getByLabel("规则状态")).toContainText("已停用");
  expect(writes[0]).toMatchObject({ enabled: false, expected_revision: 4, definition_hash: "a".repeat(64), reason: "开发阶段规则验证" });
  await page.getByRole("combobox", { name: "规则授权对象", exact: true }).click(); await page.getByRole("option", { name: "销售部" }).click();
  await page.getByRole("button", { name: "保存规则授权", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("规则授权已保存"); expect(writes[1]).toMatchObject({ subject_type: "DEPARTMENT", subject_id: "dept-sales", expected_revision: -1, valid_until: null });
  await page.getByRole("button", { name: "撤销规则授权", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("此条授权已撤销"); expect(writes[2]).toEqual({ status: "REVOKED", expected_revision: 1 });
  await page.getByRole("combobox", { name: "规则授权对象类型", exact: true }).click(); await page.getByRole("option", { name: "个人", exact: true }).click();
  await page.getByLabel("搜索人员", { exact: true }).fill("验证"); await page.getByRole("button", { name: "搜索人员", exact: true }).click();
  await page.getByRole("combobox", { name: "规则授权对象", exact: true }).click(); await page.getByRole("option", { name: "验证人员（synthetic-person）", exact: true }).click();
  await expect(page.getByRole("button", { name: "保存规则授权", exact: true })).toBeDisabled();
  await page.getByRole("button", { name: "规则授权到期时间，未选择", exact: true }).click();
  const calendar = page.getByRole("dialog", { name: "规则授权到期时间 · 选择日期与时间", exact: true });
  await calendar.locator(".date-picker__month").click(); await calendar.getByLabel("年份").fill("2099");
  await calendar.getByRole("button", { name: "1 月", exact: true }).click();
  await calendar.getByRole("button", { name: "2099年1月1日", exact: true }).click();
  await calendar.getByLabel("小时", { exact: true }).fill("12"); await calendar.getByLabel("分钟", { exact: true }).fill("00");
  await calendar.getByRole("button", { name: "确定", exact: true }).click();
  await page.getByRole("button", { name: "保存规则授权", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("规则授权已保存"); expect(writes[3]).toMatchObject({ subject_type: "USER", subject_id: "person-1", expected_revision: -1 }); expect(writes[3].valid_until).toBeTruthy();
});

test("returning to a sales dashboard clears a remotely disabled rule without querying business data again", async ({ page }) => {
  await authenticate(page); let disabled = false; let queries = 0; let metadataReads = 0;
  await page.route("**/api/data/query-rules", route => {
    metadataReads++;
    return route.fulfill({ json: [{ ...rule(), enabled: !disabled, can_execute: !disabled, revision: disabled ? 5 : 4 }] });
  });
  await page.route("**/api/data/sales/query", route => {
    queries++; const input = route.request().postDataJSON();
    return route.fulfill({ json: { ...input, schema_version: "sales-data-result.v1", source_id: "synthetic-lf", request_id: "synthetic-query", trace_id: "synthetic-trace", answer_view: answerView() } });
  });
  await page.goto("/sales-bi"); await page.getByRole("button", { name: "查询数据", exact: true }).click(); await expect(page.getByLabel("销售数据结果")).toBeVisible();
  disabled = true; await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page.getByLabel("销售数据结果")).toHaveCount(0);
  await expect(page.getByRole("alert")).toContainText("原结果已清除");
  expect(queries).toBe(1); expect(metadataReads).toBeGreaterThanOrEqual(2);
});

test("a new rule definition can be explicitly confirmed and the existing authority explains inherited access", async ({ page }) => {
  await authenticate(page, ["authorization.grant.read", "authorization.grant.manage", "identity.user.read"]);
  await page.route("**/api/admin/query-catalog", route => route.fulfill({ status: 403, json: {} }));
  await page.route("**/api/admin/users?**", route => route.fulfill({ json: { items: [{ user_id: "person-1", username: "synthetic-person", display_name: "验证人员" }], total: 1 } }));
  const stale = { ...rule(), enabled: false, ready: false, can_execute: false, source_ready: true, reason_code: "data_query_rule_definition_conflict" };
  await page.route("**/api/admin/data-query-rules", route => route.fulfill({ json: [stale] }));
  await page.route("**/api/admin/data-query-rules/sales_amount_total/grants", route => route.fulfill({ json: [] }));
  let confirmation: unknown;
  await page.route("**/api/admin/data-query-rules/sales_amount_total", route => {
    confirmation = route.request().postDataJSON(); return route.fulfill({ json: { ...stale, enabled: true, ready: true, revision: 5, reason_code: "allowed" } });
  });
  let explanationRequest: unknown;
  await page.route("**/api/admin/authorization/explain", route => {
    explanationRequest = route.request().postDataJSON();
    return route.fulfill({ json: {
      decision: "ALLOW", resource_type: "DATA_QUERY_RULE", resource_id: "sales_amount_total", functional_capability_allowed: true,
      resource_sources: [{ source_kind: "DEPARTMENT_GRANT", grant_id: "rule-dept", membership_id: "member-sales", subject_id: "dept-sales", grant_reason: "销售部规则授权", valid_until: "2099-01-01T00:00:00Z" }], reason_codes: [],
      data_query_rule: { rule_id: "sales_amount_total", source_id: "synthetic-lf", source_authorized: true, rule_authorized: true, enabled: true, ready: true, source_ready: true,
        source_sources: [{ source_kind: "SUPER_ADMIN_ROLE", grant_id: "protected-role", membership_id: null, subject_id: "person-1", grant_reason: "正式超级管理员来源权限", valid_until: "2099-01-01T00:00:00Z" }] },
    } });
  });
  await page.goto("/admin/query-catalog");
  await expect(page.getByLabel("规则状态")).toContainText("来源就绪");
  await page.getByLabel("操作原因").fill("已核对当前规则口径并确认启用");
  await page.getByRole("button", { name: "确认当前定义并启用", exact: true }).click();
  expect(confirmation).toMatchObject({ enabled: true, expected_revision: 4, definition_hash: "a".repeat(64) });
  await page.getByRole("combobox", { name: "规则授权对象类型", exact: true }).click(); await page.getByRole("option", { name: "个人", exact: true }).click();
  await page.getByLabel("搜索人员", { exact: true }).fill("验证"); await page.getByRole("button", { name: "搜索人员", exact: true }).click();
  await page.getByRole("combobox", { name: "规则授权对象", exact: true }).click(); await page.getByRole("option", { name: "验证人员（synthetic-person）", exact: true }).click();
  await page.getByRole("button", { name: "查看此人员有效权限", exact: true }).click();
  const explanation = page.getByLabel("人员有效权限解释");
  await expect(explanation).toContainText("部门授权 · 销售部规则授权");
  await expect(explanation).toContainText("来源依据：超级管理员角色"); await expect(explanation).toContainText("有效至");
  expect(explanationRequest).toEqual({ user_id: "person-1", resource_type: "DATA_QUERY_RULE", resource_id: "sales_amount_total", action: "QUERY" });
});
