import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

const CAPABILITIES = [
  "identity.user.read",
  "authorization.grant.read",
  "knowledge.query.execute",
  "knowledge.kb.read",
  "system.platform.manage",
  "system.runtime.read",
  "system.audit.read",
  "system.badcase.manage",
  "system.data_policy.read",
  "system.entity_registry.read",
  "report.read",
  "report.export",
];

interface RouteMotionSample {
  path: string;
  stageWidth: number;
  transform: string | null;
}

async function mockWorkspace(page: Page): Promise<void> {
  await page.addInitScript(() => {
    window.localStorage.setItem("enterprise-rag-v2:session-present", "1");
  });
  await page.route("**/*", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (!path.startsWith("/api/")) {
      await route.fallback();
      return;
    }
    if (path === "/api/auth/me/access-context") {
      await route.fulfill({
        json: {
          user_id: "user-motion-e2e",
          status: "ACTIVE",
          roles: [],
          capabilities: CAPABILITIES,
          authorization_revision: 1,
        },
      });
      return;
    }
    if (path === "/api/auth/me") {
      await route.fulfill({
        json: {
          user_id: "user-motion-e2e",
          username: "motion-tester",
          display_name: "动效测试用户",
          email: null,
          department: "IT",
          primary_department_id: null,
          primary_department: null,
          phone: null,
          position: null,
          timezone: "Asia/Shanghai",
          language: "zh-CN",
          role: "admin",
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
    if (path === "/api/auth/me/preferences") {
      await route.fulfill({
        json: { default_kb_id: null, page_size: 20, streaming_output: true, updated_at: null },
      });
      return;
    }
    if (path === "/api/admin/overview") {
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
      return;
    }
    if (path === "/api/business/analytics/capabilities") {
      await route.fulfill({ json: { recommended_questions: [] } });
      return;
    }
    if (path === "/api/knowledge-bases/accessible") {
      await route.fulfill({ json: {
        schema_version: "readable-knowledge-base-catalog.v1",
        authorization_revision: 1, evaluated_at: "2026-09-11T08:00:00+08:00",
        authorization_revalidate_at: null, catalog_visibility: "granted",
        knowledge_bases: [], unavailable_count: 0,
      } });
      return;
    }
    if (path === "/api/report-notifications") {
      await route.fulfill({ json: { items: [], unread_count: 0 } });
      return;
    }
    if (["/api/sessions", "/api/knowledge-bases"].includes(path)) {
      await route.fulfill({ json: [] });
      return;
    }
    await route.fulfill({ status: 404, json: { detail: "E2E_API_NOT_CONFIGURED" } });
  });
}

async function beginMotionSampling(page: Page): Promise<void> {
  await page.evaluate(() => {
    const samples: RouteMotionSample[] = [];
    const endAt = performance.now() + 560;
    window.__routeMotionSamples = samples;

    const sample = () => {
      const stage = document.querySelector<HTMLElement>(".route-stage");
      const routeRoot = stage?.firstElementChild;
      if (stage) {
        samples.push({
          path: window.location.pathname,
          stageWidth: stage.getBoundingClientRect().width,
          transform: routeRoot ? getComputedStyle(routeRoot).transform : null,
        });
      }
      if (performance.now() < endAt) requestAnimationFrame(sample);
    };
    requestAnimationFrame(sample);
  });
}

async function assertStableMotion(page: Page): Promise<void> {
  await page.waitForTimeout(600);
  const samples = await page.evaluate(() => window.__routeMotionSamples ?? []);
  const renderedSamples = samples.filter((sample) => sample.transform !== null);
  const widths = new Set(samples.map((sample) => sample.stageWidth.toFixed(3)));

  expect(renderedSamples.length).toBeGreaterThan(0);
  expect(renderedSamples.every((sample) => sample.transform === "none")).toBe(true);
  expect(widths.size).toBe(1);
}

test("route transitions never move or resize page modules", async ({ page }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.stack ?? error.message));
  await mockWorkspace(page);
  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto("/");
  await expect(page).toHaveURL(/\/$/);
  await page.waitForTimeout(500);
  expect(pageErrors).toEqual([]);
  const initialRender = await page.evaluate(() => ({
      appShells: document.querySelectorAll(".app-shell").length,
      routeStages: document.querySelectorAll(".route-stage").length,
      routeRoots: document.querySelector(".route-stage")?.children.length ?? -1,
      bodyText: document.body.textContent?.trim().slice(0, 80) ?? "",
      title: document.title,
      appMarkup: document.querySelector("#app")?.innerHTML.slice(0, 240) ?? "missing #app",
    }));
  expect(initialRender, JSON.stringify(initialRender)).toMatchObject({
    appShells: 1,
    routeStages: 1,
    routeRoots: 1,
  });
  await expect(page.locator(".home-dashboard")).toBeVisible();

  for (const target of ["/dialogue", "/", "/knowledge", "/"] as const) {
    await beginMotionSampling(page);
    await page.locator(`a.menu-item[href="${target}"]`).click();
    await expect(page).toHaveURL(new RegExp(`${target === "/" ? "/$" : `${target}$`}`));
    await assertStableMotion(page);
    expect(pageErrors).toEqual([]);
  }

  await page.locator(".menu-trigger").first().click();
  await beginMotionSampling(page);
  await page.locator(".navigation-submenu .submenu-item").first().click();
  await expect(page).toHaveURL(/\/admin\/overview$/);
  await assertStableMotion(page);
  expect(pageErrors).toEqual([]);

  await beginMotionSampling(page);
  await page.locator('a.menu-item[href="/"]').click();
  await expect(page).toHaveURL(/\/$/);
  await assertStableMotion(page);
  expect(pageErrors).toEqual([]);
});

declare global {
  interface Window {
    __routeMotionSamples?: RouteMotionSample[];
  }
}
