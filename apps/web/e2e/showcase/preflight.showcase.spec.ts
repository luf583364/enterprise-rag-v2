import { expect, test } from "@playwright/test";

import { attachRuntimeAudit, loginThroughUi, logoutCurrentSession } from "./browser-support";
import { RuntimeAudit } from "./runtime-audit";

test("@preflight real login, identity and core APIs are ready", async ({ page }, testInfo) => {
  const audit = new RuntimeAudit();
  audit.attach(page);
  let primaryFailure = false;

  try {
    const identity = await loginThroughUi(page);
    await expect(page.getByText(identity.username, { exact: false }).first()).toBeVisible();
    await expect(page.getByRole("heading", { name: "系统概览" })).toBeVisible();

    for (const endpoint of ["/healthz", "/readyz", "/api/auth/me"] as const) {
      const response = await page.request.get(endpoint);
      expect(response.status(), `${endpoint} must return HTTP 200`).toBe(200);
    }
  } catch (error) {
    primaryFailure = true;
    throw error;
  } finally {
    await logoutCurrentSession(page).catch(() => undefined);
    await attachRuntimeAudit(testInfo, audit, { assertClean: !primaryFailure });
  }
});
