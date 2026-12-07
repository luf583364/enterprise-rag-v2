import { effectScope, nextTick, reactive, type Ref } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { IdentitySession, IdentityUser, UserActivity, UserPreferences } from "@/types/identity";

const deps = vi.hoisted(() => ({ auth: null as unknown, unmount: () => {} }));
vi.mock("vue", async original => ({
  ...await original<typeof import("vue")>(),
  onMounted: () => {}, onBeforeUnmount: (callback: () => void) => { deps.unmount = callback; },
  useSSRContext: () => ({ modules: new Set() }),
}));
vi.mock("@/stores/auth", () => ({ useAuthStore: () => deps.auth }));
vi.mock("@/api/admin", () => ({ adminApi: { listKbs: vi.fn(async () => []) } }));
import { identityApi } from "@/api/identity";
import ProfileCenterPage from "./ProfileCenterPage.vue";

interface View {
  user: Ref<IdentityUser | null>; sessions: Ref<IdentitySession[]>; activity: Ref<UserActivity[]>;
  preferences: Ref<UserPreferences | null>; profileForm: { display_name: string };
  passwordForm: { current: string; next: string; confirm: string };
  load(): Promise<void>; loadSessions(): Promise<void>; saveProfile(): Promise<void>;
  revokeSession(session: IdentitySession): Promise<void>; submitPassword(): Promise<void>;
}
const person = { user_id: "A", display_name: "员工A", timezone: "Asia/Shanghai", language: "zh-CN" } as IdentityUser;
const session = { session_id: "private-A", is_current: true } as IdentitySession;
const scopes: ReturnType<typeof effectScope>[] = [];
function setup(): View {
  const scope = effectScope(); scopes.push(scope);
  return scope.run(() => (ProfileCenterPage as unknown as { setup(p: object, c: object): View }).setup({}, { expose() {} }))!;
}
function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(done => { resolve = done; }); return { promise, resolve }; }
function switchIdentity() {
  const auth = deps.auth as { identityRevision: number; user: IdentityUser | null; isAuthenticated: boolean };
  auth.user = { ...person, user_id: "B" }; auth.identityRevision++;
}
beforeEach(() => {
  deps.auth = reactive({ identityRevision: 1, isAuthenticated: true, user: person, normalizedApiKey: "",
    hasCapability: () => false, clearSession: vi.fn(), initialize: vi.fn(async () => {}) });
  vi.spyOn(identityApi, "me").mockResolvedValue(person);
  vi.spyOn(identityApi, "listOwnSessions").mockResolvedValue([session]);
  vi.spyOn(identityApi, "getOwnPreferences").mockResolvedValue({} as UserPreferences);
  vi.spyOn(identityApi, "listOwnActivity").mockResolvedValue([{ activity_id: "activity-A" }] as unknown as UserActivity[]);
});
afterEach(() => { deps.unmount(); scopes.splice(0).forEach(scope => scope.stop()); vi.restoreAllMocks(); });

describe("profile identity lifetime", () => {
  it("still saves the current user's profile and refreshes authentication", async () => {
    const view = setup(); await view.load(); view.profileForm.display_name = "新名称";
    vi.spyOn(identityApi, "updateOwnProfile").mockResolvedValue({ ...person, display_name: "新名称" });
    await view.saveProfile();
    expect(view.user.value?.display_name).toBe("新名称");
    expect((deps.auth as { initialize: unknown }).initialize).toHaveBeenCalledWith(true);
  });
  it.each(["revoke", "password"])("still signs out the current identity after %s succeeds", async kind => {
    const view = setup(); await view.load();
    if (kind === "revoke") {
      vi.spyOn(identityApi, "revokeOwnSession").mockResolvedValue({ ok: true, detail: "done" });
      await view.revokeSession(session);
    } else {
      vi.spyOn(identityApi, "changePassword").mockResolvedValue({ ok: true, detail: "done" });
      Object.assign(view.passwordForm, { current: "old-password", next: "new-password", confirm: "new-password" });
      await view.submitPassword();
    }
    expect((deps.auth as { clearSession: unknown }).clearSession).toHaveBeenCalledOnce();
  });
  it("clears loaded personal state synchronously when the identity changes", async () => {
    const view = setup(); await view.load();
    view.passwordForm.current = "private input";
    expect(view.sessions.value).toEqual([session]);
    switchIdentity();
    expect(view.user.value).toBeNull(); expect(view.sessions.value).toEqual([]);
    expect(view.activity.value).toEqual([]); expect(view.preferences.value).toBeNull();
    expect(view.profileForm.display_name).toBe(""); expect(view.passwordForm.current).toBe("");
  });
  it("does not continue an old profile load with another identity's requests", async () => {
    const late = deferred<IdentityUser>(); vi.mocked(identityApi.me).mockReturnValueOnce(late.promise);
    const view = setup(); const pending = view.load(); switchIdentity(); late.resolve(person); await pending;
    expect(view.user.value).toBeNull(); expect(identityApi.listOwnSessions).not.toHaveBeenCalled();
  });
  it("does not refill sessions from a late response after sign-out", async () => {
    const view = setup(); await view.load(); const late = deferred<IdentitySession[]>();
    vi.mocked(identityApi.listOwnSessions).mockReturnValueOnce(late.promise);
    const pending = view.loadSessions();
    Object.assign(deps.auth as object, { isAuthenticated: false, user: null, identityRevision: 2 });
    late.resolve([session]); await pending;
    expect(view.sessions.value).toEqual([]);
  });
  it("cannot refresh authentication from a saved profile response after switching accounts", async () => {
    const view = setup(); await view.load(); view.profileForm.display_name = "changed";
    const late = deferred<IdentityUser>(); vi.spyOn(identityApi, "updateOwnProfile").mockReturnValueOnce(late.promise);
    const pending = view.saveProfile(); switchIdentity(); late.resolve(person); await pending;
    expect((deps.auth as { initialize: unknown }).initialize).not.toHaveBeenCalled();
    expect(view.user.value).toBeNull();
  });
  it.each(["revoke", "password"])("cannot clear a newer account after an old %s operation completes", async kind => {
    const view = setup(); await view.load(); const late = deferred<{ ok: boolean; detail: string }>();
    let pending: Promise<void>;
    if (kind === "revoke") {
      vi.spyOn(identityApi, "revokeOwnSession").mockReturnValueOnce(late.promise);
      pending = view.revokeSession(session);
    } else {
      vi.spyOn(identityApi, "changePassword").mockReturnValueOnce(late.promise);
      Object.assign(view.passwordForm, { current: "old-password", next: "new-password", confirm: "new-password" });
      pending = view.submitPassword();
    }
    switchIdentity(); late.resolve({ ok: true, detail: "done" }); await pending; await nextTick();
    expect((deps.auth as { clearSession: unknown }).clearSession).not.toHaveBeenCalled();
  });
  it("ignores a profile response after leaving the page", async () => {
    const late = deferred<IdentityUser>(); vi.mocked(identityApi.me).mockReturnValueOnce(late.promise);
    const view = setup(); const pending = view.load(); deps.unmount(); late.resolve(person); await pending;
    expect(view.user.value).toBeNull(); expect(identityApi.listOwnSessions).not.toHaveBeenCalled();
  });
});
