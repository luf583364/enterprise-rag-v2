import { effectScope, nextTick, reactive, type Ref } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ChatAttachmentAssetV1 } from "@/types/chatAttachments";

const deps = vi.hoisted(() => ({ auth: null as unknown, unmount: null as unknown }));
vi.mock("vue", async (original) => ({
  ...(await original<typeof import("vue")>()),
  onBeforeUnmount: (callback: () => void) => {
    deps.unmount = callback;
  },
  useSSRContext: () => ({ modules: new Set() }),
}));
vi.mock("@/composables/useAppDialog", () => ({ useAppDialog: () => async () => [] }));
vi.mock("@/stores/auth", () => ({ useAuthStore: () => deps.auth }));
vi.mock("@/api/attachmentAssets", () => ({
  listAttachmentAssets: vi.fn(),
  getAttachmentCatalogCapability: vi.fn(),
  fetchAttachmentAsset: vi.fn(),
  deleteAttachmentAsset: vi.fn(),
}));
vi.mock("@/api/sessions", () => ({ sessionsApi: { list: vi.fn().mockResolvedValue([]) } }));
import MyAttachmentsView from "./MyAttachmentsView.vue";
import {
  deleteAttachmentAsset,
  fetchAttachmentAsset,
  getAttachmentCatalogCapability,
  listAttachmentAssets,
} from "@/api/attachmentAssets";

interface Bindings {
  items: Ref<ChatAttachmentAssetV1[]>;
  notice: Ref<string>;
  enabled: Ref<boolean | null>;
  preview: Ref<unknown>;
  dialog: Ref<unknown>;
  filters: { q: string };
  pages: Ref<string[]>;
  load: (reset?: boolean) => Promise<void>;
  act: (item: ChatAttachmentAssetV1, kind: "preview" | "download" | "delete") => Promise<void>;
  closePreview: () => void;
}
const item: ChatAttachmentAssetV1 = {
  attachment_ref: "att_a",
  file_name: "private.txt",
  content_type: "text/plain",
  source_type: "document",
  size_bytes: 5,
  created_at: "2026-09-08T00:00:00Z",
  source_session_id: "a",
  source_session_title: "A",
  status: "ready",
};
const page = (items = [item]) => ({
  schema_version: "chat-attachment-catalog.v1" as const,
  items,
  next_cursor: null,
});
const scopes: ReturnType<typeof effectScope>[] = [];
function setup() {
  const scope = effectScope();
  scopes.push(scope);
  return scope.run(() =>
    (MyAttachmentsView as unknown as { setup(p: object, c: object): Bindings }).setup(
      {},
      { expose() {} },
    ),
  )!;
}
async function flush() {
  for (let i = 0; i < 10; i++) await nextTick();
}
beforeEach(() => {
  vi.clearAllMocks();
  deps.auth = reactive({ identityRevision: 1, isAuthenticated: true });
  vi.mocked(getAttachmentCatalogCapability).mockResolvedValue(true);
  vi.mocked(listAttachmentAssets).mockResolvedValue(page());
  vi.stubGlobal("document", { activeElement: null, createElement: () => ({ click: vi.fn() }) });
  vi.stubGlobal("HTMLElement", class {});
  vi.stubGlobal("window", {});
  vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:test");
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
});
afterEach(() => {
  scopes.splice(0).forEach((scope) => scope.stop());
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("MyAttachmentsView lifecycle", () => {
  it("discards the previous account's late list", async () => {
    let resolve!: (result: ReturnType<typeof page>) => void;
    vi.mocked(listAttachmentAssets).mockReturnValueOnce(
      new Promise((done) => {
        resolve = done;
      }),
    );
    const view = setup();
    await flush();
    (deps.auth as { isAuthenticated: boolean }).isAuthenticated = false;
    (deps.auth as { identityRevision: number }).identityRevision++;
    resolve(page());
    await flush();
    expect(view.items.value).toEqual([]);
  });
  it("rejects stale filter results and resets the page cursor", async () => {
    const view = setup();
    await flush();
    let resolve!: (result: ReturnType<typeof page>) => void;
    vi.mocked(listAttachmentAssets).mockReturnValueOnce(
      new Promise((done) => {
        resolve = done;
      }),
    );
    const first = view.load();
    await flush();
    view.filters.q = "different";
    view.pages.value = ["", "old"];
    vi.mocked(listAttachmentAssets).mockResolvedValueOnce(page([]));
    await view.load(true);
    resolve(page());
    await first;
    expect(view.items.value).toEqual([]);
    expect(view.pages.value).toEqual([""]);
  });
  it("releases preview URLs and rejects a late content response after leaving", async () => {
    const view = setup();
    await flush();
    view.dialog.value = { showModal: vi.fn(), close: vi.fn() };
    vi.mocked(fetchAttachmentAsset).mockResolvedValueOnce(new Blob(["hello"]));
    await view.act(item, "preview");
    expect(view.preview.value).toBeTruthy();
    view.closePreview();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:test");
    let resolve!: (blob: Blob) => void;
    vi.mocked(fetchAttachmentAsset).mockReturnValueOnce(
      new Promise((done) => {
        resolve = done;
      }),
    );
    const pending = view.act(item, "preview");
    (deps.unmount as () => void)();
    resolve(new Blob(["late"]));
    await pending;
    expect(view.preview.value).toBeNull();
    expect(URL.createObjectURL).toHaveBeenCalledTimes(1);
  });
  it("shows cleanup pending and refreshes after deleting", async () => {
    const view = setup();
    await flush();
    vi.mocked(deleteAttachmentAsset).mockResolvedValueOnce(false);
    vi.mocked(listAttachmentAssets).mockResolvedValueOnce(page([]));
    await view.act(item, "delete");
    expect(view.notice.value).toBe("已移除，文件清理待完成");
    expect(view.items.value).toEqual([]);
  });
  it("does not list assets when disabled", async () => {
    vi.mocked(getAttachmentCatalogCapability).mockResolvedValueOnce(false);
    const view = setup();
    await flush();
    expect(view.enabled.value).toBe(false);
    expect(listAttachmentAssets).not.toHaveBeenCalled();
  });

  it("opens PDF in an isolated native viewer and closes it on account change", async () => {
    const popup = { opener: {}, location: { replace: vi.fn() }, close: vi.fn() };
    vi.stubGlobal("window", { open: vi.fn(() => popup) });
    const view = setup();
    await flush();
    vi.mocked(fetchAttachmentAsset).mockResolvedValueOnce(
      new Blob(["%PDF"], { type: "application/pdf" }),
    );
    await view.act({ ...item, content_type: "application/pdf" }, "preview");
    expect(popup.opener).toBeNull();
    expect(popup.location.replace).toHaveBeenCalledWith("blob:test");
    (deps.auth as { identityRevision: number }).identityRevision++;
    expect(popup.close).toHaveBeenCalled();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:test");
  });
});
