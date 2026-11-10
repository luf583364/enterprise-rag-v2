import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(
  fileURLToPath(new URL("./RoleManagementPage.vue", import.meta.url)),
  "utf8",
);

describe("RoleManagementPage", () => {
  it("keeps formal role management separate from the legacy data-policy page", () => {
    expect(source).toContain("authorizationApi.listRoles(archived)");
    expect(source).toContain("authorizationApi.listCapabilities()");
    expect(source).toContain("authorizationApi.getRoleCapabilities");
    expect(source).toContain("authorizationApi.listRoleUsers");
    expect(source).not.toContain("getPolicies");
    expect(source).not.toContain("authorization.grant");
  });

  it("uses platform management for the page and identity.role.assign for membership controls", () => {
    expect(source).toContain('auth.hasCapability("system.platform.manage")');
    expect(source).toContain('auth.hasCapability("identity.role.assign")');
    expect(source).not.toContain("identity.role.read");
    expect(source).not.toContain("identity.role.manage");
    expect(source).toContain('v-if="canAssignRoles"');
  });

  it("previews every risky role and membership mutation before committing it", () => {
    expect(source).toContain("authorizationApi.previewRoleChange");
    expect(source).toContain("authorizationApi.previewUserRoleChange");
    expect(source).toContain("preview.value?.allowed");
    expect(source).toContain("expected_version: role.version");
    expect(source).toContain("expected_role_version: role.version");
    expect(source).toContain('action: "DEACTIVATE"');
    expect(source).toContain('action: "REVOKE"');
    expect(source).toContain("AuthorizationApiError && caught.status === 409");
  });

  it("keeps preview submission feedback visible inside the confirmation dialog", () => {
    expect(source).toContain('const previewError = ref("")');
    expect(source).toContain('v-if="previewError" class="error preview-error" role="alert"');
    expect(source).toContain('{{ saving ? "提交中…" : "确认提交" }}');
    expect(source).toContain("previewError.value = messageFor(caught)");
    expect(source).toContain('blocker.code === "BUILTIN_BASE_ROLE_REQUIRED"');
    expect(source).toContain("当前角色不能直接撤销");
  });

  it("centers the member empty state instead of rendering an empty table row", () => {
    expect(source).toContain('v-if="!members.length" class="member-empty" role="status"');
    expect(source).toContain('<table class="member-table">');
    expect(source).toContain(".member-empty {");
    expect(source).toContain("place-content: center");
    expect(source).not.toContain('<tr v-if="!members.length">');
  });

  it("gives role members a named action column and keeps revoke on one line", () => {
    expect(source).toContain('<table class="member-table">');
    expect(source).toContain('<th scope="col">账号状态</th>');
    expect(source).toContain('<th scope="col">分配状态</th><th scope="col">有效期</th><th scope="col">分配原因</th><th scope="col">操作</th>');
    expect(source).toContain('class="member-identity"');
    expect(source).toContain('table-layout: fixed');
    expect(source).toContain('class="member-table-scroll" tabindex="0" role="region"');
    expect(source).toContain('white-space: nowrap');
    expect(source).toContain("member.assignment.effective ? 'success' : 'neutral'");
  });

  it("supports custom role lifecycle, archived deletion and member assignment", () => {
    for (const method of [
      "createRole",
      "updateRole",
      "activateRole",
      "deactivateRole",
      "replaceRoleCapabilities",
      "assignUserRole",
      "revokeUserRole",
      "archiveRole",
      "restoreRole",
      "deleteRole",
    ]) {
      expect(source).toContain(`authorizationApi.${method}`);
    }
    expect(source).toContain("CapabilityCatalogPicker");
    expect(source).toContain('lifecycle.confirmKey !== role.key');
    expect(source).toContain('role.archived_at');
  });

  it("localizes capability labels while preserving English capability keys in API payloads", () => {
    expect(source).toContain('tab === "capabilities" ? "权限能力" : "成员"');
    expect(source).toContain("权限能力目录");
    expect(source).toContain("新增权限能力");
    expect(source).toContain("displayCapabilityList(preview.added_capabilities)");
    expect(source).toContain("capability_keys: payload.capability_keys");
    expect(source).toContain("capability_keys: editor.capabilities");
  });

  it("keeps the catalog for editing and renders only assigned capabilities in the read view", () => {
    expect(source.match(/<CapabilityCatalogPicker/g)).toHaveLength(2);
    expect(source).toContain('activeTab === \'capabilities\'');
    expect(source).toContain(':catalog="catalog"');
    expect(source).toContain(':capabilities="roleCapabilities"');
    expect(source).toContain('roleCapabilities.value = capabilityResponse.capabilities');
  });

  it("concentrates the real role fields in the summary and keeps two content tabs", () => {
    expect(source).toContain('class="role-summary-copy"');
    expect(source).toContain('selectedRole.type === "BUILTIN" ? "内置角色" : "自定义角色"');
    expect(source).toContain('selectedRole.status === "ACTIVE" ? "已启用" : "已停用"');
    expect(source).toContain('class="role-version"');
    expect(source).toContain("['capabilities','members']");
    expect(source).not.toContain('class="overview-summary"');
  });
});
