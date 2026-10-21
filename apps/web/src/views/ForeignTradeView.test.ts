import { effectScope, nextTick, reactive, type Ref } from "vue";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { ForeignTradeResponse, ForeignTradeSnapshot } from "@shared/foreignTrade";

const deps = vi.hoisted(() => ({ auth: null as unknown, unmount: () => {} }));
vi.mock("vue", async original => ({
  ...(await original<typeof import("vue")>()),
  onBeforeUnmount: (callback: () => void) => { deps.unmount = callback; },
  onMounted: () => {},
  useSSRContext: () => ({ modules: new Set() }),
}));
vi.mock("@/stores/auth", () => ({ useAuthStore: () => deps.auth }));
vi.mock("@/api/foreignTrade", () => ({ foreignTradeApi: { snapshot: vi.fn() } }));
vi.mock("@/composables/useColorTheme", () => ({ useColorTheme: () => ({ colorTheme: "default" }) }));
import ForeignTradeView from "./ForeignTradeView.vue";
import { foreignTradeApi } from "@/api/foreignTrade";

const response = {
  request_id: "test", trace_id: "test",
  snapshot: { schema_version: "foreign-trade-snapshot.v1", source_id: "foreign_trade_local", cohorts: [] },
} as unknown as ForeignTradeResponse;
interface View { snapshot: Ref<ForeignTradeSnapshot | null>; loading: Ref<boolean>; error: Ref<string>; load(): Promise<void>; recheckAccess(): Promise<void> }
const scopes: ReturnType<typeof effectScope>[] = [];
function setup(): View {
  const scope = effectScope(); scopes.push(scope);
  return scope.run(() => (ForeignTradeView as unknown as { setup(props: object, context: object): View }).setup({}, { expose() {} }))!;
}
beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal("window", { removeEventListener: vi.fn() });
  deps.auth = reactive({
    identityRevision: 1, isAuthenticated: true, allowed: true, accessContext: { authorization_revision: 1 },
    hasCapability() { return this.allowed; }, loadAccessContext: vi.fn(async () => {}),
  });
  vi.mocked(foreignTradeApi.snapshot).mockResolvedValue(response);
});
afterEach(() => { deps.unmount(); scopes.splice(0).forEach(scope => scope.stop()); vi.unstubAllGlobals(); });

it("loads only for administrators and removes results synchronously on revocation", async () => {
  const view = setup();
  await view.load();
  expect(view.snapshot.value?.source_id).toBe("foreign_trade_local");
  (deps.auth as { allowed: boolean }).allowed = false;
  expect(view.snapshot.value).toBeNull();
  await view.load();
  expect(foreignTradeApi.snapshot).toHaveBeenCalledTimes(1);
});
it("ignores a stale response after identity changes", async () => {
  let finish!: (value: ForeignTradeResponse) => void;
  vi.mocked(foreignTradeApi.snapshot).mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  const view = setup();
  const pending = view.load();
  (deps.auth as { identityRevision: number }).identityRevision++;
  finish(response); await pending; await nextTick();
  expect(view.snapshot.value).toBeNull();
});
it("removes old data on refresh failure and cannot retain data after access recheck failure", async () => {
  const view = setup(); await view.load();
  vi.mocked(foreignTradeApi.snapshot).mockRejectedValue(new Error("offline"));
  await view.load();
  expect(view.snapshot.value).toBeNull();
  expect(view.error.value).toContain("读取失败");
  vi.mocked(foreignTradeApi.snapshot).mockResolvedValue(response); await view.load();
  (deps.auth as { loadAccessContext: ReturnType<typeof vi.fn> }).loadAccessContext.mockRejectedValue(new Error("offline"));
  await view.recheckAccess();
  expect(view.snapshot.value).toBeNull();
});
