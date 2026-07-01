import { expect, test } from "@playwright/test";

test("chat shell renders the three-column release UI", async ({ page }) => {
  await page.goto("/");

  await expect(page.getByRole("heading", { name: "enterprise-rag-v2" })).toBeVisible();
  await expect(page.getByLabel("kb_id")).toBeVisible();
  await expect(page.getByRole("button", { name: "default" })).toBeVisible();
  await expect(page.locator("textarea")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Trace" })).toBeVisible();
});
