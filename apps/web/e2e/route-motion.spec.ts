import { expect, test } from "@playwright/test";
import type { Locator, Page } from "@playwright/test";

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
  "report.schedule.manage",
  "business.analytics.execute",
  "model_access.read",
];

interface RouteMotionSample {
  path: string;
  stageWidth: number;
  transform: string | null;
}

async function recordIconPlayback(item: Locator): Promise<void> {
  await item.evaluate((element) => {
    const attribute = "data-icon-animation-iterations";
    element.removeAttribute(attribute);
    function onStart(event: AnimationEvent): void {
      if (!(event.target instanceof SVGElement)) return;
      const icon = event.target.closest("svg");
      if (!icon) return;
      const iterations = [icon, ...icon.querySelectorAll("*")].flatMap((part) => {
        const style = getComputedStyle(part);
        return style.animationName === "none" ? [] : style.animationIterationCount.split(", ");
      });
      element.setAttribute(attribute, iterations.join(","));
      element.removeEventListener("animationstart", onStart);
    }
    // The menu item survives while Vue replaces the SVG to replay its animation.
    element.addEventListener("animationstart", onStart);
  });
}

async function mockWorkspace(page: Page, mustChangePassword = false): Promise<void> {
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
          must_change_password: mustChangePassword,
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
  await expect(page.locator(".main-panel.workspace-card")).toHaveCSS("border-top-left-radius", "20px");
}

test("authentication screens use the same card on desktop and narrow viewports", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.route(url => url.pathname.startsWith("/api/"), route => route.fulfill({ status: 401, json: {} }));
  await page.goto("/login");
  const card = page.locator(".workspace-card.auth-panel");
  await expect(card.getByRole("heading", { name: "登录工作台" })).toBeVisible();
  await expect(card).toHaveCSS("border-top-left-radius", "20px");
  const desktop = await card.boundingBox();
  expect(desktop!.x).toBeGreaterThan(0);
  expect(desktop!.x + desktop!.width).toBeCloseTo(1440, 0);
  expect(desktop!.y + desktop!.height).toBeCloseTo(900, 0);

  await mockWorkspace(page, true);
  await page.setViewportSize({ width: 390, height: 630 });
  await page.goto("/change-password");
  await expect(card.getByRole("heading", { name: "首次登录，请修改密码" })).toBeVisible();
  await expect(card).toHaveCSS("border-top-left-radius", "12px");
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await card.getByRole("button", { name: "保存并重新登录" }).scrollIntoViewIfNeeded();
  await expect(card.getByRole("button", { name: "保存并重新登录" })).toBeInViewport();
});

test("route transitions never move or resize page modules", async ({ page }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.stack ?? error.message));
  await mockWorkspace(page);
  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto("/");
  await expect(page).toHaveURL(/\/$/);
  await expect(page.locator(".home-dashboard")).toBeVisible();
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

test("primary navigation plays semantic icon feedback once and repeats on another click", async ({ page }, testInfo) => {
  await mockWorkspace(page);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto("/");
  const knowledge = page.locator('a.menu-item[href="/knowledge"]');
  await expect(knowledge.locator("path:nth-child(6)")).toHaveCSS("opacity", "0");
  await recordIconPlayback(knowledge);
  await knowledge.focus(); await page.keyboard.press("Enter");
  await expect(knowledge).toHaveAttribute("aria-current", "page");
  await expect(knowledge).toHaveAttribute("data-icon-animation-iterations", /^1(,1)*$/);
  await expect(knowledge.locator("path:nth-child(6)")).toHaveCSS("opacity", "1");
  await expect.poll(() => knowledge.locator(".navigation-icon").evaluate(el => el.getAnimations({ subtree: true }).filter(animation => animation.playState === "running").length)).toBe(0);
  await knowledge.locator(".navigation-icon").evaluate(el => { el.setAttribute("data-before-replay", "true"); });
  await recordIconPlayback(knowledge);
  await knowledge.click();
  await expect(knowledge.locator('[data-before-replay]')).toHaveCount(0);
  await expect(knowledge).toHaveAttribute("data-icon-animation-iterations", /^1(,1)*$/);
  await expect.poll(() => knowledge.locator(".navigation-icon").evaluate(el => el.getAnimations({ subtree: true }).filter(animation => animation.playState === "running").length)).toBe(0);
  await expect(page.getByRole("heading", { name: "可访问知识库", exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("knowledge-selected.png") });

  const icons = ["home", "dialogue", "sales-bi", "logistics-bi", "foreign-trade", "exports", "schedules", "notifications", "data-services", "operations", "organization", "platform"];
  for (const icon of icons) {
    const link = page.locator(`.menu-item:has(.navigation-icon--${icon})`);
    await recordIconPlayback(link);
    await link.click();
    const glyph = link.locator(".navigation-icon");
    await expect(link).toHaveAttribute("data-icon-animation-iterations", /^1(,1)*$/);
    const geometry = await glyph.boundingBox();
    expect(geometry?.width).toBe(18); expect(geometry?.height).toBe(18);
  }
  await expect(knowledge.locator("path:nth-child(6)")).toHaveCSS("opacity", "0");
});

test("reduced motion retains selected book text without movement in the collapsed sidebar", async ({ page }, testInfo) => {
  await mockWorkspace(page);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  const knowledge = page.locator('a.menu-item[href="/knowledge"]');
  await expect(page.locator(".sidebar")).toHaveClass(/collapsed/);
  await knowledge.click();
  await expect(knowledge).toHaveAttribute("aria-current", "page");
  await expect(knowledge.locator("path:nth-child(6)")).toHaveCSS("opacity", "1");
  const reducedAnimations = await knowledge.locator(".navigation-icon").evaluate(el => el.getAnimations({ subtree: true }).map(animation => ({
    type: animation.constructor.name,
    name: (animation as CSSAnimation).animationName,
    property: (animation as CSSTransition).transitionProperty,
    timing: animation.effect?.getTiming(),
  })));
  expect(reducedAnimations).toEqual([]);
  await expect(page.getByRole("heading", { name: "可访问知识库", exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("knowledge-reduced-motion-mobile.png") });
});

test("each secondary menu has its own distinct one-shot icon and repeatable feedback", async ({ page }, testInfo) => {
  await mockWorkspace(page);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.setViewportSize({ width: 1600, height: 1100 });
  await page.goto("/");
  const primaryGlyphs = await page.locator(".menu-item .navigation-icon svg").evaluateAll(elements => elements.map(el => [...el.classList].find(name => /^lucide-.*-icon$/.test(name))));
  let checked = 0;
  for (const group of ["operations", "organization", "platform"]) {
    await page.locator(`#navigation-trigger-${group}`).click();
    const submenu = page.locator(`#navigation-${group}`);
    const links = await submenu.locator(".submenu-item").all();
    for (const link of links) {
      const glyph = link.locator(".submenu-icon svg");
      const identity = await glyph.evaluate(el => [...el.classList].find(name => /^lucide-.*-icon$/.test(name)));
      expect(primaryGlyphs).not.toContain(identity);
      await recordIconPlayback(link);
      await link.click();
      await expect(link).toHaveAttribute("aria-current", "page");
      await expect(link).toHaveAttribute("data-icon-animation-iterations", /^1(,1)*$/);
      const size = await glyph.evaluate(el => ({ width: el.getAttribute("width"), height: el.getAttribute("height") }));
      expect(size).toEqual({ width: "17", height: "17" });
      checked += 1;
    }
    const last = links.at(-1)!;
    const glyph = last.locator(".submenu-icon svg");
    await expect.poll(() => glyph.evaluate(el => el.getAnimations({ subtree: true }).filter(animation => animation.playState === "running").length)).toBe(0);
    await glyph.evaluate(el => el.setAttribute("data-before-replay", "true"));
    await recordIconPlayback(last);
    await last.focus(); await page.keyboard.press("Enter");
    await expect(last.locator("[data-before-replay]")).toHaveCount(0);
    await expect(last).toHaveAttribute("data-icon-animation-iterations", /^1(,1)*$/);
    await expect.poll(() => glyph.evaluate(el => el.getAnimations({ subtree: true }).filter(animation => animation.playState === "running").length)).toBe(0);
    await page.locator(".sidebar").screenshot({ path: testInfo.outputPath(`submenu-${group}.png`) });
  }
  expect(checked).toBe(13);
});

test("secondary icons keep immediate selection without animation under reduced motion", async ({ page }, testInfo) => {
  await mockWorkspace(page);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto("/");
  await page.locator("#navigation-trigger-operations").click();
  const overview = page.locator('#navigation-operations .submenu-item[href="/admin/overview"]');
  await overview.focus(); await page.keyboard.press("Enter");
  await expect(overview).toHaveAttribute("aria-current", "page");
  await expect(overview.locator("svg.lucide-gauge")).toBeVisible();
  expect(await overview.locator("svg").evaluate(el => el.getAnimations({ subtree: true }).length)).toBe(0);
  await page.locator("#navigation-trigger-platform").click();
  const models = page.locator('#navigation-platform .submenu-item[href="/admin/model-config"]');
  await models.focus(); await page.keyboard.press("Enter");
  await expect(models).toHaveAttribute("aria-current", "page");
  await expect(models.locator("svg.lucide-sliders-horizontal")).toBeVisible();
  expect(await models.locator("svg").evaluate(el => el.getAnimations({ subtree: true }).length)).toBe(0);
  await page.locator(".sidebar").screenshot({ path: testInfo.outputPath("models-reduced-motion.png") });
});

declare global {
  interface Window {
    __routeMotionSamples?: RouteMotionSample[];
  }
}
