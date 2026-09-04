import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

async function mockAuthenticatedUser(page: Page): Promise<void> {
  await page.route("**/api/auth/me", async (route) => {
    await route.fulfill({
      json: {
        user_id: "user-e2e",
        username: "tester",
        display_name: "测试用户",
        email: null,
        department: "IT",
        phone: null,
        position: null,
        timezone: "Asia/Shanghai",
        language: "zh-CN",
        role: "admin",
        is_active: true,
        must_change_password: false,
        failed_login_count: 0,
        locked_until: null,
        last_login_at: null,
        created_at: null,
        updated_at: null,
      },
    });
  });
}

test("unauthenticated users land on the secure workspace sign-in", async ({ page }) => {
  await page.goto("/");

  await expect(page).toHaveURL(/\/login\?redirect=(%2F|\/)$/);
  await expect(page.getByRole("heading", { name: "登录工作台" })).toBeVisible();
  await expect(page.getByLabel("账号", { exact: true })).toBeVisible();
  await expect(page.getByLabel("密码", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "进入工作台" })).toBeDisabled();
  await expect(page.getByText("经营分析", { exact: true })).toBeVisible();
  await expect(page.getByText("知识检索", { exact: true })).toBeVisible();
  await expect(page.getByText("受控访问", { exact: true })).toBeVisible();
});

test("knowledge-only HR users see personalized guidance without sales claims", async ({ page }) => {
  await page.addInitScript(() => {
    window.localStorage.setItem("enterprise-rag-v2:session-present", "1");
  });
  let analyticsCapabilityRequests = 0;
  await page.route("**/*", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (!path.startsWith("/api/")) {
      await route.fallback();
      return;
    }
    if (path === "/api/auth/me") {
      await route.fulfill({
        json: {
          user_id: "hr-viewer-e2e",
          username: "hr-viewer",
          display_name: "人事用户",
          email: null,
          department: "人事部",
          primary_department_id: "department-hr",
          primary_department: {
            department_id: "department-hr",
            department_code: "hr",
            display_name: "人事部",
          },
          phone: null,
          position: null,
          timezone: "Asia/Shanghai",
          language: "zh-CN",
          role: "viewer",
          status: "ACTIVE",
          is_active: true,
          status_changed_at: null,
          status_changed_by: null,
          must_change_password: false,
          failed_login_count: 0,
          locked_until: null,
          last_login_at: null,
          created_at: null,
          updated_at: null,
        },
      });
      return;
    }
    if (path === "/api/auth/me/access-context") {
      await route.fulfill({
        json: {
          user_id: "hr-viewer-e2e",
          status: "ACTIVE",
          roles: ["viewer"],
          capabilities: ["knowledge.kb.read", "knowledge.query.execute", "report.read"],
          authorization_revision: 1,
        },
      });
      return;
    }
    if (path === "/api/business/analytics/capabilities") {
      analyticsCapabilityRequests += 1;
      await route.fulfill({ status: 403, json: { detail: "CAPABILITY_DENIED" } });
      return;
    }
    if (path === "/api/auth/me/preferences") {
      await route.fulfill({
        json: { default_kb_id: null, page_size: 20, streaming_output: true, updated_at: null },
      });
      return;
    }
    await route.fulfill({ json: [] });
  });

  await page.goto("/dialogue");

  await expect(page.getByRole("heading", { name: "从人事部已授权知识开始" })).toBeVisible();
  await expect(page.getByText("人事部 · 已授权知识查询", { exact: true })).toBeVisible();
  await expect(page.getByLabel("输入对话问题")).toHaveAttribute(
    "placeholder",
    "输入想了解的知识问题，或上传资料开始...",
  );
  await expect(page.getByText(/销售|订单|经营数据/)).toHaveCount(0);
  expect(analyticsCapabilityRequests).toBe(0);
});

test("shared dropdown renders the governed dialogue choices and supports keyboard selection", async ({
  page,
}) => {
  await mockAuthenticatedUser(page);
  await page.route("**/api/auth/me/preferences", async (route) => {
    await route.fulfill({
      json: { default_kb_id: null, page_size: 20, streaming_output: true, updated_at: null },
    });
  });
  await page.route("**/api/knowledge-bases", async (route) => {
    await route.fulfill({
      json: [
        {
          kb_id: "kb-e2e",
          name: "测试知识库",
          collection_name: "kb_e2e",
          created_at: null,
          updated_at: null,
        },
      ],
    });
  });
  await page.route("**/api/business/analytics/capabilities", async (route) => {
    await route.fulfill({ json: { recommended_questions: [] } });
  });

  await page.goto("/dialogue");

  const queryMode = page.getByRole("combobox", { name: "查询方式" });
  await expect(queryMode).toHaveText(/自动判断/);
  await queryMode.click();
  const selectedOption = page.getByRole("option", { name: "自动判断" });
  await expect(selectedOption).toHaveAttribute("aria-selected", "true");
  await expect(selectedOption.locator("svg")).toBeVisible();

  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(queryMode).toHaveText(/经营数据/);
  await expect(page.getByRole("listbox", { name: "查询方式" })).toHaveCount(0);
});

test("workspace identity actions belong to home instead of the observability console", async ({ page }) => {
  await mockAuthenticatedUser(page);
  await page.route("**/api/admin/overview", async (route) => {
    await route.fulfill({
      json: {
        metrics: [],
        trend: [],
        routeShare: [],
        anomalies: [],
        pendingBadCases: [],
        kbHealth: [],
      },
    });
  });

  await page.goto("/");

  const homeTopbar = page.locator(".home-topbar");
  await expect(homeTopbar.getByLabel("账户操作")).toBeVisible();
  await expect(homeTopbar.getByRole("button", { name: "系统设置" })).toBeVisible();
  await expect(homeTopbar.getByRole("button", { name: /测试用户/ })).toBeVisible();
  await expect(homeTopbar.getByRole("button", { name: /退出/ })).toBeVisible();

  await page.goto("/admin/overview");

  await expect(page.getByRole("heading", { name: "总览" })).toBeVisible();
  await expect(page.locator(".ai-console .main > header.topbar")).toHaveCount(0);
});

test("comparison request cards keep long identifiers readable without overlap", async ({ page }) => {
  await mockAuthenticatedUser(page);
  await page.setViewportSize({ width: 1920, height: 1080 });

  const longRequestId = "req-5f2f99-82ff-4a84-b509-a4660162a7c5-with-an-extra-long-unbroken-suffix";
  const record = {
    schema_version: "execution-evidence-comparison.v1",
    comparison_id: "comparison-e2e-long-id",
    request_ref: { request_id: longRequestId },
    capability_ids: ["knowledge_search_with_a_long_capability_identifier"],
    legacy: { result_status: "completed" },
    v1: { result_status: "completed" },
    comparability: "comparable",
    verdict: "expected_governance_delta",
    dimensions: [
      { dimension: "lineage", outcome: "match", reason_codes: ["LINEAGE_MATCH"] },
      {
        dimension: "evidence_governance",
        outcome: "expected_governance_delta",
        reason_codes: ["V1_EVIDENCE_GOVERNANCE_APPLIED"],
      },
    ],
    graph_ref: null,
    graph_hash: null,
    restricted_replay_ref: null,
    latency_delta_ms: 17,
    created_at: "2026-07-22T10:30:00Z",
    expires_at: "2026-08-21T10:30:00Z",
  };

  await page.route("**/api/observability/queries?*", async (route) => {
    await route.fulfill({ json: [] });
  });
  await page.route("**/api/admin/execution-evidence-comparisons**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/summary")) {
      await route.fulfill({
        json: {
          schema_version: "execution-evidence-comparison-summary.v1",
          total: 1,
          comparable: 1,
          match: 0,
          expected_governance_delta: 1,
          mismatch: 0,
          incomplete: 0,
          comparison_error: 0,
          data_control_blocks: 0,
          match_rate: 1,
          p95_latency_delta_ms: 17,
          updated_at: "2026-07-22T10:30:00Z",
        },
      });
      return;
    }
    if (url.pathname.endsWith("/graph")) {
      await route.fulfill({ status: 404, json: { detail: "graph unavailable" } });
      return;
    }
    if (url.pathname.endsWith(`/${record.comparison_id}`)) {
      await route.fulfill({ json: record });
      return;
    }
    await route.fulfill({
      json: {
        schema_version: "execution-evidence-comparison-page.v1",
        items: [record],
        page: 1,
        page_size: 10,
        total: 1,
        pages: 1,
      },
    });
  });

  await page.goto("/admin/traces");
  await page.getByRole("button", { name: "能力对比", exact: true }).click();

  const card = page.locator(".request-list-panel .row").first();
  const verdict = card.locator(".verdict");
  const requestIdentity = card.locator(".request-identity");
  const requestId = card.locator(".request-id");

  await expect(requestId).toHaveText(longRequestId);
  await expect(card.getByText("knowledge_search_with_a_long_capability_identifier")).toBeVisible();

  const layout = await card.evaluate((element) => {
    const verdictElement = element.querySelector<HTMLElement>(".verdict");
    const identityElement = element.querySelector<HTMLElement>(".request-identity");
    const idElement = element.querySelector<HTMLElement>(".request-id");
    if (!verdictElement || !identityElement || !idElement) throw new Error("request card sections missing");
    const verdictBox = verdictElement.getBoundingClientRect();
    const identityBox = identityElement.getBoundingClientRect();
    const idStyle = getComputedStyle(idElement);
    return {
      noHorizontalOverflow: element.scrollWidth <= element.clientWidth + 1,
      identityBelowVerdict: identityBox.top >= verdictBox.bottom,
      whiteSpace: idStyle.whiteSpace,
      overflowWrap: idStyle.overflowWrap,
    };
  });

  expect(layout).toEqual({
    noHorizontalOverflow: true,
    identityBelowVerdict: true,
    whiteSpace: "normal",
    overflowWrap: "anywhere",
  });
  await expect(verdict).toBeVisible();
  await expect(requestIdentity).toBeVisible();
});
