import { expect, test, type Page } from "@playwright/test";

async function fixture(page: Page, options: { failDetail?: boolean; assign?: boolean; missingCount?: boolean } = {}) {
  const caps = Array.from({ length: 9 }, (_, index) => ({
    key: `test.capability.${index}`, name: `权限名称${index + 1}`, description: `真实测试说明${index + 1}`,
    module: index < 7 ? "identity" : "system", risk_level: "LOW", builtin: true,
  }));
  const roles = [
    { id: "builtin", key: "admin", name: "管理员", type: "BUILTIN", protected: true, description: "Built-in admin compatibility role" },
    { id: "custom", key: "custom.admin", name: "管理员", type: "CUSTOM", protected: false, description: "自定义角色说明" },
    { id: "long", key: "very.long.role.identifier.for.desktop.layout", name: "很长的角色名称用于核对目录文本布局和省略查看", type: "CUSTOM", protected: false, description: "长说明需要完整查看，不能隐藏业务内容。".repeat(40) },
    { id: "empty", key: "empty", name: "空权限角色", type: "CUSTOM", protected: false, description: "尚未分配能力" },
  ].map(item => ({ ...item, status: "ACTIVE", version: 1, capability_count: item.id === "empty" ? 0 : caps.length,
    ...(options.missingCount && item.id === "long" ? {} : { member_count: item.id === "empty" ? 0 : 1 }),
    actions: { edit: { allowed: !item.protected }, set_capabilities: { allowed: !item.protected }, deactivate: { allowed: !item.protected } },
  }));
  let failDetail = options.failDetail ?? false;
  const writes: { path: string; payload: Record<string, unknown> }[] = [];
  await page.addInitScript(() => localStorage.setItem("enterprise-rag-v2:session-present", "1"));
  await page.route("**/*", async route => {
    const request = route.request(), url = new URL(request.url()), path = url.pathname;
    if (!path.startsWith("/api/")) return route.fallback();
    if (path === "/api/auth/me") return route.fulfill({ json: { user_id: "test", username: "admin", role: "admin", status: "ACTIVE", must_change_password: false } });
    if (path === "/api/auth/me/access-context") return route.fulfill({ json: { user_id: "test", status: "ACTIVE", capabilities: ["system.platform.manage", ...(options.assign === false ? [] : ["identity.role.assign"])], authorization_revision: 1, roles: [] } });
    if (path === "/api/auth/me/preferences") return route.fulfill({ json: {} });
    if (path === "/api/sessions") return route.fulfill({ json: [] });
    if (path === "/api/admin/capabilities") return route.fulfill({ json: caps });
    if (path === "/api/admin/users") return route.fulfill({ json: { items: [{ user_id: "person", username: "person", display_name: "测试人员", status: "ACTIVE" }], total: 1 } });
    if (path === "/api/admin/roles" && request.method() === "GET") return route.fulfill({ json: { items: roles, archive_enabled: true } });
    const match = path.match(/^\/api\/admin\/roles\/([^/]+)(?:\/(.*))?$/);
    const role = roles.find(item => item.id === match?.[1]);
    if (request.method() !== "GET") {
      writes.push({ path, payload: request.postDataJSON() });
      if (path === "/api/admin/roles" && request.method() === "POST") {
        const payload = request.postDataJSON();
        const created = { ...roles[1], id: "created", key: payload.key, name: payload.name, description: payload.description, capability_count: 0, member_count: 0 };
        roles.push(created); return route.fulfill({ json: created });
      }
      if (path.endsWith("/change-preview")) return route.fulfill({ json: { allowed: true, affected_users: 1, active_users: 1, added_capabilities: [], removed_capabilities: [], affects_platform_manager: false, blockers: [] } });
      if (request.method() === "PATCH" && role) Object.assign(role, request.postDataJSON());
      return route.fulfill({ json: role ?? { id: "custom", role_id: "custom" } });
    }
    if (role) {
      if (failDetail && !match?.[2]) { failDetail = false; return route.fulfill({ status: 503, json: { detail: "角色详情暂不可用" } }); }
      if (match?.[2] === "capabilities") return route.fulfill({ json: { role, capabilities: role.capability_count === 0 ? [] : caps } });
      if (match?.[2] === "users") return route.fulfill({ json: { total: role.member_count === 0 ? 0 : 1, items: role.member_count === 0 ? [] : [{ user_id: "person", username: "person", display_name: "测试人员", status: "ACTIVE", assignment: { assignment_id: role.id, effective: false, valid_from: null, valid_until: null, reason: "既有分配" } }] } });
      return route.fulfill({ json: role });
    }
    return route.fulfill({ status: 404, json: {} });
  });
  return { writes, roles };
}

test("search, module filtering and expansion operate on all assigned permissions and reset per role", async ({ page }) => {
  await fixture(page); await page.goto("/admin/roles");
  const rows = page.locator(".role-capabilities tbody tr");
  await expect(page.getByRole("tab", { name: /权限能力/ })).toHaveAttribute("aria-selected", "true");
  await expect(rows).toHaveCount(6);
  const search = page.getByRole("searchbox", { name: "搜索权限名称或说明" });
  await search.fill("真实测试说明9"); await expect(rows).toHaveCount(1); await expect(rows).toContainText("权限名称9");
  await expect(page.getByRole("tab", { name: /权限能力/ }).locator(".count")).toHaveText("9");
  await page.getByRole("combobox", { name: "筛选权限模块" }).click();
  await page.getByRole("option", { name: "身份与账户", exact: true }).click();
  await expect(page.getByText("没有匹配的权限能力，请调整搜索或模块筛选。")).toBeVisible();
  await search.fill(""); await page.getByRole("button", { name: "查看全部 7 项", exact: true }).click();
  await expect(rows).toHaveCount(7);
  await page.getByRole("button", { name: "收起", exact: true }).click(); await expect(rows).toHaveCount(6);
  await expect(page.getByRole("combobox", { name: "筛选权限模块" })).toContainText("身份与账户");
  await search.fill("权限名称7");
  await page.locator('[data-role-id="custom"]').click();
  await expect(page.locator(".role-meta")).toContainText("custom.admin");
  await expect(search).toHaveValue("");
  await expect(page.getByRole("combobox", { name: "筛选权限模块" })).toContainText("全部模块");
  await expect(rows).toHaveCount(6);
  await page.getByRole("tab", { name: /权限能力/ }).focus(); await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: /成员/ })).toBeFocused();
  await expect(page.getByRole("tab", { name: /成员/ })).toHaveAttribute("aria-selected", "true");
});

test("errors retry without zero counts, empty roles stay distinct and long text remains accessible", async ({ page }) => {
  await fixture(page, { failDetail: true, missingCount: true }); await page.goto("/admin/roles");
  await expect(page.getByRole("alert")).toHaveText("角色详情暂不可用");
  await expect(page.getByRole("tab")).toHaveCount(0);
  await page.getByRole("button", { name: "重试角色信息" }).click();
  await expect(page.getByRole("tab", { name: /权限能力/ })).toBeVisible();
  await page.locator('[data-role-id="empty"]').click();
  await expect(page.getByText("该角色尚未配置权限能力。")).toBeVisible();
  await page.getByRole("tab", { name: /成员/ }).click();
  await expect(page.getByText("此角色暂无成员。")).toBeVisible();
  await page.locator('[data-role-id="long"]').click();
  await expect(page.locator(".role-meta")).toContainText("very.long.role.identifier.for.desktop.layout");
  await expect(page.locator('[data-role-id="long"]')).toContainText("成员数未提供");
  const expand = page.getByRole("button", { name: "展开说明", exact: true });
  await expand.focus(); await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "收起说明" })).toHaveAttribute("aria-expanded", "true");
  await page.getByRole("button", { name: "收起说明" }).click();
  await expect(page.getByRole("button", { name: "展开说明" })).toHaveAttribute("aria-expanded", "false");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("builtin definition protection and membership access stay separate; custom mutations retain revision checks", async ({ page }) => {
  const { writes } = await fixture(page); await page.goto("/admin/roles?tab=members&role_id=builtin");
  await expect(page.getByRole("button", { name: "分配成员", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "更多操作", exact: true }).click();
  await expect(page.getByRole("menuitem", { name: /配置权限能力/ })).toBeDisabled();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "分配成员", exact: true }).click();
  const assign = page.getByRole("dialog", { name: "分配角色", exact: true });
  await assign.getByRole("button", { name: /生效时间/ }).click();
  await page.getByRole("button", { name: "关闭日历" }).click();
  await assign.getByRole("combobox", { name: "选择人员" }).click();
  await page.getByRole("option", { name: "测试人员 · @person", exact: true }).click();
  await assign.getByRole("button", { name: "确认分配", exact: true }).click();
  await expect(assign).not.toBeVisible();
  expect(writes.at(-1)?.payload).toMatchObject({ role_id: "builtin", expected_role_version: 1, valid_from: null, valid_until: null });
  await page.locator('[data-role-id="custom"]').click();
  await page.getByRole("button", { name: "更多操作", exact: true }).click();
  await page.getByRole("menuitem", { name: "配置权限能力", exact: true }).click();
  await expect(page.getByRole("heading", { name: "权限能力目录", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "预览并保存", exact: true }).click();
  const preview = page.getByRole("dialog", { name: "确认变更权限能力", exact: true });
  await expect(preview).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(1);
  await preview.getByRole("button", { name: "取消", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "权限能力目录" })).toBeVisible();
  await page.screenshot({ path: test.info().outputPath("capabilities.png") });
  await page.getByRole("button", { name: "预览并保存", exact: true }).click();
  await preview.getByRole("button", { name: "确认提交", exact: true }).click();
  await expect(preview).not.toBeVisible();
  expect(writes.at(-1)?.payload).toMatchObject({ expected_version: 1 });
  await page.getByRole("button", { name: "更多操作", exact: true }).click();
  await page.getByRole("menuitem", { name: "编辑角色", exact: true }).click();
  const edit = page.getByRole("dialog", { name: "编辑角色", exact: true });
  await edit.getByLabel("角色名称", { exact: true }).fill("更新后的自定义角色");
  await edit.getByRole("button", { name: "预览变更", exact: true }).click();
  await expect(page.getByRole("heading", { name: "更新后的自定义角色", exact: true })).toBeVisible();
  expect(writes.at(-1)?.payload).toMatchObject({ name: "更新后的自定义角色", expected_version: 1 });
  await page.getByRole("button", { name: "创建自定义角色", exact: true }).click();
  const create = page.getByRole("dialog", { name: "创建自定义角色", exact: true });
  await create.getByLabel("角色 key", { exact: true }).fill("new.role");
  await create.getByLabel("角色名称", { exact: true }).fill("新建角色");
  await create.getByRole("button", { name: "创建", exact: true }).click();
  await expect(page.getByRole("heading", { name: "新建角色", exact: true })).toBeVisible();
  expect(writes.at(-1)?.payload).toMatchObject({ key: "new.role", name: "新建角色", capability_keys: [] });
});

test("read-only member management and the legacy overview URL remain compatible", async ({ page }) => {
  await fixture(page, { assign: false }); await page.goto("/admin/roles?role_id=custom&tab=overview");
  await expect(page.locator(".role-meta")).toContainText("custom.admin");
  await expect(page.getByRole("tab", { name: /权限能力/ })).toHaveAttribute("aria-selected", "true");
  await page.getByRole("tab", { name: /成员/ }).click();
  await expect(page.getByRole("button", { name: "分配成员", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /撤销 测试人员 的角色/ })).toHaveCount(0);
  await expect(page.getByRole("cell", { name: "未生效", exact: true })).toBeVisible();
  await expect(page.getByRole("cell", { name: "已启用", exact: true })).toBeVisible();
});

test("keeps both panels the same size during loading, role switches and tab changes", async ({ page }) => {
  await fixture(page); await page.setViewportSize({ width: 1440, height: 1080 });
  await page.goto("/admin/roles");
  await expect(page.locator(".role-meta")).toContainText("admin");
  const bounds = () => page.locator(".role-workspace > .panel").evaluateAll(elements => elements.map(element => {
    const { x, y, width, height } = element.getBoundingClientRect();
    return { x, y, width, height };
  }));
  const initial = await bounds();
  expect(initial[0].height).toBe(initial[1].height);
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/admin/roles/custom", async route => { await pending; await route.fallback(); });
  await page.locator('[data-role-id="custom"]').click();
  await expect(page.getByText("正在加载角色信息、权限与成员…")).toBeVisible();
  expect(await bounds()).toEqual(initial);
  release();
  await expect(page.locator(".role-meta")).toContainText("custom.admin");
  expect(await bounds()).toEqual(initial);
  await page.getByRole("tab", { name: /成员/ }).click();
  expect(await bounds()).toEqual(initial);
  await page.locator('[data-role-id="empty"]').click();
  await expect(page.getByText("此角色暂无成员。")).toBeVisible();
  expect(await bounds()).toEqual(initial);
});
