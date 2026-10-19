import { expect, test, type Page } from "@playwright/test";

async function mockRoles(page: Page, options: { enabled?: boolean; members?: number; conflict?: boolean } = {}) {
  const enabled = options.enabled ?? true;
  let archived = false, deleted = false, version = 1;
  const writes: string[] = [];
  const role = () => ({
    id: "custom-role", key: "archive.test", name: "归档测试角色", description: "合成数据，仅验证界面操作",
    type: "CUSTOM", status: "DISABLED", protected: false, version, capability_count: 0,
    member_count: options.members ?? 0, created_by: "synthetic", created_at: "2026-10-19T00:00:00Z", updated_at: "2026-10-19T00:00:00Z",
    archived_at: archived ? "2026-10-19T01:00:00Z" : null,
    actions: {
      archive: { allowed: enabled && !archived }, restore: { allowed: enabled && archived },
      delete: { allowed: enabled && archived && !options.members, reason: options.members ? "仍有成员分配，请在成员页撤销全部分配后删除。" : null },
    },
  });
  await page.addInitScript(() => {
    localStorage.setItem("enterprise-rag-v2:session-present", "1");
    localStorage.setItem("dhe.color-theme", "violet");
  });
  await page.route("**/*", async route => {
    const url = new URL(route.request().url()), path = url.pathname;
    if (!path.startsWith("/api/")) return route.fallback();
    if (path === "/api/auth/me") return route.fulfill({ json: { user_id: "synthetic", username: "role-tester", role: "admin", status: "ACTIVE", must_change_password: false } });
    if (path === "/api/auth/me/access-context") return route.fulfill({ json: { user_id: "synthetic", status: "ACTIVE", capabilities: ["system.platform.manage", "identity.role.assign"], authorization_revision: version, roles: [] } });
    if (path === "/api/auth/me/preferences") return route.fulfill({ json: { default_kb_id: null } });
    if (path === "/api/sessions") return route.fulfill({ json: [] });
    if (path === "/api/admin/capabilities") return route.fulfill({ json: [] });
    if (path === "/api/admin/roles") return route.fulfill({ json: { archive_enabled: enabled, items: !deleted && archived === (url.searchParams.get("archived") === "true") ? [role()] : [] } });
    if (path === "/api/admin/roles/custom-role" && route.request().method() === "GET") return route.fulfill({ json: role() });
    if (path === "/api/admin/roles/custom-role/capabilities") return route.fulfill({ json: { role: role(), capabilities: [] } });
    if (path === "/api/admin/roles/custom-role/users") return route.fulfill({ json: { items: [], total: 0 } });
    if (path.startsWith("/api/admin/roles/custom-role")) {
      const operation = route.request().method() === "DELETE" ? "delete" : path.split("/").pop()!;
      writes.push(operation);
      if (options.conflict && operation === "delete") return route.fulfill({ status: 409, json: { detail: { code: "ROLE_VERSION_CONFLICT", message: "角色已被其他管理员修改，请关闭后重新确认。" } } });
      version++;
      if (operation === "archive") archived = true;
      if (operation === "restore") archived = false;
      if (operation === "delete") { deleted = true; return route.fulfill({ status: 204 }); }
      return route.fulfill({ json: role() });
    }
    return route.fulfill({ status: 404, json: {} });
  });
  return writes;
}

async function choose(page: Page, label: string) {
  await page.getByRole("button", { name: "更多操作", exact: true }).click();
  await page.getByRole("menuitem", { name: label, exact: true }).click();
}

async function archive(page: Page) {
  await choose(page, "归档角色");
  const dialog = page.getByRole("dialog", { name: "归档角色" });
  await dialog.getByLabel("操作原因").fill("清理不再使用的角色");
  await dialog.getByRole("button", { name: "归档角色", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await page.getByRole("button", { name: "归档角色", exact: true }).click();
  await expect(page.getByRole("heading", { name: "归档测试角色", exact: true })).toBeVisible();
}

test("archive view restores a disabled role and deletes only after explicit key confirmation", async ({ page }, testInfo) => {
  const writes = await mockRoles(page);
  await page.goto("/admin/roles");
  await archive(page);
  await choose(page, "恢复角色");
  const restore = page.getByRole("dialog", { name: "恢复角色" });
  await expect(restore).toContainText("仍为停用状态");
  await restore.getByLabel("操作原因").fill("恢复角色供后续使用");
  await restore.getByRole("button", { name: "恢复角色", exact: true }).click();
  await expect(restore).toHaveCount(0);
  await page.getByRole("button", { name: "返回角色列表" }).click();
  await expect(page.getByRole("heading", { name: "归档测试角色", exact: true })).toBeVisible();
  await archive(page);
  await choose(page, "删除角色");
  const dialog = page.getByRole("dialog", { name: "删除角色" });
  await expect(dialog.getByLabel("操作原因")).toBeFocused();
  await dialog.getByLabel("操作原因").fill("确认清理归档角色");
  await expect(dialog.getByRole("button", { name: "删除角色", exact: true })).toBeDisabled();
  await dialog.getByLabel("输入角色 key 确认删除").fill("wrong.key");
  await expect(dialog.getByRole("button", { name: "删除角色", exact: true })).toBeDisabled();
  await dialog.getByLabel("输入角色 key 确认删除").fill("archive.test");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  await expect(dialog.getByRole("button", { name: "删除角色", exact: true })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(dialog.getByRole("button", { name: "关闭角色操作" })).toBeFocused();
  await page.screenshot({ path: testInfo.outputPath("archive-delete-confirm.png") });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await expect(dialog.getByRole("button", { name: "删除角色", exact: true })).toBeInViewport();
  expect(await dialog.locator("h2").evaluate(el => {
    const box = el.getBoundingClientRect();
    return el.contains(document.elementFromPoint(box.left + 2, box.top + box.height / 2));
  })).toBe(true);
  await page.screenshot({ path: testInfo.outputPath("archive-delete-mobile.png") });
  await dialog.getByRole("button", { name: "删除角色", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "归档测试角色", exact: true })).toHaveCount(0);
  expect(writes).toEqual(["archive", "restore", "archive", "delete"]);
});

test("archived roles with assignments explain why deletion is blocked", async ({ page }) => {
  const writes = await mockRoles(page, { members: 1 });
  await page.goto("/admin/roles"); await archive(page);
  await page.getByRole("button", { name: "更多操作", exact: true }).click();
  const item = page.getByRole("menuitem", { name: /删除角色/ });
  await expect(item).toBeDisabled();
  await expect(item).toContainText("撤销全部分配");
  expect(writes).toEqual(["archive"]);
});

test("feature rollback hides archive controls and retains ordinary role management", async ({ page }) => {
  await mockRoles(page, { enabled: false });
  await page.goto("/admin/roles");
  await expect(page.getByRole("heading", { name: "归档测试角色", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "归档角色", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "更多操作", exact: true }).click();
  await expect(page.getByRole("menuitem", { name: "归档角色", exact: true })).toHaveCount(0);
  await expect(page.getByRole("menuitem", { name: "编辑角色", exact: true })).toBeVisible();
});

test("a stale deletion keeps the role and displays the conflict inside the confirmation", async ({ page }) => {
  await mockRoles(page, { conflict: true });
  await page.goto("/admin/roles"); await archive(page); await choose(page, "删除角色");
  const dialog = page.getByRole("dialog", { name: "删除角色" });
  await dialog.getByLabel("操作原因").fill("确认清理归档角色");
  await dialog.getByLabel("输入角色 key 确认删除").fill("archive.test");
  await dialog.getByRole("button", { name: "删除角色", exact: true }).click();
  await expect(dialog.getByRole("alert")).toContainText("重新确认");
  await expect(page.getByRole("heading", { name: "归档测试角色", exact: true })).toBeVisible();
});
