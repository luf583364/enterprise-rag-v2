import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(fileURLToPath(new URL("./UserManagementPage.vue", import.meta.url)), "utf-8");

describe("UserManagementPage", () => {
  it("uses the real identity API for the full personnel lifecycle", () => {
    expect(source).toContain("identityApi.listUsers()");
    expect(source).toContain("identityApi.createUser");
    expect(source).toContain("identityApi.updateUser");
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
});
