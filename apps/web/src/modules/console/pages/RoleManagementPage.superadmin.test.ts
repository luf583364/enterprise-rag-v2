import { effectScope, type Ref } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Page from "./RoleManagementPage.vue";
import { authorizationApi } from "@/api/authorization";
import type { RoleDetail } from "@/types/authorization";

const mocks = vi.hoisted(() => ({ capabilities: new Set<string>() }));
vi.mock("vue", async (load) => ({ ...await load<typeof import("vue")>(), useSSRContext: () => ({ modules: new Set<string>() }), onMounted: vi.fn() }));
vi.mock("vue-router", () => ({ useRoute: () => ({ query: {} }) }));
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ hasCapability: (key: string) => mocks.capabilities.has(key), loadAccessContext: vi.fn() }) }));
vi.mock("@/api/identity", () => ({ identityApi: { listUsers: vi.fn(async () => ({ items: [{ user_id: "person-1", status: "ACTIVE" }] })) } }));
vi.mock("@/api/authorization", async (load) => ({ ...await load<typeof import("@/api/authorization")>(), authorizationApi: { assignUserRole: vi.fn(), listRoles: vi.fn(async () => ({ items: [] })), listCapabilities: vi.fn(async () => []) } }));
interface State {
  selectedRole: Ref<RoleDetail | null>; assignmentOpen: Ref<boolean>;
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
