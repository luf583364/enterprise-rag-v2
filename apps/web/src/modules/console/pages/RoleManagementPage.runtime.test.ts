import { createSSRApp, effectScope, nextTick, reactive, type ComputedRef, type Ref } from "vue";
import { renderToString } from "vue/server-renderer";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Page from "./RoleManagementPage.vue";
import { authorizationApi } from "@/api/authorization";
import type { CapabilityDefinition, RoleDetail, RoleMember, RoleSummary } from "@/types/authorization";

const mocks = vi.hoisted(() => ({ access: new Set<string>(), route: { query: {} as Record<string, string> } }));
vi.mock("vue", async load => ({ ...await load<typeof import("vue")>(), useSSRContext: () => ({ modules: new Set<string>() }), onMounted: vi.fn(), onBeforeUnmount: vi.fn() }));
vi.mock("vue-router", () => ({ useRoute: () => mocks.route }));
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ hasCapability: (key: string) => mocks.access.has(key), loadAccessContext: vi.fn() }) }));
vi.mock("@/api/authorization", async load => ({ ...await load<typeof import("@/api/authorization")>(), authorizationApi: {
  listRoles: vi.fn(), listCapabilities: vi.fn(), getRole: vi.fn(), getRoleCapabilities: vi.fn(), listRoleUsers: vi.fn(),
} }));
interface State {
  roles: Ref<RoleSummary[]>; selectedRoleId: Ref<string>; selectedRole: Ref<RoleDetail | null>;
  roleCapabilities: Ref<CapabilityDefinition[]>; memberTotal: Ref<number | null>; members: Ref<RoleMember[]>;
  activeMemberCount: ComputedRef<number>; activeTab: Ref<"members" | "capabilities">;
  detailLoading: Ref<boolean>; detailError: Ref<string>; roleDescription: ComputedRef<string>;
  capabilityEditorOpen: Ref<boolean>; selectedCapabilities: Ref<string[]>;
  roleMenuItems: (role: RoleDetail) => { id: string; disabled: boolean }[];
  loadWorkspace: () => Promise<void>; loadRole: (id: string) => Promise<void>; handleRoleMenu: (id: string) => void;
}
const scopes: ReturnType<typeof effectScope>[] = [];
const role = (id = "builtin:admin"): RoleDetail => ({
  id, key: id === "builtin:admin" ? "admin" : "business_manager", name: "管理员",
  type: id === "builtin:admin" ? "BUILTIN" : "CUSTOM", protected: id === "builtin:admin", status: "ACTIVE",
  version: 1, capability_count: 1, member_count: 2, description: "Built-in admin compatibility role",
  created_at: "2026-10-22T00:00:00Z", updated_at: "2026-10-22T00:00:00Z", created_by: "test",
});
const permission: CapabilityDefinition = { key: "identity.user.read", name: "查看人员", description: "真实已配置能力", module: "identity", risk_level: "LOW", builtin: true };
const member = (effective: boolean, status: RoleMember["status"] = "ACTIVE"): RoleMember => ({
  user_id: "user", username: "account", display_name: "姓名", status,
  assignment: { assignment_id: String(effective), user_id: "user", effective, valid_from: null, valid_until: null,
    assigned_by: "test", reason: "test", created_at: "2026-10-22", updated_at: "2026-10-22", role: role() },
});
function setup() {
  const scope = effectScope(); scopes.push(scope);
  return scope.run(() => (Page as unknown as { setup: (props: object, context: object) => State }).setup({}, { expose: vi.fn() }))!;
}
async function settle() { await new Promise(resolve => setImmediate(resolve)); await nextTick(); }
const render = (state: State) => renderToString(createSSRApp({ ...Page, setup: () => state }));
function deferred<T>() {
  let resolve!: (value: T) => void, reject!: (error: Error) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}
beforeEach(() => {
  vi.resetAllMocks(); mocks.route = reactive({ query: {} });
  mocks.access = new Set(["system.platform.manage", "identity.role.assign"]);
  vi.mocked(authorizationApi.listRoles).mockResolvedValue({ items: [role(), role("custom")] });
  vi.mocked(authorizationApi.listCapabilities).mockResolvedValue([permission, { ...permission, key: "identity.user.create" }]);
  vi.mocked(authorizationApi.getRole).mockImplementation(async id => role(id));
  vi.mocked(authorizationApi.getRoleCapabilities).mockImplementation(async id => ({ role: role(id), capabilities: [permission] }));
  vi.mocked(authorizationApi.listRoleUsers).mockResolvedValue({ items: [member(true), member(false)], total: 2 });
});
afterEach(() => scopes.splice(0).forEach(scope => scope.stop()));

describe("role selection and data states", () => {
  it("defaults to configured permissions, preserves distinct member counts and localizes only builtin descriptions", async () => {
    const state = setup(); await state.loadWorkspace(); await settle();
    expect(state.activeTab.value).toBe("capabilities");
    expect(state.roleCapabilities.value).toEqual([permission]);
    expect(state.memberTotal.value).toBe(2); expect(state.activeMemberCount.value).toBe(1);
    expect(state.roleDescription.value).toBe("系统内置管理员兼容角色。");
    expect((await render(state))).not.toContain("identity.user.create");
    state.activeTab.value = "members"; state.selectedRoleId.value = "custom"; await settle();
    expect(state.selectedRole.value?.key).toBe("business_manager");
    expect(state.activeTab.value).toBe("members");
    expect(state.roleDescription.value).toBe("Built-in admin compatibility role");
  });
  it("ignores an old same-ID response and stale error/finally during A to B to A switching", async () => {
    const state = setup(); await state.loadWorkspace(); await settle();
    const oldA = deferred<RoleDetail>(), middleB = deferred<RoleDetail>(), newA = deferred<RoleDetail>();
    vi.mocked(authorizationApi.getRole).mockImplementationOnce(() => oldA.promise).mockImplementationOnce(() => middleB.promise).mockImplementationOnce(() => newA.promise);
    const oldRequest = state.loadRole("builtin:admin");
    state.selectedRoleId.value = "custom"; await nextTick();
    state.selectedRoleId.value = "builtin:admin"; await nextTick();
    middleB.reject(new Error("过时请求失败")); await settle();
    expect(state.detailError.value).toBe(""); expect(state.detailLoading.value).toBe(true);
    newA.resolve({ ...role(), version: 3 }); await settle();
    oldA.resolve({ ...role(), version: 1 }); await oldRequest;
    expect(state.selectedRole.value?.version).toBe(3); expect(state.detailLoading.value).toBe(false);
  });
  it("hides stale counts on loading/error, supports retry and removes missing selections on refresh", async () => {
    const state = setup(); await state.loadWorkspace(); await settle();
    const pending = deferred<RoleDetail>();
    vi.mocked(authorizationApi.getRole).mockImplementationOnce(() => pending.promise);
    const request = state.loadRole("builtin:admin");
    expect(state.selectedRole.value).toBe(null); expect(state.memberTotal.value).toBe(null);
    expect(await render(state)).toContain("正在加载角色信息");
    pending.reject(new Error("读取角色失败")); await request;
    const html = await render(state);
    expect(html).toContain("读取角色失败"); expect(html).toContain("重试角色信息");
    expect(html).not.toContain('role="tablist"');
    await state.loadRole("builtin:admin"); expect(state.detailError.value).toBe("");
    vi.mocked(authorizationApi.listRoles).mockResolvedValue({ items: [role("custom")] });
    await state.loadWorkspace(); await settle(); expect(state.selectedRole.value?.id).toBe("custom");
    vi.mocked(authorizationApi.listRoles).mockResolvedValue({ items: [] });
    await state.loadWorkspace(); await settle(); expect(state.selectedRole.value).toBeNull();
  });
  it("supports stable-ID/tab URLs and maps the old overview link to permissions", async () => {
    mocks.route.query = { role_id: "custom", tab: "members", user_id: "person" };
    const state = setup(); await state.loadWorkspace(); await settle();
    expect(state.selectedRole.value?.id).toBe("custom"); expect(state.activeTab.value).toBe("members");
    mocks.route.query = { role_id: "builtin:admin", tab: "overview" }; await settle();
    expect(state.selectedRole.value?.id).toBe("builtin:admin"); expect(state.activeTab.value).toBe("capabilities");
  });
  it("distinguishes a failed directory from a truly empty directory without inventing counts", async () => {
    vi.mocked(authorizationApi.listRoles).mockRejectedValue(new Error("角色目录服务失败"));
    const state = setup(); await state.loadWorkspace();
    const failed = await render(state);
    expect(failed).toContain("角色目录服务失败");
    expect(failed).toContain("角色目录加载失败，请重试。");
    expect(failed).not.toContain('role="tablist"');
    vi.mocked(authorizationApi.listRoles).mockResolvedValue({ items: [] });
    await state.loadWorkspace(); await settle();
    expect(await render(state)).toContain("暂无角色，可创建自定义角色。");
  });
  it("keeps builtin definition protection independent from member assignment access", async () => {
    const state = setup(); await state.loadWorkspace(); await settle(); state.activeTab.value = "members";
    expect(state.roleMenuItems(state.selectedRole.value!).find(item => item.id === "set_capabilities")?.disabled).toBe(true);
    expect(await render(state)).toContain("分配成员");
    mocks.access.delete("identity.role.assign");
    const readOnly = setup(); await readOnly.loadWorkspace(); await settle(); readOnly.activeTab.value = "members";
    expect(await render(readOnly)).not.toContain("分配成员");
  });
  it("opens the existing capability editor separately from the saved permission list", async () => {
    const state = setup(); await state.loadWorkspace(); await settle();
    state.selectedRoleId.value = "custom"; await settle(); state.activeTab.value = "members";
    state.handleRoleMenu("set_capabilities");
    expect(state.capabilityEditorOpen.value).toBe(true); expect(state.activeTab.value).toBe("capabilities");
    state.selectedCapabilities.value.push("identity.user.create");
    expect(state.roleCapabilities.value).toEqual([permission]);
  });
});
