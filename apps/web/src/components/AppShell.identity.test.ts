import { effectScope, nextTick, reactive, ref, type Ref } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const deps = vi.hoisted(() => ({ auth: null as unknown, route: null as unknown, replace: vi.fn(), unmount: () => {} }));
vi.mock("vue", async original => ({
  ...await original<typeof import("vue")>(),
  onBeforeUnmount: (callback: () => void) => { deps.unmount = callback; },
  useSSRContext: () => ({ modules: new Set() }),
}));
vi.mock("vue-router", () => ({ RouterLink: {}, RouterView: {}, useRoute: () => deps.route, useRouter: () => ({ replace: deps.replace }) }));
vi.mock("@/stores/auth", () => ({ useAuthStore: () => deps.auth }));
vi.mock("@/stores/sessions", () => ({ useSessionsStore: () => ({ ensureHydrated: async () => false }) }));
vi.mock("@/stores/dialogue", () => ({ useDialogueStore: () => ({ prepareNetworkAvailability: () => {} }) }));
vi.mock("@/composables/useResizableRail", () => ({ useResizableRail: () => ({ style: ref({}) }) }));
vi.mock("@/api/reportNotifications", () => ({ listReportNotifications: vi.fn() }));
import AppShell from "./AppShell.vue";
import { listReportNotifications } from "@/api/reportNotifications";

interface Auth { initialized: boolean; isAuthenticated: boolean; identityRevision: number; allowed: boolean; logout: ReturnType<typeof vi.fn> }
interface View { reportNotificationUnread: Ref<number>; signOut(): Promise<void> }
const scopes: ReturnType<typeof effectScope>[] = [];
function setup(): View {
  const scope = effectScope(); scopes.push(scope);
  return scope.run(() => (AppShell as unknown as { setup(p: object, c: object): View }).setup({}, { expose() {} }))!;
}
function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(done => { resolve = done; }); return { promise, resolve }; }
async function settle() { await nextTick(); await nextTick(); }
beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal("window", {
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
    localStorage: { getItem: () => null, setItem() {} },
  });
  vi.stubGlobal("document", { body: { classList: { remove() {} } } });
  deps.route = reactive({ path: "/admin/profile", name: "console-profile", meta: {} });
  deps.auth = reactive({ initialized: true, isAuthenticated: true, identityRevision: 1, capabilities: [], allowed: true,
    hasCapability() { return this.allowed; }, logout: vi.fn(async () => {}) });
  vi.mocked(listReportNotifications).mockResolvedValue({ unread_count: 2 } as Awaited<ReturnType<typeof listReportNotifications>>);
});
afterEach(() => { deps.unmount(); scopes.splice(0).forEach(scope => scope.stop()); vi.unstubAllGlobals(); });

describe("shell identity lifetime", () => {
  it("navigates away immediately when a protected page loses authentication", () => {
    setup(); (deps.auth as Auth).isAuthenticated = false;
    expect(deps.replace).toHaveBeenCalledWith("/login");
  });
  it("does not navigate during the initial session probe or from an auth route", () => {
    Object.assign(deps.auth as object, { initialized: false, isAuthenticated: false });
    setup(); expect(deps.replace).not.toHaveBeenCalled();
    (deps.route as { meta: object }).meta = { layout: "auth" };
    (deps.auth as Auth).initialized = true;
    expect(deps.replace).not.toHaveBeenCalled();
  });
  it("does not display a previous identity's late notification count", async () => {
    const late = deferred<Awaited<ReturnType<typeof listReportNotifications>>>();
    vi.mocked(listReportNotifications).mockReturnValueOnce(late.promise);
    const view = setup(); (deps.auth as Auth).identityRevision++;
    await settle(); expect(view.reportNotificationUnread.value).toBe(2);
    late.resolve({ unread_count: 91 } as Awaited<ReturnType<typeof listReportNotifications>>); await settle();
    expect(view.reportNotificationUnread.value).toBe(2);
    (deps.auth as Auth).allowed = false;
    expect(view.reportNotificationUnread.value).toBe(0);
  });
  it("does not redirect a newer signed-in identity when the previous logout settles", async () => {
    const late = deferred<void>();
    (deps.auth as Auth).logout.mockImplementation(() => {
      (deps.auth as Auth).isAuthenticated = false; return late.promise;
    });
    const view = setup(); const pending = view.signOut();
    expect(deps.replace).toHaveBeenCalledOnce();
    Object.assign(deps.auth as object, { isAuthenticated: true, identityRevision: 2 });
    late.resolve(); await pending;
    expect(deps.replace).toHaveBeenCalledOnce();
  });
});
