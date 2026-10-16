import { createSSRApp, effectScope, type Ref } from "vue";
import { renderToString } from "vue/server-renderer";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Page from "./RoleManagementPage.vue";
import { authorizationApi } from "@/api/authorization";
import type { RoleDetail, RoleMember } from "@/types/authorization";

const mocks = vi.hoisted(() => ({ capabilities: new Set<string>() }));
vi.mock("vue", async (load) => ({ ...await load<typeof import("vue")>(), useSSRContext: () => ({ modules: new Set<string>() }), onMounted: vi.fn() }));
vi.mock("vue-router", () => ({ useRoute: () => ({ query: {} }) }));
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ hasCapability: (key: string) => mocks.capabilities.has(key), loadAccessContext: vi.fn() }) }));
vi.mock("@/api/identity", () => ({ identityApi: { listUsers: vi.fn(async () => ({ items: [{ user_id: "person-1", status: "ACTIVE" }] })) } }));
vi.mock("@/api/authorization", async (load) => ({ ...await load<typeof import("@/api/authorization")>(), authorizationApi: { assignUserRole: vi.fn(), listRoles: vi.fn(async () => ({ items: [] })), listCapabilities: vi.fn(async () => []) } }));
interface State {
  selectedRole: Ref<RoleDetail | null>; assignmentOpen: Ref<boolean>;
  activeTab: Ref<"overview" | "capabilities" | "members">; members: Ref<RoleMember[]>;
  assignment: { user_id: string; reason: string }; openAssignment: () => Promise<void>; submitAssignment: () => Promise<void>;
}
const scopes: ReturnType<typeof effectScope>[] = [];
function setup() {
  const scope = effectScope(); scopes.push(scope);
  const state = scope.run(() => (Page as unknown as { setup: (props: object, context: object) => State }).setup({}, { expose: vi.fn() }))!;
  state.selectedRole.value = { id: "builtin:super_admin", key: "super_admin", name: "超级管理员", type: "BUILTIN", protected: true, status: "ACTIVE", version: 7 } as RoleDetail;
  return state;
}
beforeEach(() => { mocks.capabilities = new Set(["system.platform.manage", "identity.role.assign"]); });
afterEach(() => { scopes.splice(0).forEach(scope => scope.stop()); vi.clearAllMocks(); });
describe("explicit super administrator assignment", () => {
  it("assigns the protected role through the existing revision-checked role API", async () => {
    const state = setup(); await state.openAssignment(); expect(state.assignmentOpen.value).toBe(true);
    state.assignment.user_id = "person-1"; state.assignment.reason = "明确授权超级管理员";
    await state.submitAssignment();
    expect(authorizationApi.assignUserRole).toHaveBeenCalledWith("person-1", { role_id: "builtin:super_admin", expected_role_version: 7, valid_from: null, valid_until: null, reason: "明确授权超级管理员" });
    expect(state.assignmentOpen.value).toBe(false);
  });
  it("does not open or submit assignment without the assignment capability", async () => {
    mocks.capabilities.delete("identity.role.assign");
    const state = setup(); await state.openAssignment(); state.assignment.user_id = "person-1"; state.assignment.reason = "明确授权超级管理员"; await state.submitAssignment();
    expect(state.assignmentOpen.value).toBe(false); expect(authorizationApi.assignUserRole).not.toHaveBeenCalled();
  });
});


describe("role workspace presentation", () => {
  async function render(state: State) {
    return renderToString(createSSRApp({ ...Page, setup: () => state }));
  }

  it("keeps the revision next to the heading on every tab without an overview-only frame", async () => {
    const state = setup();
    for (const tab of ["overview", "capabilities", "members"] as const) {
      state.activeTab.value = tab;
      const html = await render(state);
      expect(html).toMatch(/class="role-title"[^>]*><h2[^>]*>超级管理员<\/h2><span[^>]*class="role-version"[^>]*aria-label="角色版本 v7"[^>]*>v7<\/span>/);
      expect(html).not.toContain("is-overview");
      expect(html).not.toContain("<dt>版本</dt>");
    }
  });

  it("renders server assignment state, long dates and a separate accessible revoke action", async () => {
    const state = setup();
    state.activeTab.value = "members";
    state.members.value = [{
      user_id: "person-1", display_name: "本机管理员", username: "admin", status: "ACTIVE",
      assignment: { assignment_id: "assignment-1", effective: false, valid_from: "2026-10-16T09:00:00+08:00", valid_until: "2026-12-31T18:00:00+08:00", reason: "Initial builtin role assignment" },
    } as RoleMember];
    let html = await render(state);
    const headers = [...html.matchAll(/<th\b[^>]*scope="col"[^>]*>(.*?)<\/th>/g)].map(match => match[1]);
    expect(headers).toEqual(["人员", "分配状态", "有效期", "分配原因", "操作"]);
    expect(html).toContain("未生效");
    expect(html).toContain("2026-10-16T09:00:00+08:00");
    expect(html).toContain("至 2026-12-31T18:00:00+08:00");
    expect(html).toContain('aria-label="撤销 本机管理员 的角色"');
    mocks.capabilities.delete("identity.role.assign");
    const readOnlyState = setup();
    readOnlyState.activeTab.value = "members";
    readOnlyState.members.value = state.members.value;
    html = await render(readOnlyState);
    expect(html).not.toContain('aria-label="撤销 本机管理员 的角色"');
    expect(html).toContain("Initial builtin role assignment");
  });
});
