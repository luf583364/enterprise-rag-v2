import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { createSSRApp } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it, vi } from "vitest";

import AppSelect from "@/components/ui/AppSelect.vue";
import UserManagementPage from "./UserManagementPage.vue";

vi.mock("@/stores/auth", () => ({
  useAuthStore: () => ({ hasCapability: () => false }),
}));
vi.mock("vue-router", () => ({ useRouter: () => ({ push: vi.fn() }) }));

function renderPage(): Promise<string> {
  const app = createSSRApp(UserManagementPage);
  app.component("AppSelect", AppSelect);
  return renderToString(app);
}

const source = readFileSync(fileURLToPath(new URL("./UserManagementPage.vue", import.meta.url)), "utf-8");

describe("UserManagementPage", () => {
  it("loads the personnel directory in pages of ten", () => {
    expect(source).toContain("const pageSize = 10;");
    expect(source).toContain("page_size: 10");
    expect(source).toContain("pageSize,");
    expect(source).toContain("canReadDepartments.value ? loadDepartments() : Promise.resolve()");
  });

  it("groups the directory summary and accessible refresh control before search", async () => {
    const html = await renderPage();
    expect(html).toContain('aria-labelledby="personnel-directory-title"');
    expect(html).toContain('aria-label="人员统计"');
    expect(html).toContain('title="全部人员（含归档）"');
    expect(html).toContain('aria-label="刷新"');
    expect(html.indexOf('aria-label="刷新"')).toBeLessThan(html.indexOf('aria-label="筛选人员"'));
    expect(html).toContain('type="search" aria-label="搜索人员"');
  });

  it("keeps personnel row actions legible and visually consistent", () => {
    expect(source).toContain('class="action-group"');
    expect(source).toContain('<Pencil :size="15" />编辑');
    expect(source).toContain('id: "reset_password", label: "重置密码"');
    expect(source).toContain('id: "departments", label: "组织关系"');
    expect(source).toContain('id: "roles", label: "角色管理"');
  });

  it("exposes seven named columns with separate department and email fields", async () => {
    const html = await renderPage();
    const headers = [...html.matchAll(/<th\b[^>]*scope="col"[^>]*>(.*?)<\/th>/g)].map((match) => match[1]);
    expect(headers).toEqual(["人员", "角色", "主部门", "邮箱", "账号状态", "最近登录", "操作"]);
    expect(html).toContain('colspan="7"');
    expect(html).toContain("没有符合当前条件的人员。");
  });

  it("keeps the resource-access boundary note below the directory", async () => {
    const html = await renderPage();
    expect(html.indexOf("操作范围以当前权限为准；部门归属不等于资源访问授权。")).toBeGreaterThan(html.indexOf("</table>"));
    expect(html).not.toContain("IDENTITY &amp; ACCESS");
  });

  it("keeps the initial role and primary department fields top-aligned", () => {
    expect(source).toContain(".form-grid { align-items: start; }");
    expect(source).toContain("初始内置角色（兼容创建）");
    expect(source).toContain('aria-label="主部门"');
  });

  it("keeps department panels equally tall and scrolls an overflowing list", () => {
    expect(source).toContain("height: min(646px, calc(100vh - 190px))");
    expect(source).toContain("height: 100%; min-height: 0; overflow-x: hidden; overflow-y: auto");
    expect(source).toContain("grid-template-columns: minmax(0, 1.1fr) minmax(320px, .9fr)");
    expect(source).not.toContain('@click="openCreateDepartment"><Plus :size="14" />新建');
    expect(source).toContain("<h3>{{ departmentEditing ? \"编辑部门\" : \"创建部门\" }}</h3>");
  });

  it("uses the real identity API for the full personnel lifecycle", () => {
    expect(source).toContain("identityApi.listUsers({");
    expect(source).toContain("identityApi.listDepartments()");
    expect(source).toContain("identityApi.createDepartment");
    expect(source).toContain("identityApi.updateDepartment");
    expect(source).toContain("identityApi.createUser");
    expect(source).toContain("identityApi.updateUser");
    expect(source).toContain("identityApi.setPrimaryDepartment");
    expect(source).toContain("identityApi.clearPrimaryDepartment");
    expect(source).toContain("identityApi.deactivateUser");
    expect(source).toContain("identityApi.reactivateUser");
    expect(source).toContain("identityApi.archiveUser");
    expect(source).toContain("identityApi.restoreUser");
    expect(source).toContain("identityApi.getPurgeEligibility");
    expect(source).toContain("identityApi.purgeUser");
    expect(source).toContain("identityApi.resetPassword");
    expect(source).not.toContain("toggleActive");
  });

  it("shows persisted roles and account lifecycle states without an API key input", () => {
    expect(source).toContain("系统管理员");
    expect(source).toContain("分析人员");
    expect(source).toContain("只读用户");
    expect(source).toContain("待修改初始密码");
    expect(source).toContain("全部（不含归档）");
    expect(source).toContain("已归档");
    expect(source).toContain("恢复只回到“已停用”");
    expect(source).toContain("永久清除");
    expect(source).toContain("purgeEligibility.blockers");
    expect(source).toContain("输入账号名");
    expect(source).toContain("AppActionMenu");
    expect(source).toContain("RoleBadgeList");
    expect(source).toContain("effectiveRoles(user)");
    expect(source).not.toContain("X-API-Key");
  });

  it("turns a blocked purge check into a clear retained-account result", () => {
    expect(source).toContain("此账号需要保留");
    expect(source).toContain("账号已安全归档，无需继续处理");
    expect(source).toContain("保持已归档即可");
    expect(source).toContain('footer v-if="purgeEligibility?.eligible"');
    expect(source).toContain('{{ purgeChecking ? "关闭" : "知道了" }}');
  });

  it("uses canonical departments instead of editable free text", () => {
    expect(source).toContain("department.department_code");
    expect(source).toContain("department.display_name");
    expect(source).toContain("department.status");
    expect(source).toContain("未分配");
    expect(source).toContain('aria-label="主部门"');
    expect(source).toContain("停用部门");
    expect(source).toContain("expected_revision");
    expect(source).not.toContain("PENDING");
    expect(source).not.toContain('v-model="form.department"');
  });

  it("keeps organization hierarchy and memberships separate from resource authorization", () => {
    expect(source).toContain("departmentTree");
    expect(source).toContain("parent_id");
    expect(source).toContain("sort_order");
    expect(source).toContain("identityApi.listUserDepartmentMemberships");
    expect(source).toContain("identityApi.createUserDepartmentMembership");
    expect(source).toContain("identityApi.updateUserDepartmentMembership");
    expect(source).toContain("membership_type");
    expect(source).toContain("access_enabled");
    expect(source).toContain("SECONDARY");
    expect(source).toContain("不会自动授予知识库访问权限");
    expect(source).not.toContain("SECONDARY 自动获得 KB 权限");
  });

  it("projects actor capabilities onto personnel and department actions", () => {
    for (const capability of [
      "identity.user.create",
      "identity.user.edit",
      "identity.user.reset_password",
      "identity.user.purge",
      "identity.department.read",
      "identity.department.manage",
      "identity.department.assign",
      "identity.role.assign",
    ]) {
      expect(source).toContain(capability);
    }
    expect(source).toContain("user.actions.edit.allowed");
    expect(source).toContain("user.actions.reset_password.allowed");
    expect(source).toContain("rowMenuItems(user).length");
    expect(source).toContain("初始内置角色（兼容创建）");
    expect(source.match(/\.\.\.\(canAssignRole\.value \? \{ role: form\.role \} : \{\}\)/g)).toHaveLength(1);
    expect(source).toContain("UserRoleAssignmentsDialog");
    expect(source).toContain("roleTarget.value = user");
    const updatePayload = source.slice(
      source.indexOf("const payload: UpdateUserInput"),
      source.indexOf("await identityApi.updateUser"),
    );
    expect(updatePayload).not.toContain("form.role");
  });
});
