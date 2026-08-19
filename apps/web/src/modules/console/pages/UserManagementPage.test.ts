import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(fileURLToPath(new URL("./UserManagementPage.vue", import.meta.url)), "utf-8");

describe("UserManagementPage", () => {
  it("uses the real identity API for the full personnel lifecycle", () => {
    expect(source).toContain("identityApi.listUsers()");
    expect(source).toContain("identityApi.listDepartments()");
    expect(source).toContain("identityApi.createDepartment");
    expect(source).toContain("identityApi.updateDepartment");
    expect(source).toContain("identityApi.createUser");
    expect(source).toContain("identityApi.updateUser");
    expect(source).toContain("identityApi.setPrimaryDepartment");
    expect(source).toContain("identityApi.clearPrimaryDepartment");
    expect(source).toContain("identityApi.deactivateUser");
    expect(source).toContain("identityApi.resetPassword");
  });

  it("shows persisted roles and account lifecycle states without an API key input", () => {
    expect(source).toContain("系统管理员");
    expect(source).toContain("分析人员");
    expect(source).toContain("只读用户");
    expect(source).toContain("待修改初始密码");
    expect(source).not.toContain("X-API-Key");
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
});
