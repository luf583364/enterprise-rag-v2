import { test, expect } from "@playwright/test";

test("admin trade dashboard shows candidate evidence, scoped search and responsive layout", async ({ page }, testInfo) => {
  page.on("pageerror", error => console.error("Browser error:", error.message));
  await page.addInitScript(() => localStorage.setItem("enterprise-rag-v2:session-present", "1"));
  const buyer = {
    key: "1".repeat(24), name: "SYNTHETIC BUYER · 测试采购方", identity_basis: "id", logistics_hint: true,
    records: 12, first_date: "2026-01-03", last_date: "2026-10-15", active_months: 2, supplier_count: 2,
    months: [{ month: "2026-01", records: 5 }, { month: "2026-10", records: 7 }],
    evidence: [{ record_id: "synthetic-001", source_index: 0, date: "2026-10-15", supplier: "测试供应方", product: "原料候选", description: "SYNTHETIC POLYPROPYLENE RESIN", hs_code: "390210", bill: "TEST-001" }],
  };
  let blocked = false;
  await page.route("**/api/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (!path.startsWith("/api/")) return route.fallback();
    const json = path === "/api/auth/me" ? { user_id: "tester", username: "tester", role: "admin", status: "ACTIVE", must_change_password: false }
      : path === "/api/auth/me/access-context" ? { user_id: "tester", status: "ACTIVE", capabilities: ["system.platform.manage"], authorization_revision: 1, roles: ["super_admin"] }
      : path === "/api/auth/me/preferences" ? { default_kb_id: null, page_size: 20, streaming_output: true }
      : path === "/api/report-notifications" ? { items: [], unread_count: 0 } : null;
    if (json) return route.fulfill({ json });
    if (path === "/api/data/foreign-trade/snapshot") {
      if (blocked) return route.fulfill({ status: 503, json: { detail: "unavailable" } });
      return route.fulfill({ json: {
        request_id: "test", trace_id: "test", snapshot: {
          schema_version: "foreign-trade-snapshot.v1", source_id: "foreign_trade_local", source_file: "soho_pp_all_records.json",
          source_sha256: "a".repeat(64), rule_hash: "b".repeat(64), snapshot_id: "c".repeat(64),
          generated_at: "2026-10-20T08:00:00Z", records: 12, period_start: "2026-01-03", period_end: "2026-10-15",
          cohorts: ["raw_material_candidate", "finished_product_candidate", "review_required", "outside_pp_default"].map((id, i) => ({
            id, label: ["原料候选", "制品候选", "待复核", "默认范围外"][i], records: i ? 0 : 12, missing_date: 0,
            missing_buyer: 0, buyer_count: i ? 0 : 1, repeat_buyers: i ? 0 : 1, displayed_buyers: i ? 0 : 1,
            buyers: i ? [] : [buyer], months: i ? [] : buyer.months, countries: [],
          })), limitations: ["机器规则候选，未人工核验。", "局部数据不能代表市场全量。"],
        },
      } });
    }
    return route.fulfill({ status: 404, json: { detail: "synthetic only" } });
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/foreign-trade");
  await expect(page.getByRole("heading", { name: "外贸数据库" })).toBeVisible();
  await expect(page.getByRole("button", { name: "查看记录" })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("foreign-trade-overview.png"), fullPage: true });
  await page.getByRole("button", { name: "查看记录" }).click();
  await expect(page.getByText("SYNTHETIC POLYPROPYLENE RESIN")).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("foreign-trade-desktop.png"), fullPage: true });
  await page.getByRole("searchbox", { name: "搜索当前候选名单" }).fill("not present");
  await expect(page.getByText(/这不代表全量数据中不存在该企业/)).toBeVisible();
  await page.getByRole("button", { name: /制品候选/ }).click();
  await expect(page.getByText("此范围没有可识别的采购方记录。")).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  blocked = true;
  await page.getByRole("button", { name: "刷新快照" }).click();
  await expect(page.getByRole("alert")).toContainText("外贸快照暂不可用");
  await expect(page.getByText("SYNTHETIC BUYER · 测试采购方")).toHaveCount(0);
});
