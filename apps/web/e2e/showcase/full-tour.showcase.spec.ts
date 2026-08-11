import { expect, test } from "@playwright/test";

import {
  attachRuntimeAudit,
  captureScene,
  loginThroughUi,
  logoutCurrentSession,
  presentScene,
} from "./browser-support";
import { RuntimeAudit } from "./runtime-audit";
import { SHOWCASE_SCENES } from "./scenes";

test("@tour every registered showcase route has an honest visible state", async ({
  page,
}, testInfo) => {
  test.slow();
  const audit = new RuntimeAudit();
  audit.attach(page);
  let primaryFailure = false;

  try {
    await loginThroughUi(page);
    for (const scene of SHOWCASE_SCENES) {
      if (scene.route === "/login") continue;
      await presentScene(page, scene);
      if (scene.route === "/admin/dictionaries") {
        await expect(page.getByRole("heading", { name: "数据字典尚未接入运行时" })).toBeVisible();
      }
      if (scene.route === "/admin/model-config") {
        await expect(page.getByRole("heading", { name: "模型配置尚未接入运行时" })).toBeVisible();
      }
      await captureScene(page, testInfo, scene);
    }
  } catch (error) {
    primaryFailure = true;
    throw error;
  } finally {
    await logoutCurrentSession(page).catch(() => undefined);
    await attachRuntimeAudit(testInfo, audit, { assertClean: !primaryFailure });
  }
});
