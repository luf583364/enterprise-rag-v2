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

test("sales administrator refreshes the monthly publication and sees its last successful update", async ({ page }) => {
  await authenticate(page, ["business.analytics.execute", "system.platform.manage"]);
  await page.route("**/api/data/query-rules", route => route.fulfill({ json: [rule()] }));
  const initial = { enabled: true, data_version: null, refreshed_at: null };
  const updated = { enabled: true, data_version: "d".repeat(64), refreshed_at: "2026-12-09T01:02:03Z" };
  let attempts = 0, queries = 0;
  await page.route("**/api/admin/sales/publication", route => route.fulfill({ json: attempts ? updated : initial }));
  await page.route("**/api/admin/sales/publication/refresh", route => {
    expect(route.request().method()).toBe("POST");
    attempts += 1;
    return attempts === 1 ? route.fulfill({ json: updated }) : route.fulfill({ status: 503, json: { detail: "SALES_PROVIDER_SERVICE_UNAVAILABLE" } });
  });
  await page.route("**/api/data/sales/query", route => {
    queries += 1;
    return route.fulfill({ json: { ...route.request().postDataJSON(), schema_version: "sales-data-result.v1",
      source_id: "synthetic-lf", request_id: "demo", trace_id: "demo", answer_view: answerView() } });
  });
  await page.goto("/sales-bi");
  const button = page.getByRole("button", { name: "更新销售数据" });
  await expect(page.getByText("尚无已发布的销售额快照")).toBeVisible();
  await button.click();
  const timestamp = page.getByText(/上次成功更新/);
  await expect(timestamp).toBeVisible();
  await expect.poll(() => queries).toBeGreaterThan(0);
  const display = await timestamp.textContent();
  await button.click();
  await expect(page.getByRole("alert")).toContainText("业务端未完成更新");
  await expect(timestamp).toHaveText(display!);
  await page.getByRole("button", { name: "重新读取状态" }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
  expect(attempts).toBe(2);
});

test("period sales ranks update after requery and a week spans Monday through Sunday", async ({ page }) => {
  await authenticate(page);
  const volume = { ...rule("period_sales_volume"), display_name: "销售量（按牌号）" };
  const logistics = { ...rule("period_logistics_overview"), display_name: "发货票数与配送量" };
  await page.route("**/api/data/query-rules", route => route.fulfill({ json: [volume, logistics, rule()] }));
  let calls = 0;
  await page.route("**/api/data/period/query", route => {
    const input = route.request().postDataJSON();
    calls++;
    const weekly = input.granularity === "week";
    if (weekly) {
      expect(input.period_start).toBe("2025-12-29");
      expect(input.period_end_exclusive).toBe("2026-01-05");
    }
    const metric = input.rule_id === logistics.rule_id ? logistics : volume;
    return route.fulfill({ json: { ...input, schema_version: "period-data-result.v1", source_id: volume.source_id,
      request_id: "r-" + calls, trace_id: "r-" + calls, content_hash: "b".repeat(64), receipt_id: "receipt-" + calls,
      data_version: "v1", data_as_of: "2025-03-03T12:00:00Z", verified_at: "2025-03-03T12:00:00Z",
      expires_at: "2025-03-04T12:00:00Z", snapshot_state: calls === 1 ? "created" : "updated",
      title: metric.display_name, summary: ["合计 10 吨"], columns: [weekly ? "日期" : "牌号", "销量（吨）"],
      rows: [{ label: weekly ? input.period_start : calls === 1 ? "牌号 A" : "牌号 B", cells: ["6"], bar_percent: 100 }],
    }});
  });
  await page.goto("/sales-bi");
  await page.getByRole("button", { name: /^业务日期，/ }).click();
  const calendar = page.getByRole("dialog", { name: /^业务日期/ });
  await calendar.getByRole("button", { name: "今天", exact: true }).click();
  await calendar.getByRole("button", { name: "确定", exact: true }).click();
  const query = page.getByRole("button", { name: "查询数据", exact: true });
  await query.click();
  await expect(page.getByRole("rowheader", { name: "牌号 A" })).toBeVisible();
  await query.click();
  await expect(page.getByRole("rowheader", { name: "牌号 B" })).toBeVisible();
  await page.getByRole("button", { name: "周", exact: true }).click();
  await expect(page.getByRole("rowheader", { name: "牌号 B" })).toHaveCount(0);
  await selectCrossYearWeek();
  await expect(page.getByRole("heading", { name: "销售量（按牌号） · 周趋势" })).toBeVisible();

  await page.goto("/logistics-bi");
  await page.getByRole("button", { name: "周", exact: true }).click();
  await selectCrossYearWeek();
  await expect(page.getByRole("heading", { name: "发货票数与配送量 · 周趋势" })).toBeVisible();

  async function selectCrossYearWeek() {
    await expect(query).toBeDisabled();
    const weekPicker = page.getByRole("button", { name: /^统计周，/ });
    await weekPicker.click();
    const panel = page.getByRole("dialog", { name: /选择整周/ });
    await panel.getByRole("button", { name: /^\d{4} 年 \d{1,2} 月$/ }).click();
    await panel.getByRole("spinbutton", { name: "年份" }).fill("2025");
    await panel.getByRole("button", { name: "12 月", exact: true }).click();
    const week = panel.getByRole("button", { name: "2025-12-29 至 2026-01-04", exact: true });
    await week.press("Enter");
    await expect(week).toHaveAttribute("aria-pressed", "true");
    await panel.getByRole("button", { name: "确定", exact: true }).click();
    await expect(weekPicker).toHaveText("2025-12-29 至 2026-01-04");
    await query.click();
    await expect(page.getByRole("columnheader", { name: "日期" })).toBeVisible();
  }
});

async function chooseRange(page: Page, start: string, end: string): Promise<void> {
  await page.getByRole("button", { name: /^统计月份，/ }).click();
  const panel = page.getByRole("dialog", { name: "统计月份", exact: true });
  await panel.locator(`[data-month="${start}"]`).click();
  await panel.locator(`[data-month="${end}"]`).click();
  await panel.getByRole("button", { name: "确认并查询", exact: true }).click();
}

test("logistics overview presents two exact metrics, monthly charts and tables with bounded failure states", async ({ page }, testInfo) => {
  test.setTimeout(60_000);
  await authenticate(page);
  await page.addInitScript(() => localStorage.setItem("dhe.color-theme", "violet"));
  const ids = ["shipment_count", "delivery_quantity_total"];
  const rules = ids.map((id, index) => ({ ...rule(id), display_name: index ? "配送量" : "发货票数" }));
  await page.route("**/api/data/query-rules", route => route.fulfill({ json: rules }));
  const inputs: Record<string, string>[] = [];
  let fail = false;
  let omitShipmentFebruary = false;
  let singleMonth = false;
  await page.route("**/api/data/logistics/query", route => {
    const input = route.request().postDataJSON(); inputs.push(input);
    if (fail && input.rule_id === ids[1]) return route.fulfill({ status: 503, json: { detail: "unavailable" } });
    const index = ids.indexOf(input.rule_id), label = index ? "配送量" : "发货票数";
    const availableValues = index ? ["9007199254740993.0100", "164209.0500", "0"] : omitShipmentFebruary ? ["5667"] : ["5667", "5812", "0"];
    const values = singleMonth ? availableValues.slice(0, 1) : availableValues;
    const view = answerView();
    const grid = view.blocks.find(block => block.kind === "metric_grid")!;
    grid.items = [{ ...grid.items![0], metric_id: input.rule_id, label, value: values[0], formatted_value: `${values[0]} ${index ? "tonne" : "count"}` }];
    const chart = view.blocks.find(block => block.kind === "chart")!;
    chart.title = `${label}月度趋势`; chart.categories = ["2025-01", "2025-02", "2025-03"].slice(0, values.length);
    chart.accessible_summary = "自动化测试数据，精确值见月度明细。";
    chart.series![0] = { ...chart.series![0], values, label };
    const table = view.blocks.find(block => block.kind === "data_table")!;
    table.label = `${label}月度明细`; table.columns![1].label = label;
    table.columns![1].column_id = input.rule_id;
    table.rows = values.map((value, month) => ({
      ...table.rows![0], row_id: `row-${month}`, cells: [
        { ...table.rows![0].cells[0], value: chart.categories![month], formatted_value: chart.categories![month] },
        { ...table.rows![0].cells[1], column_id: input.rule_id, value, formatted_value: `${value} ${index ? "tonne" : "count"}` },
      ],
    }));
    table.row_count = table.preview_row_count = values.length;
    view.blocks.find(block => block.kind === "limitations")!.items![0].message = "自动化测试数据，仅用于页面验证。";
    view.blocks.find(block => block.kind === "limitations")!.items![0].code = "SYNTHETIC_TEST";
    return route.fulfill({ json: { ...input, schema_version: "logistics-data-result.v1", source_id: "synthetic-lf", request_id: `synthetic-${index}`, trace_id: `synthetic-${index}`, answer_view: view } });
  });
  const errors: string[] = []; page.on("pageerror", error => errors.push(error.message));
  await page.goto("/logistics-bi");
  await expect(page.getByRole("heading", { name: "物流运营总览" })).toBeVisible();
  await expect(page.getByLabel("查询规则", { exact: true })).toHaveCount(0);
  await expect(page.locator(".logistics-kpi__value")).toHaveText(["—", "—"]);
  expect(inputs).toEqual([]);
  await page.getByRole("button", { name: "查询总览", exact: true }).click();
  await expect(page.locator(".logistics-kpi__value")).toHaveText(["5,667 票", "9,007,199,254,740,993.0100 吨"]);
  expect(inputs.map(input => input.rule_id).sort()).toEqual([...ids].sort());
  await expect(page.locator(".logistics-trend canvas")).toHaveCount(2);
  const focus = page.getByLabel("月份观察", { exact: true });
  const comparePicker = page.getByRole("combobox", { name: "对照月份", exact: true });
  await expect(focus).toContainText("164,209.0500");
  await expect(comparePicker).toContainText("2025-02");
  await expect(page.locator(".logistics-chart-key")).toContainText("观察 2025-03");
  const january = page.getByRole("button", { name: "查看 2025-01", exact: true });
  await january.focus(); await january.press("Enter");
  await expect(january).toHaveAttribute("aria-pressed", "true");
  await expect(focus).toContainText("9,007,199,254,740,993.0100");
  await comparePicker.click();
  await page.getByRole("option", { name: "2025-03", exact: true }).click();
  await expect(page.locator(".logistics-chart-key")).toContainText("对照 2025-03");
  await expect(page.locator(".logistics-month-pair").last().locator("strong")).toHaveText(["9,007,199,254,740,993.0100 吨", "0 吨"]);
  await page.getByRole("button", { name: "交换观察与对照月份" }).click();
  await expect(page.getByRole("button", { name: "查看 2025-03", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(comparePicker).toContainText("2025-01");
  await expect(page.locator(".logistics-month-pair").last().locator("strong")).toHaveText(["0 吨", "9,007,199,254,740,993.0100 吨"]);
  const shipmentCanvas = page.locator(".logistics-trend canvas").first();
  const chartBounds = (await shipmentCanvas.boundingBox())!;
  await shipmentCanvas.click({ position: { x: 46 + (chartBounds.width - 64) / 6, y: chartBounds.height * .6 } });
  await expect(january).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".logistics-chart-key")).toContainText("观察 2025-01");
  expect(inputs).toHaveLength(2);
  const shipmentDetail = page.getByRole("region", { name: "发货票数明细", exact: true });
  const quantityDetail = page.getByRole("region", { name: "配送量明细", exact: true });
  await page.getByRole("button", { name: "查看配送量明细", exact: true }).click();
  await expect(quantityDetail).toBeFocused();
  await expect(page.getByLabel("物流月度明细", { exact: true })).toContainText("9007199254740993.0100 吨");
  await expect(page.getByLabel("物流月度明细", { exact: true })).not.toContainText("tonne");
  await page.evaluate(() => Object.defineProperty(navigator, "clipboard", { configurable: true, value: {
    writeText: async (text: string) => { document.documentElement.dataset.copiedTable = text; },
  } }));
  await quantityDetail.locator(".result-table").hover();
  await quantityDetail.getByRole("button", { name: "复制表格", exact: true }).click();
  const copied = await page.evaluate(() => document.documentElement.dataset.copiedTable);
  expect(copied).toContain("9007199254740993.0100 吨");
  expect(copied).not.toContain("tonne");
  await page.getByRole("button", { name: "查看发货票数明细", exact: true }).click();
  await expect(shipmentDetail).toBeFocused();
  await expect(quantityDetail).toContainText("9007199254740993.0100 吨");
  await expect(page.getByLabel("物流月度明细", { exact: true })).toContainText("5812 票");
  await expect(page.getByLabel("物流月度明细", { exact: true })).not.toContainText("count");
  await expect(page.locator(".logistics-kpi canvas")).toHaveCount(0);
  await shipmentDetail.locator(".result-table__head").hover();
  await shipmentDetail.getByRole("button", { name: "展开" }).click();
  await expect(page.getByRole("dialog")).toContainText("5812 票");
  await page.keyboard.press("Escape");
  expect(inputs).toHaveLength(2);
  await page.getByRole("button", { name: "查看口径", exact: true }).click();
  await expect(page.locator(".logistics-sources")).toHaveAttribute("open", "");
  await expect(page.getByLabel("数据范围与来源", { exact: true })).toContainText("数据限制");
  await page.locator(".logistics-sources > summary").click();
  await page.getByRole("button", { name: "查看 2025-02", exact: true }).click();
  await page.getByRole("heading", { name: "物流运营总览" }).scrollIntoViewIfNeeded();
  for (const width of [1440, 1680, 1920, 3840]) {
    await page.setViewportSize({ width, height: 1080 });
    const cards = await page.locator(".logistics-kpi").evaluateAll(elements => elements.map(el => el.getBoundingClientRect().y));
    if (width >= 1440) expect(cards[0]).toBe(cards[1]);
    else expect(cards[1]).toBeGreaterThan(cards[0]!);
    if (width >= 1440) {
      const trendBounds = (await page.locator(".logistics-trend").boundingBox())!;
      const focusBounds = (await focus.boundingBox())!;
      expect(trendBounds.y).toBe(focusBounds.y);
      expect(trendBounds.height).toBeCloseTo(focusBounds.height, 0);
    }
    const details = await page.locator(".logistics-detail").evaluateAll(elements => elements.map(element => {
      const rect = element.getBoundingClientRect();
      return { x: rect.x, y: rect.y, width: rect.width, height: rect.height };
    }));
    expect(details).toHaveLength(2);
    if (width >= 1440) {
      expect(details[0].y).toBe(details[1].y);
      expect(details[0].width).toBeCloseTo(details[1].width, 0);
      expect(details[0].height).toBeCloseTo(details[1].height, 0);
      expect(details[1].x).toBeGreaterThan(details[0].x + details[0].width);
    } else {
      expect(details[1].y).toBeGreaterThan(details[0].y + details[0].height);
    }
    const detailWidth = (await page.locator(".logistics-details").boundingBox())!.width;
    expect(detailWidth).toBeCloseTo((await page.locator(".logistics-analysis").boundingBox())!.width, 0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    const bounds = await page.locator(".sales-bi__controls, .logistics-kpi, .logistics-focus, .logistics-trend, .logistics-details").evaluateAll(elements =>
      elements.map(element => ({ left: element.getBoundingClientRect().left, right: element.getBoundingClientRect().right })));
    expect(bounds.every(rect => rect.left >= 0 && rect.right <= width)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`logistics-${width}.png`), fullPage: true });
    await page.locator(".logistics-details").screenshot({ path: testInfo.outputPath(`logistics-table-${width}.png`) });
  }
  omitShipmentFebruary = true;
  await page.getByRole("button", { name: "查询总览", exact: true }).click();
  await expect(page.locator(".logistics-month-value").first()).toContainText("— 票");
  await expect(focus).toContainText("164,209.0500");
  singleMonth = true;
  await page.getByRole("button", { name: "查询总览", exact: true }).click();
  await expect(comparePicker).toBeDisabled();
  await expect(page.getByRole("button", { name: "交换观察与对照月份" })).toBeDisabled();
  await expect(page.locator(".logistics-chart-key")).not.toContainText("对照");
  await expect(page.locator(".logistics-month-pair").last().locator("strong")).toHaveText(["9,007,199,254,740,993.0100 吨", "— 吨"]);
  fail = true;
  await page.getByRole("button", { name: "查询总览", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("数据服务暂不可用");
  await expect(page.locator(".logistics-kpi__value")).toHaveText(["—", "—"]);
  await expect(page.locator(".logistics-trend")).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("sales BI month range queries once on confirmation and discards cancelled or dismissed drafts", async ({ page }, testInfo) => {
  await authenticate(page);
  await page.route("**/api/data/query-rules", route => route.fulfill({ json: [rule()] }));
  const inputs: Record<string, string>[] = [];
  await page.route("**/api/data/sales/query", route => {
    const input = route.request().postDataJSON(); inputs.push(input);
    return route.fulfill({ json: { ...input, schema_version: "sales-data-result.v1", source_id: "synthetic-lf", request_id: "synthetic-query", trace_id: "synthetic-trace", answer_view: answerView() } });
  });
  const errors: string[] = []; page.on("pageerror", error => errors.push(error.message));
  await page.goto("/sales-bi");
  await expect(page.getByRole("button", { name: "查询数据", exact: true })).toBeEnabled();
  await expect(page.getByLabel("销售数据结果")).toHaveCount(0);
  expect(inputs).toEqual([]);
  await page.getByRole("button", { name: "查询数据", exact: true }).click();
  const result = page.getByLabel("销售数据结果");
  await expect(result).toBeVisible();
  const trigger = page.getByRole("button", { name: /^统计月份，/ });
  const panel = page.getByRole("dialog", { name: "统计月份", exact: true });
  await expect(trigger).toHaveCount(1);
  await expect(page.getByRole("button", { name: /^开始月份，/ })).toHaveCount(0);
  for (const width of [1440, 1920, 3840]) {
    await page.setViewportSize({ width, height: 1080 });
    await trigger.focus(); await trigger.press("ArrowDown");
    await expect(panel.getByRole("button", { name: "2025年1月", exact: true })).toBeFocused();
    await expect(panel.getByRole("button", { name: "2025全年", exact: true })).toBeVisible();
    const years = await panel.locator(".sales-month-range__years section").evaluateAll(elements => elements.map(el => el.getBoundingClientRect().y));
    if (width >= 1440) expect(years[0]).toBe(years[1]);
    const bounds = (await panel.boundingBox())!;
    expect(bounds.x).toBeGreaterThanOrEqual(11);
    expect(bounds.x + bounds.width).toBeLessThanOrEqual(width - 11);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`month-range-${width}.png`) });
    await page.keyboard.press("ArrowRight"); await page.keyboard.press("Enter");
    await expect(panel.getByRole("button", { name: "确认并查询", exact: true })).toBeDisabled();
    await expect(result).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(panel).toBeHidden(); await expect(trigger).toBeFocused();
    await expect(trigger).toContainText("2025 年 01 月 — 2025 年 12 月");
    expect(inputs).toHaveLength(1);
  }
  await page.setViewportSize({ width: 1440, height: 1080 });
  await trigger.click();
  for (const [label, start, end] of [["全部数据", "2024-01", "2025-12"], ["2025全年", "2025-01", "2025-12"], ["上半年", "2025-01", "2025-06"], ["下半年", "2025-07", "2025-12"], ["最近6个月", "2025-07", "2025-12"]]) {
    await panel.getByRole("button", { name: label, exact: true }).click();
    await expect(panel.locator(".sales-month-range__footer strong")).toHaveText(`${start.replace("-", " 年 ")} 月 — ${end.replace("-", " 年 ")} 月`);
    await expect(result).toBeVisible(); expect(inputs).toHaveLength(1);
  }
  await panel.getByRole("button", { name: "取消更改", exact: true }).click();
  await expect(result).toBeVisible(); expect(inputs).toHaveLength(1);
  await expect(trigger).toContainText("2025 年 01 月 — 2025 年 12 月");
  await trigger.click(); await panel.getByRole("button", { name: "全部数据", exact: true }).click();
  await page.getByRole("heading", { name: "销售分析", exact: true }).click();
  await expect(panel).toBeHidden(); await expect(result).toBeVisible(); expect(inputs).toHaveLength(1);
  await expect(trigger).toContainText("2025 年 01 月 — 2025 年 12 月");
  await chooseRange(page, "2025-02", "2024-11");
  await expect(trigger).toContainText("2024 年 11 月 — 2025 年 02 月");
  await expect(result).toBeVisible();
  await expect(panel).toBeHidden(); expect(inputs).toHaveLength(2);
  expect(inputs.at(-1)).toMatchObject({ period_start: "2024-11-01", period_end_exclusive: "2025-03-01" });
  await chooseRange(page, "2024-02", "2024-02");
  await expect(result).toBeVisible();
  expect(inputs).toHaveLength(3);
  expect(inputs.at(-1)).toMatchObject({ period_start: "2024-02-01", period_end_exclusive: "2024-03-01" });
  await trigger.click(); await panel.getByRole("button", { name: "上半年", exact: true }).click();
  expect(inputs).toHaveLength(3); await expect(result).toBeVisible();
  await panel.getByRole("button", { name: "确认并查询", exact: true }).click();
  await expect(result).toBeVisible(); expect(inputs).toHaveLength(4);
  expect(inputs.at(-1)).toMatchObject({ period_start: "2025-01-01", period_end_exclusive: "2025-07-01" });
  await page.getByRole("button", { name: "查询数据", exact: true }).click();
  await expect(result).toBeVisible(); expect(inputs).toHaveLength(5);
  expect(inputs.at(-1)).toEqual(inputs.at(-2));
  expect(errors).toEqual([]);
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
  const salesLink = page.getByRole("link", { name: "销售数据库", exact: true });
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
  await page.goto("/sales-bi"); await expect(page).toHaveURL("/"); expect(requests).toEqual([]);
  await expect(page.getByRole("link", { name: "销售数据库", exact: true })).toHaveCount(0);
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
  await expect(page.getByText("金额单位尚未确认。")).toBeVisible();
  await expect(page.getByLabel("数据范围")).toContainText("lf-2024-2025.synthetic-v1");
  expect(inputs[0]).toEqual({ schema_version: "sales-data-query.v1", rule_id: "sales_amount_total", rule_version: "1", definition_hash: "a".repeat(64), period_start: "2025-01-01", period_end_exclusive: "2026-01-01", granularity: "month" });
  await chooseRange(page, "2024-01", "2024-03");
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
  await page.getByRole("button", { name: /^木紫米白/ }).click();
  await expect.poll(() => hero.evaluate(element => getComputedStyle(element).backgroundColor)).not.toBe(original);
  await page.screenshot({ path: testInfo.outputPath("sales-bi-summary-violet.png"), fullPage: true });
  const disclosure = page.locator(".bi-details > summary"); await disclosure.focus(); await page.keyboard.press("Enter");
  await expect(page.getByRole("table")).toBeVisible();
  await expect(page.getByRole("cell", { name: "1585355492.25", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "查看该月并查询：最高月份 · 2025-07", exact: true }).click();
  await expect.poll(() => inputs.some(input => input.period_start === "2025-07-01" && input.period_end_exclusive === "2025-08-01")).toBe(true);
  await chooseRange(page, "2025-01", "2025-12");
  await page.getByRole("button", { name: /季度合计 · 2025-Q4/ }).click();
  await expect.poll(() => inputs.at(-1)?.period_start).toBe("2025-10-01");
  expect(inputs.at(-1)?.period_end_exclusive).toBe("2026-01-01");
  expect(errors).toEqual([]);
});

test("sales BI single-month analysis separates the selected month, context and evidence-based suggestions", async ({ page }, testInfo) => {
  await authenticate(page);
  await page.setViewportSize({ width: 1440, height: 1080 });
  await page.route("**/api/data/query-rules", route => route.fulfill({ json: [rule()] }));
  const inputs: Record<string, string>[] = [];
  let comparisonFailure = 0;
  await page.route("**/api/data/sales/query", route => {
    const input = route.request().postDataJSON(); inputs.push(input);
    const view = summaryAnswerView();
    if (input.period_start === "2025-12-01") {
      const grid = view.blocks.find(block => block.kind === "metric_grid")!;
      grid.items = grid.items!.filter(item => ["sales_amount_total", "monthly_summary.mean", "monthly_summary.peak", "monthly_summary.low", "monthly_summary.latest"].includes(item.metric_id))
        .map(item => ({ ...item, value: "1158161307.25", formatted_value: "1158161307.25 CNY", label: item.label.replace(/2025-\d{2}/g, "2025-12") }));
      const chart = view.blocks.find(block => block.kind === "chart")!;
      chart.categories = ["2025-12"]; chart.series![0].values = ["1158161307.25"];
      const table = view.blocks.find(block => block.kind === "data_table")!;
      table.rows = table.rows!.slice(-1); table.row_count = table.preview_row_count = 1;
    } else if (input.period_start === "2025-07-01") {
      if (comparisonFailure) return route.fulfill({ status: comparisonFailure, json: { detail: "comparison_unavailable" } });
      const chart = view.blocks.find(block => block.kind === "chart")!;
      chart.categories = chart.categories!.slice(-6); chart.series![0].values = chart.series![0].values.slice(-6);
      const table = view.blocks.find(block => block.kind === "data_table")!;
      table.rows = table.rows!.slice(-6); table.row_count = table.preview_row_count = 6;
      const grid = view.blocks.find(block => block.kind === "metric_grid")!;
      grid.items = grid.items!.filter(item => ["monthly_summary.mean", "monthly_summary.latest_change", "monthly_summary.peak", "monthly_summary.low"].includes(item.metric_id));
      grid.items.find(item => item.metric_id === "monthly_summary.mean")!.value = "1256327878.1667";
      Object.assign(grid.items.find(item => item.metric_id === "monthly_summary.low")!, { value: "921304711", label: "最低月份 · 2025-10" });
    }
    return route.fulfill({ json: { ...input, schema_version: "sales-data-result.v1", source_id: "synthetic-lf", request_id: "synthetic-query", trace_id: "synthetic-trace", answer_view: view } });
  });
  await page.goto("/sales-bi");
  await page.getByRole("button", { name: "查询数据", exact: true }).click();
  await expect(page.locator(".mini-chart")).toHaveCount(3);
  const monthActions = page.locator(".bi-card header button");
  await expect(monthActions).toHaveText(["查看该月", "查看该月", "查看该月"]);
  const latest = page.getByRole("button", { name: "查看该月并查询：末月 · 2025-12", exact: true });
  await expect(latest).toHaveAttribute("title", "查看该月并查询：末月 · 2025-12");
  await latest.focus(); await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: /^统计月份，/ })).toContainText("2025 年 12 月 — 2025 年 12 月");
  await expect(page.locator(".month-card")).toHaveCount(3);
  await expect(page.locator(".mini-chart")).toHaveCount(0);
  await expect(monthActions).toHaveCount(0);
  await expect(page.locator('[data-metric="month-change"]')).toContainText("4.29%");
  expect(inputs).toHaveLength(3);
  expect(inputs[1]).toMatchObject({ period_start: "2025-12-01", period_end_exclusive: "2026-01-01" });
  expect(inputs[2]).toMatchObject({ period_start: "2025-07-01", period_end_exclusive: "2026-01-01" });
  await expect(page.locator('[data-metric="month-total"] .month-card__value')).toHaveText("11.58亿元");
  await expect(page.locator('[data-metric="previous-month"] .month-card__value')).toHaveText("11.10亿元");
  await expect(page.getByLabel("近期趋势对比")).toContainText("2025-07 至 2025-12");
  await expect.poll(() => page.locator(".month-detail__trend canvas").count()).toBeGreaterThan(0);
  await expect(page.getByLabel("本月解读")).toContainText("原因结论：待明细核查");
  await expect(page.getByLabel("原因核查与建议")).toContainText("以下为待核查项");
  const expandedTrend = page.locator(".month-detail__comparison");
  const trendToggle = expandedTrend.locator(":scope > summary");
  await expect(expandedTrend.locator("canvas")).toHaveCount(0);
  await trendToggle.focus(); await page.keyboard.press("Enter");
  await expect(expandedTrend.getByRole("region", { name: "展开的月度趋势图" })).toBeVisible();
  await expect.poll(() => expandedTrend.locator("canvas").count()).toBeGreaterThan(0);
  expect((await expandedTrend.locator("canvas").first().boundingBox())!.width).toBeGreaterThan(500);
  await expect(expandedTrend.getByRole("table")).toBeHidden();
  await expandedTrend.screenshot({ path: testInfo.outputPath("sales-expanded-trend-chart.png") });
  await expandedTrend.locator(".month-detail__raw-data > summary").click();
  await expect(expandedTrend.getByRole("cell", { name: "1110489140", exact: true })).toBeVisible();
  await expect(expandedTrend.getByRole("button", { name: "复制表格", exact: true })).toBeVisible();
  await trendToggle.click();
  await expect(expandedTrend.locator("canvas")).toHaveCount(0);
  await trendToggle.click();
  await expect.poll(() => expandedTrend.locator("canvas").count()).toBeGreaterThan(0);
  await expandedTrend.locator(".month-detail__raw-data > summary").click();
  await expect(expandedTrend.getByRole("table")).toBeHidden();
  expect(inputs).toHaveLength(3);
  await page.locator(".month-detail__details > summary").filter({ hasText: "本月明细" }).click();
  await expect(page.getByRole("cell", { name: "1158161307.25", exact: true })).toBeVisible();
  await page.getByRole("heading", { name: "销售分析", exact: true }).scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath("sales-single-month-analysis.png"), fullPage: true });
  const unchanged = await page.locator(".month-detail").innerText();
  await page.getByRole("button", { name: /^统计月份，/ }).click();
  const picker = page.getByRole("dialog", { name: "统计月份", exact: true });
  await picker.getByRole("button", { name: "全部数据", exact: true }).click();
  await picker.getByRole("button", { name: "取消更改", exact: true }).click();
  expect(await page.locator(".month-detail").innerText()).toBe(unchanged); expect(inputs).toHaveLength(3);
  comparisonFailure = 503;
  await page.getByRole("button", { name: "查询数据", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("对比数据暂不可用");
  await expect(page.locator('[data-metric="month-total"] .month-card__value')).toHaveText("11.58亿元");
  await expect(page.locator('[data-metric="month-change"] .month-card__value')).toHaveText("—");
  await expect(page.locator(".month-detail__trend canvas")).toHaveCount(0);
  comparisonFailure = 403;
  await page.getByRole("button", { name: "查询数据", exact: true }).click();
  await expect(page.getByLabel("销售数据结果")).toHaveCount(0);
  await expect(page.getByRole("alert")).toContainText("没有此规则");
  comparisonFailure = 0;
  await chooseRange(page, "2025-01", "2025-12");
  await expect(page.locator(".mini-chart")).toHaveCount(3);
  await expect(monthActions).toHaveCount(3);
  expect(inputs).toHaveLength(8);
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

for (const isRule of [false, true]) {
  test(`custom grant expiry can be selected and saved on ${isRule ? "query catalog" : "data sources"}`, async ({ page }) => {
    await authenticate(page, ["system.runtime.read", "authorization.grant.read", "authorization.grant.manage", "identity.department.read"]);
    await page.route("**/api/admin/departments", route => route.fulfill({ json: [{ department_id: "finance", display_name: "财务部", status: "ACTIVE" }] }));
    const grants = isRule ? "**/api/admin/data-query-rules/sales_amount_total/grants" : "**/api/admin/database-sources/synthetic/grants";
    await page.route(isRule ? "**/api/admin/query-catalog" : "**/api/admin/datasources", route => route.fulfill({ json: [] }));
    await page.route(isRule ? "**/api/admin/data-query-rules" : "**/api/admin/database-sources", route => route.fulfill({
      json: isRule ? [rule()] : [{ source_id: "synthetic", display_name: "测试来源", status: "enabled", source_kind: "analytics_source", capabilities: [] }],
    }));
    await page.route(grants, route => route.fulfill({ json: route.request().method() === "POST" ? route.request().postDataJSON() : [] }));
    await page.goto(isRule ? "/admin/query-catalog" : "/admin/datasources");
    async function choose(name: string, option: string) {
      await page.getByRole("combobox", { name, exact: true }).click();
      await page.getByRole("option", { name: option, exact: true }).click();
    }
    await page.getByRole("button", { name: "设置权限", exact: true }).click();
    await choose(isRule ? "规则授权对象" : "授权对象", "财务部");
    await choose(isRule ? "操作原因" : "授权原因", "业务数据核对");
    await choose(isRule ? "规则授权有效期" : "授权有效期", "指定截止时间");
    const save = page.getByRole("button", { name: isRule ? "保存规则授权" : "保存查询授权", exact: true });
    await expect(save).toBeDisabled();
    const year = await page.evaluate(() => new Date().getFullYear() + 1);
    await choose("截止年份", year + "年");
    await choose("截止月份", "01月");
    await choose("截止日", "31日");
    await choose("截止月份", "02月");
    await expect(save).toBeDisabled();
    await choose("截止日", "28日");
    await choose("截止小时", "09时");
    await choose("截止分钟", "07分");
    const expected = await page.evaluate(y => new Date(y, 1, 28, 9, 7).toISOString(), year);
    const post = page.waitForRequest(request => request.method() === "POST" && request.url().endsWith("/grants"));
    await save.click();
    expect((await post).postDataJSON()).toMatchObject({ valid_until: expected, grant_reason: "业务数据核对", subject_id: "finance" });
    await expect(page.getByRole("status")).toContainText("授权已保存");
  });
}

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
  await page.getByRole("button", { name: "停用规则", exact: true }).click();
  await page.getByRole("combobox", { name: "操作原因", exact: true }).click();
  await page.getByRole("option", { name: "规则维护", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "停用规则", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("已停用");
  expect(writes[0]).toMatchObject({ enabled: false, expected_revision: 4, definition_hash: "a".repeat(64), reason: "规则维护" });
  await page.getByRole("button", { name: "设置权限", exact: true }).click();
  await page.getByRole("combobox", { name: "操作原因", exact: true }).click();
  await page.getByRole("option", { name: "日常业务查询", exact: true }).click();
  await page.getByRole("combobox", { name: "规则授权对象", exact: true }).click(); await page.getByRole("option", { name: "销售部" }).click();
  await page.getByRole("button", { name: "保存规则授权", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("授权已保存"); expect(writes[1]).toMatchObject({ subject_type: "DEPARTMENT", subject_id: "dept-sales", expected_revision: -1, valid_until: null });
  await page.getByRole("button", { name: "授权记录", exact: true }).click();
  await page.getByRole("button", { name: "撤销规则授权", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("此条授权已撤销"); expect(writes[2]).toEqual({ status: "REVOKED", expected_revision: 1 });
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "设置权限", exact: true }).click();
  await page.getByRole("combobox", { name: "操作原因", exact: true }).click();
  await page.getByRole("option", { name: "日常业务查询", exact: true }).click();
  await page.getByRole("combobox", { name: "规则授权对象类型", exact: true }).click(); await page.getByRole("option", { name: "个人", exact: true }).click();
  await page.getByLabel("搜索人员", { exact: true }).fill("验证"); await page.getByRole("button", { name: "搜索人员", exact: true }).click();
  await page.getByRole("combobox", { name: "规则授权对象", exact: true }).click(); await page.getByRole("option", { name: "验证人员（synthetic-person）", exact: true }).click();
  await expect(page.getByRole("button", { name: "保存规则授权", exact: true })).toBeDisabled();
  await page.getByRole("combobox", { name: "规则授权有效期", exact: true }).click();
  await expect(page.getByRole("option", { name: "长期有效", exact: true })).toHaveCount(0);
  await page.getByRole("option", { name: "自保存起 7 天", exact: true }).click();
  await page.getByRole("button", { name: "保存规则授权", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("授权已保存"); expect(writes[3]).toMatchObject({ subject_type: "USER", subject_id: "person-1", expected_revision: -1 }); expect(writes[3].valid_until).toBeTruthy();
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
  await expect(page.locator(".rule-summary")).toContainText("来源就绪");
  await page.getByRole("button", { name: "启用规则", exact: true }).click();
  await page.getByRole("combobox", { name: "操作原因", exact: true }).click();
  await page.getByRole("option", { name: "其他原因", exact: true }).click();
  await page.getByLabel("补充原因").fill("已核对当前规则口径并确认启用");
  await page.getByRole("button", { name: "确认当前定义并启用", exact: true }).click();
  expect(confirmation).toMatchObject({ enabled: true, expected_revision: 4, definition_hash: "a".repeat(64) });
  await page.getByRole("button", { name: "权限诊断", exact: true }).click();
  await page.getByLabel("搜索人员", { exact: true }).fill("验证"); await page.getByRole("button", { name: "搜索人员", exact: true }).click();
  await page.getByRole("combobox", { name: "规则授权对象", exact: true }).click(); await page.getByRole("option", { name: "验证人员（synthetic-person）", exact: true }).click();
  await page.getByRole("button", { name: "查看此人员有效权限", exact: true }).click();
  const explanation = page.getByLabel("人员有效权限解释");
  await expect(explanation).toContainText("部门授权 · 销售部规则授权");
  await expect(explanation).toContainText("来源依据：超级管理员角色"); await expect(explanation).toContainText("有效至");
  expect(explanationRequest).toEqual({ user_id: "person-1", resource_type: "DATA_QUERY_RULE", resource_id: "sales_amount_total", action: "QUERY" });
});
