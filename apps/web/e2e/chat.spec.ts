import { expect, test } from "@playwright/test";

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
