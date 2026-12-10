import { effectScope, nextTick, reactive, type Ref } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EgressGrantV1, SourceVersionRefV1 } from "@shared/networkPolicy";
import type { EgressSourceChoiceV1 } from "@shared/networkGrantSelection";

const deps = vi.hoisted(() => ({ auth: null as unknown }));
vi.mock("vue", async (original) => ({ ...(await original<typeof import("vue")>()), onBeforeUnmount: vi.fn(), useSSRContext: () => ({ modules: new Set() }) }));
vi.mock("@/stores/auth", () => ({ useAuthStore: () => deps.auth }));
vi.mock("@/api/networkGrants", () => ({ networkGrantsApi: { sources: vi.fn(), source: vi.fn(), recipients: vi.fn(), list: vi.fn(), create: vi.fn(), setStatus: vi.fn() } }));
import SourceEgressGrants from "./SourceEgressGrants.vue";
import { networkGrantsApi } from "@/api/networkGrants";
import { IdentityApiError } from "@/api/identity";

interface Bindings {
  open: Ref<boolean>; loading: Ref<boolean>; saving: Ref<boolean>; canCreate: Ref<boolean>;
  sources: Ref<EgressSourceChoiceV1[]>; source: Ref<SourceVersionRefV1 | null>; grants: Ref<EgressGrantV1[]>;
  sourceId: Ref<string>; recipientKey: Ref<string>; purpose: Ref<string>; reason: Ref<string>; attachmentStatus: Ref<string>;
  error: Ref<string>; notice: Ref<string>;
  selectedIds: Ref<string[]>; reviewedFiles: Ref<{ name: string; source: SourceVersionRefV1 }[]>;
  toggleBatchMode(): void; selectAllFiles(): Promise<void>; reviewBatch(): Promise<void>;
  loadSources(more?: boolean): Promise<void>; createGrant(): Promise<void>; revoke(grant: EgressGrantV1): Promise<void>;
}
const scopes: ReturnType<typeof effectScope>[] = [];
const source: SourceVersionRefV1 = { kind: "attachment", source_id: "original:raw-a", version: "raw-1", content_hash: "a".repeat(64) };
const grant: EgressGrantV1 = { grant_id: "g1", source_kind: "attachment", source_id: source.source_id, source_version: source.version, content_hash: source.content_hash, destination_id: "approved-cloud", destination_revision: 3, purpose: "ocr", reason: "解析此文件", status: "ACTIVE", revision: 5, approved_by: "owner", approved_at: "2026-09-14T00:00:00Z" };
const choice: EgressSourceChoiceV1 = { source_kind: "attachment", source_id: source.source_id, display_name: "private.pdf", scope_id: "own-session", scope_display_name: "本人的会话", status: "uploaded" };
const schema_version = "network-grant-selection.v1" as const;
function setup(kbId?: string): Bindings {
  const scope = effectScope(); scopes.push(scope);
  return scope.run(() => (SourceEgressGrants as unknown as { setup(p: object, c: object): Bindings }).setup(reactive({ kbId }), { expose() {} }))!;
}
async function flush() { for (let n = 0; n < 8; n++) await nextTick(); }
async function selected(kbId?: string) {
  const panel = setup(kbId); panel.open.value = true; await flush();
  panel.sourceId.value = source.source_id; await flush();
  panel.recipientKey.value = "approved-cloud:3"; panel.purpose.value = "ocr"; panel.reason.value = "解析此文件";
  return panel;
}

describe("file source egress grant controls", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    deps.auth = reactive({ identityRevision: 1, allowed: true, hasCapability() { return this.allowed; } });
    vi.mocked(networkGrantsApi.sources).mockResolvedValue({ schema_version, items: [choice], next_cursor: null });
    vi.mocked(networkGrantsApi.source).mockResolvedValue({ schema_version, source });
    vi.mocked(networkGrantsApi.recipients).mockResolvedValue({ schema_version, model_access_release_id: "release-1", items: [{ destination_id: "approved-cloud", destination_revision: 3, display_name: "已批准服务", service_host: "cloud.example", purposes: ["ocr", "answer"] }] });
    vi.mocked(networkGrantsApi.list).mockResolvedValue({ items: [], next_cursor: null });
  });
  afterEach(() => scopes.splice(0).forEach((scope) => scope.stop()));

  it("loads only an explicit owned attachment status or the selected readable knowledge base", async () => {
    const panel = setup(); panel.open.value = true; await flush();
    expect(networkGrantsApi.sources).toHaveBeenLastCalledWith({ source_kind: "attachment", status: "uploaded", limit: "20" }, expect.anything());
    panel.sourceId.value = source.source_id; await flush();
    panel.attachmentStatus.value = "ready"; await flush();
    expect(networkGrantsApi.sources).toHaveBeenLastCalledWith({ source_kind: "attachment", status: "ready", limit: "20" }, expect.anything());
    expect(panel.sources.value).toEqual([choice]);
    expect(panel.source.value).toBeNull();
    const knowledge = setup("kb-readable"); knowledge.open.value = true; await flush();
    expect(networkGrantsApi.sources).toHaveBeenLastCalledWith({ source_kind: "document", kb_id: "kb-readable", limit: "20" }, expect.anything());
  });

  it("sends only the selected server version, published recipient and selected purpose, then awaits approval", async () => {
    const panel = await selected();
    let resolve!: (value: EgressGrantV1) => void;
    vi.mocked(networkGrantsApi.create).mockReturnValueOnce(new Promise(done => { resolve = done; }));
    const request = panel.createGrant();
    expect(panel.grants.value).toEqual([]);
    expect(networkGrantsApi.create).toHaveBeenCalledWith({ source_kind: "attachment", source_id: source.source_id, source_version: "raw-1", content_hash: source.content_hash, destination_id: "approved-cloud", destination_revision: 3, purpose: "ocr", reason: "解析此文件" }, expect.anything());
    resolve(grant); await request;
    expect(panel.grants.value).toEqual([grant]);
    expect(panel.notice.value).toBe("外发许可已保存");
  });

  it("selects every page of the current knowledge base and submits only the reviewed, still-selected versions", async () => {
    const [first, second, third] = ["doc-a", "doc-b", "doc-c"].map((id): EgressSourceChoiceV1 => ({
      ...choice, source_kind: "document", source_id: id, display_name: `${id}.pdf`, scope_id: "kb-readable", status: "published",
    }));
    vi.mocked(networkGrantsApi.sources).mockResolvedValueOnce({ schema_version, items: [first], next_cursor: first.source_id })
      .mockResolvedValueOnce({ schema_version, items: [first], next_cursor: first.source_id })
      .mockResolvedValueOnce({ schema_version, items: [second, third], next_cursor: null });
    vi.mocked(networkGrantsApi.source).mockImplementation(async (_, id) => ({
      schema_version, source: { ...source, kind: "document", source_id: id, version: `${id}-v1` },
    }));
    vi.mocked(networkGrantsApi.create).mockResolvedValue(grant);
    const panel = setup("kb-readable"); panel.open.value = true; await flush();
    panel.toggleBatchMode(); await panel.selectAllFiles();
    expect(networkGrantsApi.sources).toHaveBeenLastCalledWith({ source_kind: "document", kb_id: "kb-readable", limit: "100", cursor: first.source_id }, expect.anything());
    expect(panel.selectedIds.value).toEqual(["doc-a", "doc-b", "doc-c"]);
    panel.selectedIds.value = ["doc-a", "doc-c"];
    panel.recipientKey.value = "approved-cloud:3"; panel.purpose.value = "answer"; panel.reason.value = "核准回答";
    await panel.createGrant();
    expect(networkGrantsApi.create).not.toHaveBeenCalled();
    await panel.reviewBatch();
    await panel.createGrant();
    expect(vi.mocked(networkGrantsApi.create).mock.calls.map(([payload]) => payload)).toEqual(["doc-a", "doc-c"].map(id => ({
      source_kind: "document", source_id: id, source_version: `${id}-v1`, content_hash: source.content_hash,
      destination_id: "approved-cloud", destination_revision: 3, purpose: "answer", reason: "核准回答",
    })));
    expect(panel.notice.value).toContain("已批准 2 份");
  });

  it("stops on a version conflict and skips already effective licenses after a new review", async () => {
    const items = ["doc-a", "doc-b", "doc-c"].map((id): EgressSourceChoiceV1 => ({
      ...choice, source_kind: "document", source_id: id, display_name: `${id}.pdf`, scope_id: "kb-readable", status: "published",
    }));
    vi.mocked(networkGrantsApi.sources).mockResolvedValue({ schema_version, items, next_cursor: null });
    let versionB = "v1";
    vi.mocked(networkGrantsApi.source).mockImplementation(async (_, id) => ({
      schema_version, source: { ...source, kind: "document", source_id: id, version: id === "doc-b" ? versionB : "v1" },
    }));
    vi.mocked(networkGrantsApi.create).mockResolvedValueOnce(grant)
      .mockRejectedValueOnce(new IdentityApiError("conflict", 409, "source_version_changed"));
    const panel = setup("kb-readable"); panel.open.value = true; await flush();
    panel.toggleBatchMode(); await panel.selectAllFiles(); await panel.reviewBatch();
    panel.recipientKey.value = "approved-cloud:3"; panel.purpose.value = "answer"; panel.reason.value = "核准回答";
    await panel.createGrant();
    expect(panel.error.value).toContain("已确认 1/3 份许可");
    expect(panel.reviewedFiles.value).toEqual([]);
    expect(vi.mocked(networkGrantsApi.create).mock.calls.map(([payload]) => payload.source_id)).toEqual(["doc-a", "doc-b"]);

    versionB = "v2";
    vi.mocked(networkGrantsApi.create).mockClear().mockResolvedValue(grant);
    vi.mocked(networkGrantsApi.list).mockResolvedValueOnce({ items: [], next_cursor: "previous-page" })
      .mockResolvedValueOnce({ items: [{ ...grant, source_kind: "document", source_id: "doc-a", source_version: "v1", purpose: "answer" }], next_cursor: null });
    await panel.reviewBatch(); await panel.createGrant();
    expect(vi.mocked(networkGrantsApi.create).mock.calls.map(([payload]) => [payload.source_id, payload.source_version])).toEqual([["doc-b", "v2"], ["doc-c", "v1"]]);
    expect(panel.notice.value).toBe("已批准 2 份，已有有效许可 1 份。");
  });

  it("uses the server revision to revoke and retains the old state when a conflict occurs", async () => {
    vi.mocked(networkGrantsApi.list).mockResolvedValueOnce({ items: [grant], next_cursor: null });
    const panel = await selected();
    vi.mocked(networkGrantsApi.setStatus).mockRejectedValueOnce(new IdentityApiError("conflict", 409, "revision_conflict"));
    await panel.revoke(grant);
    expect(networkGrantsApi.setStatus).toHaveBeenCalledWith("g1", { expected_revision: 5, status: "REVOKED" }, expect.anything());
    expect(networkGrantsApi.setStatus).toHaveBeenCalledTimes(1);
    expect(panel.grants.value).toEqual([grant]);
    expect(panel.error.value).toContain("请刷新后重新核对");
    vi.mocked(networkGrantsApi.setStatus).mockResolvedValueOnce({ ...grant, status: "REVOKED", revision: 6, revoked_by: "owner" });
    await panel.revoke(grant);
    expect(panel.grants.value[0]).toMatchObject({ status: "REVOKED", revision: 6 });
    expect(panel.notice.value).toContain("若企业预授权仍适用");
    expect(panel.notice.value).toContain("已发送内容无法撤回");
  });

  it("clears private sources and ignores a late approval after identity changes", async () => {
    const panel = await selected();
    let resolve!: (value: EgressGrantV1) => void;
    vi.mocked(networkGrantsApi.create).mockReturnValueOnce(new Promise(done => { resolve = done; }));
    const request = panel.createGrant();
    (deps.auth as { identityRevision: number }).identityRevision++;
    await flush(); resolve(grant); await request;
    expect(panel.open.value).toBe(false);
    expect(panel.sources.value).toEqual([]);
    expect(panel.grants.value).toEqual([]);
    expect(panel.notice.value).toBe("");
  });

  it("does not read or mutate grants when management permission is absent or revoked", async () => {
    const panel = await selected();
    (deps.auth as { allowed: boolean }).allowed = false;
    await flush();
    vi.mocked(networkGrantsApi.sources).mockClear();
    panel.open.value = true; await flush();
    await panel.loadSources(); await panel.createGrant(); await panel.revoke(grant);
    expect(networkGrantsApi.sources).not.toHaveBeenCalled();
    expect(networkGrantsApi.create).not.toHaveBeenCalled();
    expect(networkGrantsApi.setStatus).not.toHaveBeenCalled();
    expect(panel.grants.value).toEqual([]);
  });

  it("drops a delayed source list after the administrator changes account", async () => {
    let resolve!: (value: never) => void;
    vi.mocked(networkGrantsApi.sources).mockReturnValueOnce(new Promise(done => { resolve = done; }));
    const panel = setup(); panel.open.value = true; await flush();
    (deps.auth as { identityRevision: number }).identityRevision++;
    resolve({ schema_version, items: [choice], next_cursor: null } as never); await flush();
    expect(panel.sources.value).toEqual([]);
    expect(panel.loading.value).toBe(false);
  });
});
