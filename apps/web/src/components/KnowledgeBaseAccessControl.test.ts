import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(
  fileURLToPath(new URL("./KnowledgeBaseAccessControl.vue", import.meta.url)),
  "utf-8",
);

describe("KnowledgeBaseAccessControl", () => {
  it("loads canonical departments and the authoritative access-control record", () => {
    expect(source).toContain("knowledgeBaseGovernanceApi.getAccessControl(props.kbId)");
    expect(source).toContain("identityApi.listDepartments()");
    expect(source).toContain('aria-label="归属部门"');
    expect(source).toContain("department.department_id");
    expect(source).toContain("<AppSelect");
    expect(source).not.toContain("<select");
    expect(source).not.toContain('type="text"');
  });

  it("supports the three explicit query scopes and synchronizes real grants", () => {
    for (const mode of ["owner_department", "specified_departments", "organization"]) {
      expect(source).toContain(`data-scope="${mode}"`);
    }
    expect(source).toContain("knowledgeBaseGovernanceApi.updateGovernance");
    expect(source).toContain("knowledgeBaseGovernanceApi.upsertDepartmentGrant");
    expect(source).toContain("knowledgeBaseGovernanceApi.upsertOrganizationGrant");
    expect(source).toContain("knowledgeBaseGovernanceApi.updateGrantStatus");
    expect(source).toContain("planGrantSynchronization");
  });

  it("uses an accessible card selector instead of a bare native checkbox", () => {
    expect(source).toContain('class="department-option"');
    expect(source).toContain('class="department-checkbox"');
    expect(source).toContain('class="department-check"');
    expect(source).toContain("selectedDepartmentIds.includes(department.department_id)");
    expect(source).toContain(':aria-label="`选择${department.display_name}`"');
    expect(source).toContain(".department-option:focus-within");
    expect(source).toContain(".department-option.selected .department-check");
  });

  it("does not treat owner assignment as implicit query authorization", () => {
    expect(source).toContain("归属部门不会自动获得查询权限");
    expect(source).toContain("planGrantSynchronization");
    expect(source).not.toContain("watch(ownerDepartmentId");
  });

  it("validates confirmed ownership and exposes the current grant status", () => {
    expect(source).toContain('classificationStatus.value === "CONFIRMED"');
    expect(source).toContain("已确认知识库必须设置归属部门");
    expect(source).toContain("已配置的查询权限");
    expect(source).toContain("已启用");
    expect(source).toContain("已停用");
    expect(source).toContain("toggleGrant(grant)");
  });

  it("keeps V2 controls shadow-only and capability-gated", () => {
    expect(source).toContain("RESOURCE AUTHORIZATION V2 · SHADOW / PRE-CUTOVER");
    expect(source).toContain("authorization.grant.read");
    expect(source).toContain("authorization.grant.manage");
    expect(source).toContain("knowledgeBaseGovernanceApi.upsertUserGrant");
    expect(source).toContain("knowledgeBaseGovernanceApi.getUserAuthorizationComparison");
    expect(source).toContain("knowledgeBaseGovernanceApi.previewResourceAuthorization");
    expect(source).toContain("不会调用聊天、ScopeGrant 或改变当前 V1 正常查询授权");
    expect(source).not.toContain("/api/chat");
    expect(source).not.toContain("ScopeGrantService");
  });
});
