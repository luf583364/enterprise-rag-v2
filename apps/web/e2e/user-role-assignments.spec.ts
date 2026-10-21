import { expect, test, type Page } from "@playwright/test";
import type { RoleSummary, UserRoleAssignmentSummary } from "../src/types/authorization";

async function mockAssignments(page: Page, options: { blocker?: string; conflict?: boolean; previewFails?: boolean; manage?: boolean; losePermission?: boolean } = {}) {
  const stamp = "2026-10-19T00:00:00Z";
  const role = (id: string, name: string, extra: Partial<RoleSummary> = {}): RoleSummary => ({
    id, key: id, name, description: "合成测试角色", type: "CUSTOM", status: "ACTIVE", protected: false,
    version: 3, capability_count: 1, member_count: 1, created_by: "synthetic", created_at: stamp, updated_at: stamp, ...extra,
  });
  const catalog = [
    role("viewer", "只读用户", { type: "BUILTIN", protected: true }),
    role("old.custom", "????????", { status: "DISABLED", archived_at: stamp, version: 7 }),
    role("sales.reader", "销售查询员"), role("disabled.role", "停用角色", { status: "DISABLED" }),
  ];
  let assigned = [catalog[0], catalog[1]];
  const assignment = (item: RoleSummary): UserRoleAssignmentSummary => ({
    assignment_id: `assignment-${item.id}`, user_id: "person", role: item, valid_from: null, valid_until: null,
    effective: item.status === "ACTIVE" && !item.archived_at, assigned_by: "synthetic", reason: "测试分配", created_at: stamp, updated_at: stamp,
  });
  const writes: { method: string; role: string; payload: Record<string, unknown> }[] = [];
  const reads: string[] = [];
  let revision = 1;
  await page.addInitScript(() => {
    localStorage.setItem("enterprise-rag-v2:session-present", "1");
    localStorage.setItem("dhe.color-theme", "violet");
  });
  await page.route("**/*", async route => {
    const path = new URL(route.request().url()).pathname, method = route.request().method();
    if (!path.startsWith("/api/")) return route.fallback();
    if (method === "GET") reads.push(path);
    if (path === "/api/auth/me") return route.fulfill({ json: { user_id: "synthetic", username: "tester", display_name: "测试管理员", role: "admin", status: "ACTIVE", must_change_password: false } });
    if (path === "/api/auth/me/access-context") return route.fulfill({ json: {
      user_id: "synthetic", status: "ACTIVE", roles: [], authorization_revision: revision,
      capabilities: ["identity.user.read", ...(options.manage === false || (options.losePermission && writes.length) ? [] : ["system.platform.manage", "identity.role.assign"])],
    } });
    if (path === "/api/auth/me/preferences") return route.fulfill({ json: { default_kb_id: null } });
    if (path === "/api/sessions") return route.fulfill({ json: [] });
    if (path === "/api/admin/users") return route.fulfill({ json: {
      items: [{ user_id: "person", username: "test-person", display_name: "测试人员", email: "person@example.invalid", role: "viewer", status: "ACTIVE", is_active: true,
        primary_department: null, primary_department_id: null, must_change_password: false, locked_until: null, last_login_at: stamp,
        roles: assigned.filter(item => assignment(item).effective), role_assignments: assigned.map(assignment),
        actions: Object.fromEntries(["edit", "reset_password", "deactivate", "reactivate", "archive", "restore", "purge"].map(key => [key, { allowed: false, reason: "测试权限" }])),
      }], total: 1, page: 1, page_size: 50, status_counts: { active: 1, disabled: 0, archived: 0 }, active_admin_count: 1, locked_count: 0,
    } });
    if (path === "/api/admin/roles") return route.fulfill({ json: { items: catalog.filter(item => !item.archived_at) } });
    if (path.startsWith("/api/admin/roles/")) {
      const item = catalog.find(item => item.id === path.split("/").pop());
      return route.fulfill({ status: item ? 200 : 404, json: item ?? {} });
    }
    const base = "/api/admin/users/person/roles";
    if (path === base && method === "GET") return route.fulfill({ json: { user_id: "person", status: "ACTIVE", assignments: assigned.map(assignment), roles: assigned.filter(item => assignment(item).effective), capabilities: [], authorization_revision: revision, compatibility_role: "viewer" } });
    if (path.endsWith("/change-preview")) {
      if (options.previewFails) return route.fulfill({ status: 503, json: { detail: "影响预览暂不可用" } });
      return route.fulfill({ json: { allowed: !options.blocker, affected_users: 1, active_users: 1, inactive_users: 0, added_capabilities: [], removed_capabilities: [], affects_platform_manager: options.blocker === "LAST_PLATFORM_MANAGER", blockers: options.blocker ? [{ code: options.blocker, message: options.blocker }] : [] } });
    }
    if (path.startsWith(base) && (method === "POST" || method === "DELETE")) {
      const payload = route.request().postDataJSON() as Record<string, unknown>;
      const id = method === "POST" ? String(payload.role_id) : path.split("/").pop()!;
      writes.push({ method, role: id, payload });
      if (options.conflict) {
        const item = catalog.find(item => item.id === id)!; item.version++;
        return route.fulfill({ status: 409, json: { detail: { code: "ROLE_VERSION_CONFLICT", message: "角色版本已变化" } } });
      }
      const item = catalog.find(item => item.id === id)!;
      assigned = method === "POST" ? [...assigned, item] : assigned.filter(item => item.id !== id);
      revision++;
      return route.fulfill({ json: assignment(item) });
    }
    return route.fulfill({ status: 404, json: {} });
  });
  return { writes, reads };
}

async function open(page: Page) {
  await page.goto("/admin/users");
  await page.getByRole("button", { name: "管理测试人员的角色" }).click();
  const dialog = page.getByRole("dialog", { name: "测试人员的角色分配" });
  await expect(dialog.getByRole("button", { name: "移除角色 old.custom", exact: true })).toBeVisible();
  return dialog;
}

test("personnel role manager revokes an archived assignment by stable key and refreshes the directory", async ({ page }, info) => {
  const { writes, reads } = await mockAssignments(page);
  const dialog = await open(page);
  await expect(dialog.getByRole("button", { name: "关闭角色分配" })).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(dialog.getByRole("button", { name: "完成", exact: true })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(dialog.getByRole("button", { name: "关闭角色分配" })).toBeFocused();
  await expect(dialog.getByRole("row", { name: /old.custom/ })).toContainText("已归档");
  expect(reads).toContain("/api/admin/roles/old.custom");
  await dialog.getByRole("button", { name: "移除角色 old.custom", exact: true }).click();
  await expect(dialog.getByRole("button", { name: "确认移除" })).toBeDisabled();
  await dialog.getByLabel("操作原因").fill("撤销不再需要的分配");
  await expect(dialog).toContainText("角色定义保留");
  await page.screenshot({ path: info.outputPath("person-role-confirm.png") });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await expect(dialog.getByRole("button", { name: "确认移除" })).toBeInViewport();
  expect(await dialog.locator("h2").evaluate(el => {
    const rect = el.getBoundingClientRect();
    return el.contains(document.elementFromPoint(rect.left + 2, rect.top + rect.height / 2));
  })).toBe(true);
  await page.screenshot({ path: info.outputPath("person-role-mobile.png") });
  await dialog.getByRole("button", { name: "确认移除" }).click();
  await expect(dialog.getByRole("row", { name: /old.custom/ })).toHaveCount(0);
  await dialog.getByRole("button", { name: "完成", exact: true }).click();
  await expect(page.locator('.role-badge[title^="old.custom"]')).toHaveCount(0);
  await expect(page.locator('.role-badge[title="viewer"]')).toBeVisible();
  await expect(page.getByRole("button", { name: "管理测试人员的角色" })).toBeFocused();
  expect(writes).toEqual([{ method: "DELETE", role: "old.custom", payload: { expected_role_version: 7, reason: "撤销不再需要的分配" } }]);
  expect(reads.filter(path => path === "/api/admin/users").length).toBeGreaterThan(1);
});

test("role picker offers only available active roles and adds through the existing assignment API", async ({ page }) => {
  const { writes } = await mockAssignments(page);
  const dialog = await open(page);
  await dialog.getByRole("combobox", { name: "选择待添加角色" }).click();
  await expect(page.getByRole("option")).toHaveCount(1);
  await page.getByRole("option", { name: /销售查询员/ }).click();
  await expect(dialog.getByRole("button", { name: "添加角色", exact: true })).toBeDisabled();
  await dialog.getByLabel("操作原因").fill("分配销售查询职责");
  await dialog.getByRole("button", { name: "添加角色", exact: true }).click();
  await expect(dialog.getByRole("row", { name: /sales.reader/ })).toContainText("生效中");
  await dialog.getByRole("button", { name: "完成", exact: true }).click();
  await expect(page.locator('.role-badge[title="sales.reader"]')).toBeVisible();
  expect(writes).toEqual([{ method: "POST", role: "sales.reader", payload: { role_id: "sales.reader", expected_role_version: 3, reason: "分配销售查询职责", valid_from: null, valid_until: null } }]);
});

test("assignment validity uses the shared calendar and rejects an inverted window", async ({ page }) => {
  await page.clock.setFixedTime(new Date("2026-10-19T08:00:00Z"));
  const { writes } = await mockAssignments(page);
  const dialog = await open(page);
  await dialog.getByRole("combobox", { name: "选择待添加角色" }).click();
  await page.getByRole("option", { name: /销售查询员/ }).click();
  await dialog.getByLabel("操作原因").fill("分配临时查询职责");
  async function pick(label: string, day: number) {
    await dialog.getByRole("button", { name: new RegExp(`^${label}，`) }).click();
    const calendar = page.getByRole("dialog", { name: `${label} · 选择日期与时间`, exact: true });
    await calendar.getByRole("button", { name: `2026年10月${day}日`, exact: true }).click();
    await calendar.getByLabel("小时", { exact: true }).fill("10");
    await calendar.getByLabel("分钟", { exact: true }).fill("00");
    await calendar.getByRole("button", { name: "确定", exact: true }).click();
  }
  await pick("角色生效时间", 20);
  await pick("角色失效时间", 19);
  await expect(dialog).toContainText("失效时间须晚于生效时间");
  await expect(dialog.getByRole("button", { name: "添加角色", exact: true })).toBeDisabled();
  expect(writes).toEqual([]);
  await pick("角色失效时间", 21);
  await dialog.getByRole("button", { name: "添加角色", exact: true }).click();
  await expect(dialog.getByRole("row", { name: /sales.reader/ })).toBeVisible();
  const expected = await page.evaluate(() => ({
    valid_from: new Date(2026, 9, 20, 10).toISOString(),
    valid_until: new Date(2026, 9, 21, 10).toISOString(),
  }));
  expect(writes).toHaveLength(1);
  expect(writes[0].payload).toMatchObject(expected);
});

for (const [code, explanation] of [["BUILTIN_BASE_ROLE_REQUIRED", "必须保留至少一个长期有效的内置基础角色"], ["LAST_PLATFORM_MANAGER", "系统必须保留可用的平台管理员"]]) {
  test(`server preview blocks unsafe removal: ${code}`, async ({ page }) => {
    const { writes } = await mockAssignments(page, { blocker: code });
    const dialog = await open(page);
    await dialog.getByRole("button", { name: "移除角色 viewer", exact: true }).click();
    await expect(dialog).toContainText(explanation);
    await dialog.getByLabel("操作原因").fill("测试不可撤销分配");
    await expect(dialog.getByRole("button", { name: "确认移除" })).toBeDisabled();
    expect(writes).toEqual([]);
  });
}

test("version conflict discards the confirmation without retrying a write", async ({ page }) => {
  const { writes } = await mockAssignments(page, { conflict: true });
  const dialog = await open(page);
  await dialog.getByRole("button", { name: "移除角色 old.custom", exact: true }).click();
  await dialog.getByLabel("操作原因").fill("测试并发更改保护");
  await dialog.getByRole("button", { name: "确认移除" }).click();
  await expect(dialog.getByRole("alert")).toContainText("原确认已取消");
  await expect(dialog.getByRole("button", { name: "确认移除" })).toHaveCount(0);
  await expect(dialog.getByRole("row", { name: /old.custom/ })).toBeVisible();
  expect(writes).toHaveLength(1);
});

test("failed preview never enables removal", async ({ page }) => {
  const { writes } = await mockAssignments(page, { previewFails: true });
  const dialog = await open(page);
  await dialog.getByRole("button", { name: "移除角色 old.custom", exact: true }).click();
  await expect(dialog.getByRole("alert")).toContainText("影响预览暂不可用");
  await expect(dialog.getByRole("button", { name: "确认移除" })).toHaveCount(0);
  expect(writes).toEqual([]);
});

test("permission loss closes role management after a successful write", async ({ page }) => {
  const { writes } = await mockAssignments(page, { losePermission: true });
  const dialog = await open(page);
  await dialog.getByRole("button", { name: "移除角色 old.custom", exact: true }).click();
  await dialog.getByLabel("操作原因").fill("测试权限重新读取");
  await dialog.getByRole("button", { name: "确认移除" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole("button", { name: "管理测试人员的角色" })).toHaveCount(0);
  expect(writes).toHaveLength(1);
});

test("read-only personnel access has no role assignment entry", async ({ page }) => {
  const { writes, reads } = await mockAssignments(page, { manage: false });
  await page.goto("/admin/users");
  await expect(page.getByRole("heading", { name: "人员管理", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "管理测试人员的角色" })).toHaveCount(0);
  expect(reads).not.toContain("/api/admin/roles");
  expect(writes).toEqual([]);
});
