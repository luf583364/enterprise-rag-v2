import { flushPromises } from "@vue/test-utils";
import { effectScope, nextTick, reactive, type Ref } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Page from "./ModelConfigPage.vue";
import { modelAccessApi } from "@/api/modelAccess";
import { IdentityApiError } from "@/api/identity";
import { fetchNetworkAvailability } from "@/api/networkPolicy";
import type { NetworkAvailabilityV1 } from "@shared/networkPolicy";
import type { ConnectionWriteV1, ModelAccessDraftV1, ModelAccessReleaseV1, ModelAccessStateV1, ModelPurposeId, ModelNetworkMode, PurposeBindingWriteV1, SearchServiceWriteV1 } from "@shared/modelAccess";

vi.mock("vue", async load => ({ ...await load<typeof import("vue")>(), onBeforeUnmount: vi.fn(), useSSRContext: () => ({ modules: new Set<string>() }) }));
vi.mock("@/stores/auth", () => ({ useAuthStore: () => auth }));
vi.mock("@/stores/dialogue", () => ({ useDialogueStore: () => dialogue }));
vi.mock("@/api/networkPolicy", async load => ({ ...await load<typeof import("@/api/networkPolicy")>(), fetchNetworkAvailability: vi.fn() }));
vi.mock("@/api/modelAccess", () => ({ modelAccessApi: Object.fromEntries(["environment", "providers", "destinations", "draft", "state", "save", "catalog", "refreshCatalog", "test", "validate", "publish", "releases", "release", "rollback", "connectionState", "uploadLogo", "logoUrl"].map(name => [name, vi.fn()])) }));
const auth = reactive({ identityRevision: 0, capabilities: ["model_access.read", "model_access.manage", "model_access.publish"], hasCapability(key: string) { return this.capabilities.includes(key); } });
const dialogue = reactive({ networkBinding: null as { answer_method: string } | null, syncDefaultAnswerModel: vi.fn() });
const initial: ModelAccessDraftV1 = {
  draft_id: "draft-1", revision: 2, connections: [{ connection_id: "conn-1", revision: 1, display_name: "测试云服务", provider_key: "compatible", adapter_id: "openai_compatible", service_kind: "model", base_url: "https://model.test/v1", destination_id: "destination-1", destination_revision: 1, credential_configured: true, credential_source: "encrypted", state: "ready", updated_at: "2026-09-14T00:00:00Z" }],
  models: [{ model_entry_id: "model-1", revision: 1, connection_id: "conn-1", model_id: "test-model", display_name: "测试型号", model_kind: "chat", capabilities: { context_tokens: 32000, max_output_tokens: 4096 }, metadata_provenance: { source: "admin_confirmed", confirmed_by: "owner", confirmed_at: "2026-09-14T00:00:00Z" }, catalog_presence: "manual", validation_state: "ready" }],
  purpose_bindings: [], search_service: null, validation_state: "draft", updated_at: "2026-09-14T00:00:00Z",
};
interface State {
  purposes: { id: ModelPurposeId; label: string; kind: string }[];
  draft: Ref<ModelAccessDraftV1 | undefined>; state: Ref<ModelAccessStateV1 | undefined>; active: Ref<ModelAccessReleaseV1 | undefined>;
  canRead: Ref<boolean>; canManage: Ref<boolean>; canPublish: Ref<boolean>;
  drawerOpen: Ref<boolean>; error: Ref<string>; message: Ref<string>; reason: Ref<string>; pendingBindings: Ref<boolean>;
  bindings: Ref<PurposeBindingWriteV1[]>; search: Ref<SearchServiceWriteV1 | null>;
  activeCapabilityNotice: Ref<string>;
  environment: Ref<import("@shared/modelAccess").EnvironmentModelConfigurationV1 | undefined>;
  environmentError: Ref<string>; environmentNotice: Ref<string>; configurationStatus: Ref<string>;
  availability: Ref<NetworkAvailabilityV1 | null | undefined>; availabilityError: Ref<string>;
  availabilityLoading: Ref<boolean>;
  refreshAvailability(): Promise<void>;
  modelProviders: Ref<{ adapter_ids: string[] }[]>;
  modelConnections: Ref<ModelAccessDraftV1["connections"]>;
  visibleConnections: Ref<ModelAccessDraftV1["connections"]>;
  providerSearch: Ref<string>;
  load(): Promise<void>; saveConnection(value: ConnectionWriteV1, testedModels?: (string | null)[], activation?: { defaultModelId: string }): Promise<void>; saveBindings(): Promise<void>;
  reloadDestinations(): Promise<void>;
  restorePublishedEmbeddings(): void;
  destinations: Ref<import("@/api/modelAccess").ModelDestination[]>;
  assign(purpose: ModelPurposeId, mode: ModelNetworkMode, model: string): void;
  setDefaultModel(mode: ModelNetworkMode, model: string): void;
  saveDefaultModel(mode: ModelNetworkMode, model: string): Promise<void>;
  statusOf(connection: ModelAccessDraftV1["connections"][number]): string;
  modelOptions(kind: string, mode: ModelNetworkMode): {value: string; label: string}[];
  publish(): Promise<void>;
  searchTests: Ref<Record<string, { failed: boolean; text: string }>>;
  testSearchConnection(connection: ModelAccessDraftV1["connections"][number]): Promise<void>;
}
const scopes: ReturnType<typeof effectScope>[] = [];
function setup() { const scope = effectScope(); scopes.push(scope); return scope.run(() => (Page as unknown as { setup(props: object, ctx: object): State }).setup({}, { expose: vi.fn() }))!; }
async function settle() { await flushPromises(); await nextTick(); }
beforeEach(() => {
  dialogue.networkBinding = null;
  vi.resetAllMocks(); auth.capabilities = ["model_access.read", "model_access.manage", "model_access.publish"];
  vi.mocked(modelAccessApi.environment).mockResolvedValue({ schema_version: "environment-models.v1", enabled: false, runtime_mode: null, models: [] });
  vi.mocked(modelAccessApi.draft).mockResolvedValue(structuredClone(initial));
  vi.mocked(modelAccessApi.state).mockResolvedValue({ activation_revision: 0, disabled_connection_ids: [] });
  vi.mocked(modelAccessApi.providers).mockResolvedValue([]);
  vi.mocked(modelAccessApi.destinations).mockResolvedValue([{ destination_id: "destination-1", destination_revision: 1, display_name: "测试接收方", network_mode: "connected", base_url: "https://model.test/v1" }]);
  vi.mocked(modelAccessApi.releases).mockResolvedValue({ items: [], next_cursor: null });
  vi.mocked(fetchNetworkAvailability).mockResolvedValue(null);
});
afterEach(() => scopes.splice(0).forEach(scope => scope.stop()));

describe("model access configuration behavior", () => {
  it("persists the default selection across reload without publishing or probing", async () => {
    const page = setup(); await settle();
    vi.mocked(modelAccessApi.save).mockImplementation(async input => {
      const saved = { ...structuredClone(initial), revision: 3, purpose_bindings: input.purpose_bindings.map(binding => ({ ...binding, model_revision: 1, required_capabilities: [] })) };
      vi.mocked(modelAccessApi.draft).mockResolvedValue(saved);
      return saved;
    });
    await page.saveDefaultModel("connected", "model-1");
    expect(page.pendingBindings.value).toBe(false);
    expect(page.message.value).toContain("刷新后会保留");
    await page.load();
    expect(page.bindings.value.find(binding => binding.purpose_id === "answer")?.model_entry_id).toBe("model-1");
    expect(modelAccessApi.save).toHaveBeenCalledOnce();
    expect(modelAccessApi.publish).not.toHaveBeenCalled();
    expect(modelAccessApi.test).not.toHaveBeenCalled();
  });
  it("keeps a failed default save pending and allows explicit retry", async () => {
    const page = setup(); await settle();
    vi.mocked(modelAccessApi.save).mockRejectedValueOnce(new Error("保存失败"));
    await page.saveDefaultModel("connected", "model-1");
    expect(page.pendingBindings.value).toBe(true);
    expect(page.error.value).toBe("保存失败");
    expect(page.message.value).toBe("");
    expect(page.bindings.value.find(binding => binding.purpose_id === "answer")?.model_entry_id).toBe("model-1");
    vi.mocked(modelAccessApi.save).mockResolvedValue({ ...structuredClone(initial), revision: 3 });
    await page.saveBindings();
    expect(page.pendingBindings.value).toBe(false);
    expect(modelAccessApi.save).toHaveBeenCalledTimes(2);
  });
  it("ignores invalid defaults and read-only default changes", async () => {
    const page = setup(); await settle();
    await page.saveDefaultModel("connected", "unknown-model");
    await page.saveDefaultModel("intranet", "model-1");
    auth.capabilities = ["model_access.read"]; await settle();
    await page.saveDefaultModel("connected", "model-1");
    expect(modelAccessApi.save).not.toHaveBeenCalled();
  });
  it("refreshes addresses without replacing the draft or closing the unsaved connection", async () => {
    const page = setup(); await page.load();
    page.drawerOpen.value = true;
    const original = page.draft.value;
    const updated = [{ destination_id: "deepseek-official", destination_revision: 1, display_name: "DeepSeek", network_mode: "connected" as const, base_url: "https://api.deepseek.com" }];
    vi.mocked(modelAccessApi.destinations).mockResolvedValue(updated);
    await page.reloadDestinations();
    expect(page.destinations.value).toEqual(updated);
    expect(page.draft.value).toBe(original);
    expect(page.drawerOpen.value).toBe(true);
    expect(modelAccessApi.save).not.toHaveBeenCalled();
    expect(modelAccessApi.publish).not.toHaveBeenCalled();
  });
  it("tests only the saved search connection and separates failure from publication", async () => {
    const page = setup(); await settle();
    const connection = { ...initial.connections[0], service_kind: "search" as const, adapter_id: "so_browser", provider_key: "so" };
    vi.mocked(modelAccessApi.test).mockResolvedValue({ status: "passed" } as Awaited<ReturnType<typeof modelAccessApi.test>>);
    await page.testSearchConnection(connection);
    expect(modelAccessApi.test).toHaveBeenCalledWith({ connection_id: connection.connection_id, connection_revision: connection.revision });
    expect(page.searchTests.value[connection.connection_id]).toMatchObject({ failed: false, text: expect.stringContaining("本次连接测试通过") });
    vi.mocked(modelAccessApi.test).mockResolvedValue({ status: "failed", error_code: "SEARCH_VERIFICATION_REQUIRED" } as Awaited<ReturnType<typeof modelAccessApi.test>>);
    await page.testSearchConnection(connection);
    expect(page.searchTests.value[connection.connection_id]).toEqual({ failed: true, text: "搜索站点要求验证，本次测试未通过。" });
    vi.mocked(modelAccessApi.test).mockRejectedValue(new IdentityApiError("denied", 403));
    await page.testSearchConnection(connection);
    expect(page.searchTests.value[connection.connection_id].text).toContain("没有执行此操作的权限");
    expect(modelAccessApi.save).not.toHaveBeenCalled();
    expect(modelAccessApi.publish).not.toHaveBeenCalled();
    expect(page.pendingBindings.value).toBe(false);
    page.state.value!.disabled_connection_ids = [connection.connection_id];
    await page.testSearchConnection(connection);
    auth.capabilities = ["model_access.read"]; await nextTick();
    await page.testSearchConnection(connection);
    expect(modelAccessApi.test).toHaveBeenCalledTimes(3);
  });

  it("discards search test results after identity changes", async () => {
    const page = setup(); await settle();
    let finish!: (value: Awaited<ReturnType<typeof modelAccessApi.test>>) => void;
    vi.mocked(modelAccessApi.test).mockReturnValue(new Promise(resolve => { finish = resolve; }));
    const request = page.testSearchConnection({ ...initial.connections[0], service_kind: "search" });
    auth.identityRevision += 1; await settle();
    finish({ status: "passed" } as Awaited<ReturnType<typeof modelAccessApi.test>>);
    await request;
    expect(page.searchTests.value).toEqual({});
  });
  it.each(["passed", "validation_failed", "test_failed"])("saving and enabling a connection handles %s without duplicate answer probes", async outcome => {
    const page = setup(); await settle();
    const release: ModelAccessReleaseV1 = { ...structuredClone(initial), release_id: "release-old", created_at: initial.updated_at, created_by: "owner", source_draft_revision: initial.revision, change_reason: "existing" };
    page.state.value!.active_release_id = release.release_id;
    page.active.value = release;
    page.bindings.value = [
      { purpose_id: "answer", network_mode: "connected", model_entry_id: "model-1", timeout_seconds: 60 },
      { purpose_id: "analysis_planning", network_mode: "connected", model_entry_id: "model-1", timeout_seconds: 30 },
    ];
    vi.mocked(modelAccessApi.save).mockImplementation(async input => ({
      ...structuredClone(initial), revision: input.expected_revision + 1,
      purpose_bindings: input.purpose_bindings.map(binding => ({ ...binding, model_revision: 1, required_capabilities: [] })),
    }));
    vi.mocked(modelAccessApi.validate).mockResolvedValue({ draft_revision: 4, status: "validation_failed", issues: outcome === "validation_failed"
      ? [{ code: "MODEL_NOT_CONFIGURED", field_path: "purpose_bindings" }]
      : [{ code: "MODEL_TEST_REQUIRED", field_path: "purpose_bindings.1" }] });
    vi.mocked(modelAccessApi.test).mockResolvedValue({ status: outcome === "test_failed" ? "failed" : "passed" } as Awaited<ReturnType<typeof modelAccessApi.test>>);
    vi.mocked(modelAccessApi.publish).mockResolvedValue({ release, state: { activation_revision: 1, active_release_id: release.release_id, disabled_connection_ids: [] } });
    await page.saveConnection({ connection_id: "conn-1", input: initial.connections[0], credential: { action: "retain" }, models: initial.models }, ["test-model"], { defaultModelId: "test-model" });
    expect(modelAccessApi.save).toHaveBeenCalledTimes(2);
    const assignments = vi.mocked(modelAccessApi.save).mock.calls[1][0].purpose_bindings;
    expect(assignments.find(item => item.purpose_id === "analysis_planning")).toEqual({ purpose_id: "analysis_planning", network_mode: "connected", model_entry_id: "model-1", timeout_seconds: 30 });
    if (outcome === "passed") {
      expect(modelAccessApi.publish).toHaveBeenCalledOnce();
      expect(modelAccessApi.test).toHaveBeenCalledTimes(2);
      expect(vi.mocked(modelAccessApi.test).mock.calls.map(([input]) => input.purpose_id)).toEqual(["answer", "query_understanding"]);
    } else {
      expect(modelAccessApi.publish).not.toHaveBeenCalled();
      expect(page.error.value).not.toBe("");
      expect(page.draft.value?.revision).toBe(4);
      if (outcome === "validation_failed") expect(modelAccessApi.test).not.toHaveBeenCalled();
    }
  });

  it("does not combine activation with existing unpublished changes or missing publish permission", async () => {
    const page = setup(); await settle();
    const connection: ConnectionWriteV1 = { connection_id: "conn-1", input: initial.connections[0], credential: { action: "retain" }, models: initial.models };
    await page.saveConnection(connection, ["test-model"], { defaultModelId: "test-model" });
    expect(page.error.value).toContain("已有未发布修改");
    auth.capabilities = ["model_access.read", "model_access.manage"];
    await page.saveConnection(connection, ["test-model"], { defaultModelId: "test-model" });
    expect(page.error.value).toContain("发布权限");
    expect(modelAccessApi.save).not.toHaveBeenCalled();
    expect(modelAccessApi.test).not.toHaveBeenCalled();
    expect(modelAccessApi.publish).not.toHaveBeenCalled();
  });

  it("names the failed saved model and retains the published release", async () => {
    const page = setup(); await settle();
    const saved = structuredClone(initial);
    saved.revision = 3;
    saved.models[0].model_id = "glm-5.3";
    vi.mocked(modelAccessApi.save).mockResolvedValue(saved);
    vi.mocked(modelAccessApi.test).mockResolvedValue({ status: "failed", error_code: "MODEL_PROVIDER_REJECTED" } as Awaited<ReturnType<typeof modelAccessApi.test>>);
    await page.saveConnection({ connection_id: "conn-1", input: initial.connections[0], credential: { action: "retain" }, models: saved.models }, ["glm-5.3", "glm-5.2"]);
    expect(page.error.value).toContain("模型 glm-5.3");
    expect(page.error.value).toContain("MODEL_PROVIDER_REJECTED");
    expect(page.error.value).toContain("未发布本次修改");
    expect(page.draft.value?.revision).toBe(3);
    expect(modelAccessApi.test).toHaveBeenCalledTimes(1);
    expect(modelAccessApi.publish).not.toHaveBeenCalled();
  });

  it("automatically shows environment models without inserting them in the editable draft", async () => {
    vi.mocked(modelAccessApi.environment).mockResolvedValue({
      schema_version: "environment-models.v1", enabled: true, runtime_mode: "compatibility",
      models: [{ provider_key: "glm", model_id: "glm-test", role: "primary", credential_configured: true }],
    });
    const page = setup(); await settle();
    expect(page.environment.value?.models[0].model_id).toBe("glm-test");
    expect(page.configurationStatus.value).toBe("环境配置已识别");
    expect(page.environmentNotice.value).toContain("连接状态尚未测试");
    await page.load();
    expect(page.environment.value?.models).toHaveLength(1);
    expect(page.draft.value?.connections).toHaveLength(1);
    expect(modelAccessApi.save).not.toHaveBeenCalled();
    expect(modelAccessApi.test).not.toHaveBeenCalled();
    expect(modelAccessApi.publish).not.toHaveBeenCalled();
    auth.capabilities = []; auth.identityRevision += 1; await nextTick();
    expect(page.environment.value).toBeUndefined();
  });
  it("keeps managed configuration usable if environment synchronization fails", async () => {
    vi.mocked(modelAccessApi.environment).mockRejectedValue(new Error("读取失败"));
    const page = setup(); await settle();
    expect(page.draft.value?.revision).toBe(2);
    expect(page.environmentError.value).toContain("环境配置同步失败");
    expect(page.environment.value).toBeUndefined();
    expect(page.error.value).toBe("");
    vi.mocked(modelAccessApi.environment).mockResolvedValue({ schema_version: "environment-models.v1", enabled: false, runtime_mode: null, models: [] });
    await page.load();
    expect(page.environmentError.value).toBe("");
    expect(page.configurationStatus.value).toBe("草稿尚未发布");
  });
  it("reports published runtime selection without claiming environment models are active", async () => {
    vi.mocked(modelAccessApi.environment).mockResolvedValue({
      schema_version: "environment-models.v1", enabled: true, runtime_mode: "managed",
      models: [{ provider_key: "glm", model_id: "glm-test", role: "primary", credential_configured: true }],
    });
    const page = setup(); await settle();
    expect(page.configurationStatus.value).toBe("发布配置管理中");
    expect(page.environmentNotice.value).toContain("以下环境模型仅供核对");
  });
  it("filters the server directory and preserves every configured connection without granting access or writing", async () => {
    vi.mocked(modelAccessApi.providers).mockResolvedValue([
      { provider_key: "compatible", display_name: "兼容服务", adapter_ids: ["openai_compatible"], catalog_discovery: "unsupported" },
      { provider_key: "deepseek", display_name: "DeepSeek", adapter_ids: ["openai_compatible"], catalog_discovery: "unsupported" },
      { provider_key: "bing", display_name: "Bing", adapter_ids: ["bing_browser"], catalog_discovery: "unsupported" },
    ]);
    const state = setup(); await state.load();
    state.draft.value!.connections.push({ ...state.draft.value!.connections[0], connection_id: "second-connection" });
    expect(state.visibleConnections.value).toHaveLength(2);
    expect(state.modelProviders.value).toHaveLength(2);
    state.providerSearch.value = "  DEEPSEEK  ";
    expect(state.visibleConnections.value).toHaveLength(0);
    state.providerSearch.value = "兼容服务";
    expect(state.visibleConnections.value).toHaveLength(2);
    state.providerSearch.value = "COMPATIBLE";
    expect(state.visibleConnections.value).toHaveLength(2);
    state.providerSearch.value = "unknown";
    expect(state.visibleConnections.value).toHaveLength(0);
    expect(modelAccessApi.save).not.toHaveBeenCalled();
    expect(modelAccessApi.test).not.toHaveBeenCalled();
  });

  it("refreshes authoritative eligibility without losing edits or testing/publishing models", async () => {
    const eligible: NetworkAvailabilityV1 = { contract_version: "model-access.v1", availability_revision: "eligible",
      methods: ["cloud", "intranet", "web_search"].map(answer_method => ({
        answer_method: answer_method as "cloud" | "intranet" | "web_search", available: false,
        reason_code: "purpose_model_unavailable", recipients: [], model_summary: [],
      })) };
    vi.mocked(fetchNetworkAvailability).mockResolvedValue(eligible);
    const page = setup(); await settle();
    await vi.waitFor(() => expect(page.availability.value).toEqual(eligible));
    page.assign("answer", "connected", "model-1");
    const edits = JSON.stringify(page.bindings.value);
    vi.mocked(fetchNetworkAvailability).mockRejectedValue(new Error("private provider detail"));
    await page.refreshAvailability();
    expect(page.availability.value).toEqual(eligible);
    expect(page.availabilityError.value).toContain("配置与草稿已保留");
    expect(page.availabilityError.value).not.toContain("private provider detail");
    expect(page.pendingBindings.value).toBe(true);
    expect(JSON.stringify(page.bindings.value)).toBe(edits);
    expect(modelAccessApi.save).not.toHaveBeenCalled();
    expect(modelAccessApi.test).not.toHaveBeenCalled();
    expect(modelAccessApi.publish).not.toHaveBeenCalled();
  });
  it("keeps the previous result during refresh and ignores a superseded response", async () => {
    const page = setup(); await settle();
    const previous: NetworkAvailabilityV1 = { contract_version: "model-access.v1", availability_revision: "previous", methods: [] };
    page.availability.value = previous;
    let finish!: (value: NetworkAvailabilityV1 | null) => void;
    vi.mocked(fetchNetworkAvailability).mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
    const pending = page.refreshAvailability();
    expect(page.availability.value).toEqual(previous);
    expect(page.availabilityLoading.value).toBe(true);
    const latest = { ...previous, availability_revision: "latest" };
    vi.mocked(fetchNetworkAvailability).mockResolvedValueOnce(latest);
    await page.refreshAvailability();
    finish(previous); await pending;
    expect(page.availability.value).toEqual(latest);
    expect(page.availabilityLoading.value).toBe(false);
  });
  it("discards availability responses from a previous identity", async () => {
    let finish!: (value: NetworkAvailabilityV1 | null) => void;
    vi.mocked(fetchNetworkAvailability).mockReturnValue(new Promise(resolve => { finish = resolve; }));
    const page = setup(); await settle();
    await vi.waitFor(() => expect(fetchNetworkAvailability).toHaveBeenCalledOnce());
    auth.capabilities = []; auth.identityRevision += 1; await nextTick();
    finish({ contract_version: "model-access.v1", availability_revision: "old-actor", methods: [] });
    await settle();
    expect(page.availability.value).toBeUndefined();
  });
  it("loads authoritative configuration without claiming saved/tested connections are enabled", async () => {
    const page = setup(); await settle();
    expect(page.draft.value?.connections[0].display_name).toBe("测试云服务");
    expect(page.statusOf(initial.connections[0])).toBe("连接已就绪 · 尚未发布");
    expect(page.modelOptions("chat", "intranet")).toEqual([{ value: "", label: "未配置" }]);
    expect(page.modelOptions("chat", "connected")).toHaveLength(2);
  });
  it("states when the active text model is not enough for knowledge-base answers", async () => {
    const page = setup(); await settle();
    page.active.value = {
      release_id: "release-1", created_at: "2026-09-16T00:00:00Z", created_by: "owner",
      source_draft_revision: 2, connections: structuredClone(initial.connections),
      models: structuredClone(initial.models), search_service: null, change_reason: "text ready",
      purpose_bindings: [{ purpose_id: "answer", network_mode: "connected", model_entry_id: "model-1", model_revision: 1, timeout_seconds: 30, required_capabilities: [] }],
    };
    await nextTick();
    expect(page.activeCapabilityNotice.value).toBe("模型配置已发布；知识库问答是否可用以当前运行状态为准。");
  });
  it("keeps search providers and search connections out of the model-service entry", async () => {
    vi.mocked(modelAccessApi.providers).mockResolvedValue([
      { provider_key: "glm", display_name: "GLM", adapter_ids: ["glm"], catalog_discovery: "public" },
      { provider_key: "brave", display_name: "Search", adapter_ids: ["brave_search"], catalog_discovery: "unsupported" },
    ]);
    vi.mocked(modelAccessApi.draft).mockResolvedValue({
      ...structuredClone(initial),
      connections: [...structuredClone(initial.connections), { ...structuredClone(initial.connections[0]), connection_id: "search-1", service_kind: "search", adapter_id: "brave_search" }],
    });
    const page = setup(); await settle();
    expect(page.modelProviders.value.map(item => item.adapter_ids[0])).toEqual(["glm"]);
    expect(page.modelConnections.value.map(item => item.connection_id)).toEqual(["conn-1"]);
  });
  it("does not load configuration without read permission", async () => {
    auth.capabilities = []; const page = setup(); await settle();
    expect(modelAccessApi.draft).not.toHaveBeenCalled();
    expect(modelAccessApi.environment).not.toHaveBeenCalled(); expect(page.canManage.value).toBe(false);
  });
  it("keeps read/manage/publish permissions distinct", async () => {
    auth.capabilities = ["model_access.read"]; const page = setup(); await settle();
    expect(page.canRead.value).toBe(true); expect(page.canManage.value).toBe(false); expect(page.canPublish.value).toBe(false);
    auth.capabilities.push("model_access.manage"); await nextTick(); expect(page.canManage.value).toBe(true); expect(page.canPublish.value).toBe(false);
  });
  it("saves full versioned draft with write-only credentials without publishing it", async () => {
    const page = setup(); await settle();
    const saved = { ...structuredClone(initial), revision: 3 }; vi.mocked(modelAccessApi.save).mockResolvedValue(saved);
    page.assign("answer", "connected", "model-1"); await page.saveBindings();
    const payload = vi.mocked(modelAccessApi.save).mock.calls[0][0];
    expect(payload.expected_revision).toBe(2); expect(payload.connections[0].credential).toEqual({ action: "retain" });
    expect(payload.connections[0].models[0].metadata_provenance).not.toHaveProperty("confirmed_by");
    expect(payload.purpose_bindings[0]).toMatchObject({ purpose_id: "answer", network_mode: "connected", model_entry_id: "model-1" });
    expect(modelAccessApi.publish).not.toHaveBeenCalled(); expect(page.draft.value?.revision).toBe(3);
  });
  it("preserves non-sensitive edits on conflict and never silently overwrites", async () => {
    const page = setup(); await settle(); page.assign("answer", "connected", "model-1");
    vi.mocked(modelAccessApi.save).mockRejectedValue(new IdentityApiError("conflict", 409, "MODEL_DRAFT_CONFLICT"));
    await page.saveBindings(); expect(page.bindings.value[0].model_entry_id).toBe("model-1");
    expect(page.error.value).toContain("当前输入已保留"); expect(page.draft.value?.revision).toBe(2);
  });
  it("discards old identity reads and closes the credential drawer", async () => {
    let finish!: (value: ModelAccessDraftV1) => void;
    vi.mocked(modelAccessApi.draft).mockReturnValue(new Promise(resolve => { finish = resolve; }));
    const page = setup(); page.drawerOpen.value = true; auth.capabilities = []; auth.identityRevision += 1; await nextTick();
    finish(structuredClone(initial)); await settle();
    expect(page.draft.value).toBeUndefined(); expect(page.drawerOpen.value).toBe(false);
  });
  it("shows disabled feature explicitly without invented inventory", async () => {
    vi.mocked(modelAccessApi.draft).mockRejectedValue(new IdentityApiError("disabled", 503, "MODEL_ACCESS_DISABLED"));
    const page = setup(); await settle(); expect(page.draft.value).toBeUndefined(); expect(page.error.value).toContain("尚未启用");
  });
  it("assigns a default across text tasks while preserving overrides, other modes and specialized models", async () => {
    const page = setup(); await settle();
    page.assign("answer", "connected", "old-default");
    page.assign("query_rewrite", "connected", "old-default");
    page.assign("conversation_title", "connected", "custom-title");
    page.assign("embedding", "connected", "vector-model");
    page.assign("answer", "intranet", "local-model");
    page.setDefaultModel("connected", "model-1");
    const assigned = (purpose: ModelPurposeId, mode: ModelNetworkMode = "connected") => page.bindings.value.find(item => item.purpose_id === purpose && item.network_mode === mode)?.model_entry_id;
    expect(assigned("answer")).toBe("model-1"); expect(assigned("query_rewrite")).toBe("model-1");
    expect(assigned("knowledge_analysis")).toBe("model-1");
    expect(assigned("conversation_title")).toBe("custom-title"); expect(assigned("embedding")).toBe("vector-model");
    expect(assigned("answer", "intranet")).toBe("local-model");
    expect(modelAccessApi.save).not.toHaveBeenCalled(); expect(modelAccessApi.publish).not.toHaveBeenCalled();
    page.setDefaultModel("intranet", "model-1");
    expect(assigned("answer", "intranet")).toBe("local-model");
  });
  it("offers analysis planning as a separate explicit assignment", async () => {
    const page = setup(); await settle();
    expect(page.purposes.find(item => item.id === "analysis_planning")).toMatchObject({ kind: "chat", label: "分析规划" });
    expect(page.bindings.value.some(item => item.purpose_id === "analysis_planning")).toBe(false);
    page.assign("analysis_planning", "connected", "model-1");
    expect(page.bindings.value).toEqual([{ purpose_id: "analysis_planning", network_mode: "connected", model_entry_id: "model-1", timeout_seconds: 60 }]);
    expect(modelAccessApi.save).not.toHaveBeenCalled();
    expect(modelAccessApi.test).not.toHaveBeenCalled();
    expect(modelAccessApi.publish).not.toHaveBeenCalled();
  });
  it.each([undefined, "old-default", "explicit-planner"])("never inherits, changes or clears planning through the default chat model (%s)", async planningModel => {
    const page = setup(); await settle();
    page.assign("answer", "connected", "old-default");
    page.assign("embedding", "connected", "vector-model");
    page.assign("analysis_planning", "intranet", "local-planner");
    if (planningModel) page.assign("analysis_planning", "connected", planningModel);
    const planningBefore = page.bindings.value.filter(item => item.purpose_id === "analysis_planning").map(item => ({ ...item }));
    page.setDefaultModel("connected", "model-1");
    expect(page.bindings.value.find(item => item.purpose_id === "answer" && item.network_mode === "connected")?.model_entry_id).toBe("model-1");
    expect(page.bindings.value.filter(item => item.purpose_id === "analysis_planning")).toEqual(planningBefore);
    page.setDefaultModel("connected", "");
    expect(page.bindings.value.filter(item => item.purpose_id === "analysis_planning")).toEqual(planningBefore);
    expect(page.bindings.value.find(item => item.purpose_id === "embedding")?.model_entry_id).toBe("vector-model");
    expect(modelAccessApi.save).not.toHaveBeenCalled(); expect(modelAccessApi.publish).not.toHaveBeenCalled();
  });
  it("checks the explicitly assigned planner with the structured protocol only on publish", async () => {
    const page = setup(); await settle();
    page.assign("analysis_planning", "connected", "model-1");
    const saved = { ...structuredClone(initial), revision: 3, purpose_bindings: page.bindings.value.map(item => ({ ...item, model_revision: 1, required_capabilities: ["structured_output" as const] })) };
    vi.mocked(modelAccessApi.save).mockResolvedValue(saved);
    vi.mocked(modelAccessApi.validate).mockResolvedValue({ draft_revision: 3, status: "validation_failed",
      issues: saved.purpose_bindings.map((_, index) => ({ code: "MODEL_TEST_REQUIRED", field_path: `purpose_bindings.${index}` })) });
    vi.mocked(modelAccessApi.test).mockResolvedValue({ status: "passed" } as Awaited<ReturnType<typeof modelAccessApi.test>>);
    vi.mocked(modelAccessApi.publish).mockResolvedValue({ release: { ...saved, release_id: "release-1", created_at: "2026-10-21T00:00:00Z", created_by: "owner", source_draft_revision: 3, change_reason: "显式分配规划模型" }, state: { activation_revision: 1, active_release_id: "release-1", disabled_connection_ids: [] } });
    expect(modelAccessApi.save).not.toHaveBeenCalled(); expect(modelAccessApi.test).not.toHaveBeenCalled();
    expect(modelAccessApi.publish).not.toHaveBeenCalled();
    await page.publish();
    expect(vi.mocked(modelAccessApi.save).mock.calls[0][0].purpose_bindings).toEqual([{ purpose_id: "analysis_planning", network_mode: "connected", model_entry_id: "model-1", timeout_seconds: 60 }]);
    expect(modelAccessApi.test).toHaveBeenCalledOnce();
    expect(modelAccessApi.test).toHaveBeenCalledWith(expect.objectContaining({ purpose_id: "query_understanding", model_id: "test-model" }));
    expect(modelAccessApi.publish).toHaveBeenCalledOnce();
  });
  it("saves, checks and enables from one explicit action using saved credentials", async () => {
    const page = setup(); await settle(); page.setDefaultModel("connected", "model-1");
    const saved = { ...structuredClone(initial), revision: 3, purpose_bindings: page.bindings.value.map(item => ({ ...item, model_revision: 1, required_capabilities: [] })) };
    vi.mocked(modelAccessApi.save).mockResolvedValue(saved);
    vi.mocked(modelAccessApi.validate).mockResolvedValue({ draft_revision: 3, status: "validation_failed",
      issues: saved.purpose_bindings.map((_, index) => ({ code: "MODEL_TEST_REQUIRED", field_path: `purpose_bindings.${index}` })) });
    vi.mocked(modelAccessApi.test).mockResolvedValue({ status: "passed" } as Awaited<ReturnType<typeof modelAccessApi.test>>);
    const release = { ...saved, release_id: "release-1", created_at: "2026-09-14T00:00:00Z", created_by: "admin", source_draft_revision: 3, change_reason: "更新模型配置" };
    vi.mocked(modelAccessApi.publish).mockResolvedValue({ release, state: { activation_revision: 1, active_release_id: "release-1", disabled_connection_ids: [] } });
    vi.mocked(modelAccessApi.draft).mockResolvedValue(saved);
    vi.mocked(modelAccessApi.state).mockResolvedValue({ activation_revision: 1, active_release_id: "release-1", disabled_connection_ids: [] });
    vi.mocked(modelAccessApi.release).mockResolvedValue(release);
    await page.publish();
    expect(modelAccessApi.save).toHaveBeenCalledOnce(); expect(modelAccessApi.validate).toHaveBeenCalledWith(3);
    expect(modelAccessApi.publish).toHaveBeenCalledWith(3, 0, "更新模型配置");
    expect(modelAccessApi.test).toHaveBeenCalledTimes(2);
    expect(modelAccessApi.test).toHaveBeenCalledWith(expect.objectContaining({ connection_id: "conn-1", connection_revision: 1, model_id: "test-model", purpose_id: "answer" }));
    expect(modelAccessApi.test).toHaveBeenCalledWith(expect.objectContaining({ connection_id: "conn-1", connection_revision: 1, model_id: "test-model", purpose_id: "query_understanding" }));
    expect(vi.mocked(modelAccessApi.test).mock.calls.every(([value]) => !("credential" in value))).toBe(true);
    await page.publish();
    expect(modelAccessApi.publish).toHaveBeenCalledOnce();
    page.assign("answer", "connected", "model-1");
    vi.mocked(modelAccessApi.validate).mockResolvedValue({ draft_revision: 3, status: "ready", issues: [] });
    await page.publish();
    expect(modelAccessApi.publish).toHaveBeenCalledTimes(2);
    expect(modelAccessApi.test).toHaveBeenCalledTimes(2);
  });
  it("retains saved configuration and stops enabling on failed test or incomplete parameters", async () => {
    const page = setup(); await settle(); page.assign("answer", "connected", "model-1");
    vi.mocked(modelAccessApi.save).mockResolvedValue({ ...structuredClone(initial), purpose_bindings: page.bindings.value.map(item => ({ ...item, model_revision: 1, required_capabilities: [] })) });
    vi.mocked(modelAccessApi.validate).mockResolvedValue({ draft_revision: 2, status: "validation_failed", issues: [{ code: "MODEL_INDEX_INCOMPATIBLE", field_path: "purpose_bindings.connected.embedding" }] });
    await page.publish();
    expect(page.error.value).toContain("需先完成兼容索引准备（向量化）");
    expect(modelAccessApi.test).not.toHaveBeenCalled(); expect(modelAccessApi.publish).not.toHaveBeenCalled();
    vi.mocked(modelAccessApi.validate).mockResolvedValue({ draft_revision: 2, status: "validation_failed", issues: [{ code: "MODEL_TEST_REQUIRED", field_path: "purpose_bindings.0" }] });
    vi.mocked(modelAccessApi.test).mockResolvedValue({ status: "failed" } as Awaited<ReturnType<typeof modelAccessApi.test>>);
    await page.publish(); expect(modelAccessApi.publish).not.toHaveBeenCalled();
    expect(page.error.value).toContain("回答生成测试失败");
  });
  it("identifies the shared JSON probe when the title binding fails verification", async () => {
    const page = setup(); await settle(); page.assign("conversation_title", "connected", "model-1");
    vi.mocked(modelAccessApi.save).mockResolvedValue({ ...structuredClone(initial), purpose_bindings: page.bindings.value.map(item => ({ ...item, model_revision: 1, required_capabilities: [] })) });
    vi.mocked(modelAccessApi.validate).mockResolvedValue({ draft_revision: 2, status: "validation_failed", issues: [{ code: "MODEL_TEST_REQUIRED", field_path: "purpose_bindings.0" }] });
    vi.mocked(modelAccessApi.test).mockResolvedValue({ status: "failed", error_code: "MODEL_PROBE_INVALID_JSON_REPLY" } as Awaited<ReturnType<typeof modelAccessApi.test>>);
    await page.publish();
    expect(page.error.value).toContain("结构化 JSON 回复测试失败（MODEL_PROBE_INVALID_JSON_REPLY）");
    expect(modelAccessApi.publish).not.toHaveBeenCalled();
  });
  it.each([
    ["egress_destination_denied", "模型服务地址未通过安全校验，请检查服务地址、DNS 解析及代理设置。"],
    ["network_permission_denied", "当前账号没有执行此操作的权限。"],
  ])("distinguishes %s and clears stale connection progress", async (code, message) => {
    const page = setup(); await settle(); page.assign("answer", "connected", "model-1");
    vi.mocked(modelAccessApi.save).mockResolvedValue({ ...structuredClone(initial), purpose_bindings: page.bindings.value.map(item => ({ ...item, model_revision: 1, required_capabilities: [] })) });
    vi.mocked(modelAccessApi.validate).mockResolvedValue({ draft_revision: 2, status: "validation_failed", issues: [{ code: "MODEL_TEST_REQUIRED", field_path: "purpose_bindings.0" }] });
    vi.mocked(modelAccessApi.test).mockRejectedValue(new IdentityApiError("denied", 403, code));
    await page.publish();
    expect(page.error.value).toBe(message);
    expect(page.message.value).toBe("");
    expect(page.draft.value?.purpose_bindings).toHaveLength(1);
    expect(modelAccessApi.publish).not.toHaveBeenCalled();
  });
  it("reports an OCR timeout without publishing or leaving stale progress", async () => {
    const page = setup(); await settle(); page.assign("ocr", "connected", "model-1");
    vi.mocked(modelAccessApi.save).mockResolvedValue({ ...structuredClone(initial), purpose_bindings: page.bindings.value.map(item => ({ ...item, model_revision: 1, required_capabilities: [] })) });
    vi.mocked(modelAccessApi.validate).mockResolvedValue({ draft_revision: 2, status: "validation_failed", issues: [{ code: "MODEL_TEST_REQUIRED", field_path: "purpose_bindings.0" }] });
    vi.mocked(modelAccessApi.test).mockResolvedValue({ status: "failed", error_code: "MODEL_PROVIDER_TIMEOUT" } as Awaited<ReturnType<typeof modelAccessApi.test>>);
    await page.publish();
    expect(page.error.value).toBe("文字识别测试超时，服务未在测试时限内响应，请稍后重试。");
    expect(page.message.value).toBe("");
    expect(modelAccessApi.publish).not.toHaveBeenCalled();
  });
  it("explains missing assignments instead of leaving enablement as a dead button", async () => {
    const page = setup(); await settle();
    vi.mocked(modelAccessApi.validate).mockResolvedValue({
      draft_revision: 2,
      status: "validation_failed",
      issues: [
        { code: "MODEL_NOT_CONFIGURED", field_path: "purpose_bindings" },
        { code: "MODEL_NOT_CONFIGURED", field_path: "purpose_bindings.connected.embedding" },
      ],
    });
    await page.publish();
    expect(modelAccessApi.validate).toHaveBeenCalledWith(2);
    expect(page.error.value).toBe("暂不能发布：请选择模型（默认模型）；云端问答 · 请选择模型（向量化）");
    expect(modelAccessApi.publish).not.toHaveBeenCalled();
  });
  it("restores only the published embedding assignments and reports the failing mode", async () => {
    const page = setup(); await settle();
    const vector = { ...initial.models[0], model_entry_id: "cloud-vector", model_kind: "embedding" as const };
    page.draft.value!.models.push(vector);
    const binding = { purpose_id: "embedding" as const, network_mode: "connected" as const, model_entry_id: vector.model_entry_id,
      timeout_seconds: 34, model_revision: 1, required_capabilities: [] };
    page.active.value = { ...initial, release_id: "active", purpose_bindings: [binding],
      created_at: initial.updated_at, created_by: "owner", source_draft_revision: 1, change_reason: "initial" };
    page.assign("analysis_planning", "connected", "model-1");
    page.assign("embedding", "intranet", "local-vector");
    vi.mocked(modelAccessApi.save).mockResolvedValue({ ...initial, purpose_bindings: page.bindings.value.map(b => ({ ...b, model_revision: 1, required_capabilities: [] })), models: [vector] });
    vi.mocked(modelAccessApi.validate).mockResolvedValue({ draft_revision: 2, status: "validation_failed", issues: [
      { code: "MODEL_INDEX_INCOMPATIBLE", field_path: "purpose_bindings.1" },
      { code: "MODEL_NOT_CONFIGURED", field_path: "purpose_bindings.connected.embedding" },
    ] });
    await page.publish();
    expect(page.error.value).toContain("内网问答 · 需先完成兼容索引准备（向量化）");
    expect(page.error.value).toContain("云端问答 · 请选择模型（向量化）");
    page.restorePublishedEmbeddings();
    expect(page.bindings.value.map(b => [b.network_mode, b.purpose_id, b.model_entry_id, b.timeout_seconds])).toEqual([
      ["connected", "analysis_planning", "model-1", 60], ["connected", "embedding", "cloud-vector", 34],
    ]);
    expect(page.pendingBindings.value).toBe(true);
    expect(modelAccessApi.publish).not.toHaveBeenCalled();
  });
});
