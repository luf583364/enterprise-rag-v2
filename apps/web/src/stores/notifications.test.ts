import { createPinia, setActivePinia } from "pinia";
import { reactive } from "vue";
import { beforeEach, describe, expect, it, vi } from "vitest";
const mocks = vi.hoisted(() => ({ auth: null as unknown, capability: vi.fn(), list: vi.fn(), read: vi.fn() }));
vi.mock("@/stores/auth", () => ({ useAuthStore: () => mocks.auth }));
vi.mock("@/api/notifications", () => ({ notificationApi: mocks }));
import { useNotificationsStore } from "./notifications";

function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(done => { resolve = done; }); return { promise, resolve }; }
const item = { id: "system:one", kind: "system", read: false, title: "Update" };
const list = (items = [item]) => ({ items, unread_count: items.length, truncated: false, unavailable_sources: [] });
beforeEach(() => {
  setActivePinia(createPinia()); vi.resetAllMocks();
  mocks.auth = reactive({ identityRevision: 1, capabilities: [], isAuthenticated: true });
  mocks.capability.mockResolvedValue({ enabled: true }); mocks.list.mockResolvedValue(list()); mocks.read.mockResolvedValue(undefined);
});
describe("notification ownership and persisted read state", () => {
  it("drops late responses and clears notices when identity changes", async () => {
    const late = deferred<ReturnType<typeof list>>(); mocks.list.mockReturnValueOnce(late.promise);
    const store = useNotificationsStore(), pending = store.refresh(); await Promise.resolve();
    (mocks.auth as { identityRevision: number }).identityRevision++;
    late.resolve(list()); await pending; expect(store.items).toEqual([]); expect(store.unread).toBe(0);
  });
  it("persists a snapshot of visible notices without marking later arrivals", async () => {
    const store = useNotificationsStore(); await store.refresh();
    expect(await store.markRead([item.id])).toBe(true); expect(store.unread).toBe(0);
    expect(mocks.read).toHaveBeenCalledWith([item.id]);
    mocks.list.mockResolvedValue(list([{ ...item, read: true }, { ...item, id: "system:two" }]));
    await store.refresh(); expect(store.unread).toBe(1);
  });
  it("does not claim read success when persistence fails", async () => {
    const store = useNotificationsStore(); await store.refresh();
    mocks.read.mockRejectedValue(new Error("Unavailable"));
    expect(await store.markRead([item.id])).toBe(false); expect(store.unread).toBe(1); expect(store.error).toBe("Unavailable");
  });
  it("a slow list cannot overwrite a newer read action", async () => {
    const store = useNotificationsStore(); await store.refresh();
    const late = deferred<ReturnType<typeof list>>(); mocks.list.mockReturnValueOnce(late.promise);
    const pending = store.refresh(); await store.markRead([item.id]); late.resolve(list()); await pending;
    expect(store.unread).toBe(0);
  });
  it("flag off does not call the notification list", async () => {
    mocks.capability.mockResolvedValue({ enabled: false });
    const store = useNotificationsStore(); await store.refresh(); expect(store.enabled).toBe(false); expect(mocks.list).not.toHaveBeenCalled();
  });
  it("shows failures explicitly instead of an empty success", async () => {
    mocks.list.mockRejectedValue(new Error("Unavailable"));
    const store = useNotificationsStore(); await store.refresh(); expect(store.error).toBe("Unavailable"); expect(store.items).toEqual([]);
  });
});
