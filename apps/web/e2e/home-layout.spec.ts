import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

async function mockKnowledgeViewer(page: Page): Promise<void> {
  await page.addInitScript(() => {
    window.localStorage.setItem("enterprise-rag-v2:session-present", "1");
  });
  await page.route("**/*", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (!path.startsWith("/api/")) {
      await route.fallback();
      return;
    }
    if (path === "/api/auth/me") {
      await route.fulfill({
        json: {
          user_id: "home-layout-viewer",
          username: "zhangsan",
          display_name: "张三",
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
          user_id: "home-layout-viewer",
          status: "ACTIVE",
          roles: ["viewer"],
          capabilities: ["knowledge.kb.read", "knowledge.query.execute", "report.read"],
          authorization_revision: 7,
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
    if (path === "/api/knowledge-bases/accessible") {
      await route.fulfill({
        json: {
          schema_version: "readable-knowledge-base-catalog.v1",
          authorization_revision: 7,
          evaluated_at: "2026-09-01T08:00:00+08:00",
          authorization_revalidate_at: null,
          knowledge_bases: [
            {
              kb_id: "kb-hr",
              name: "人力资源与行政制度知识库",
              description: "",
              business_domains: ["hr"],
              entity_types: ["policy"],
              active_release_id: "release-hr",
              release_ready_at: "2026-09-01T08:00:00+08:00",
              published_document_count: 13,
              grant_sources: ["department"],
            },
          ],
          unavailable_count: 0,
        },
      });
      return;
    }
    await route.fulfill({ json: [] });
  });
}

test("home modules use the wide canvas and collapse cleanly", async ({ page }) => {
  await mockKnowledgeViewer(page);
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.goto("/");

  await expect(page.getByRole("heading", { name: "工作台", exact: true })).toBeVisible();
  await expect(page.getByText("您好，张三", { exact: true })).toBeVisible();
  const content = page.locator(".home-content");
  const recent = page.locator(".recent-card");
  const knowledge = page.locator(".knowledge-card");
  await expect(page.getByRole("button", { name: "进入对话上传", exact: true })).toBeVisible();
  await expect(knowledge.getByText("人力资源与行政制度知识库")).toBeVisible();

  const desktop = await Promise.all([
    content.boundingBox(),
    recent.boundingBox(),
    knowledge.boundingBox(),
  ]);
  expect(desktop.every(Boolean)).toBe(true);
  expect(desktop[0]!.width).toBeGreaterThan(1400);
  expect(desktop[1]!.x + desktop[1]!.width).toBeLessThan(desktop[2]!.x);
  expect(desktop[1]!.width).toBeGreaterThan(desktop[2]!.width);
  expect(desktop[2]!.y).toBeLessThan(desktop[1]!.y);
  expect(desktop[2]!.x + desktop[2]!.width).toBeLessThanOrEqual(desktop[0]!.x + desktop[0]!.width + 1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(1920);

  await page.setViewportSize({ width: 900, height: 900 });
  const compact = await Promise.all([recent.boundingBox(), knowledge.boundingBox()]);
  expect(compact.every(Boolean)).toBe(true);
  expect(compact[1]!.y).toBeGreaterThan(compact[0]!.y + compact[0]!.height);
  expect(compact[0]!.width).toBeCloseTo(compact[1]!.width, 0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(900);
});
