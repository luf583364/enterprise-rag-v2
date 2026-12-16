import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(fileURLToPath(new URL("./ProfileCenterPage.vue", import.meta.url)), "utf-8");

describe("ProfileCenterPage department authority", () => {
  it("renders the canonical primary department as read-only", () => {
    expect(source).toContain("user.primary_department");
    expect(source).toContain("未分配");
    expect(source).not.toContain("部门由管理员维护");
    expect(source).not.toContain('v-model="profileForm.department"');
  });

  it("never sends department through the self-service profile endpoint", () => {
    expect(source).not.toContain("department: profileForm.department");
  });

  it("renders the SSE preference as a complete switch instead of a detached thumb", () => {
    expect(source).toContain('aria-label="SSE 流式输出"');
    expect(source).toMatch(/\.switch\s*\{[^}]*display:\s*block;/s);
    expect(source).toMatch(/\.switch\s*\{[^}]*width:\s*34px;[^}]*height:\s*18px;/s);
  });
});
