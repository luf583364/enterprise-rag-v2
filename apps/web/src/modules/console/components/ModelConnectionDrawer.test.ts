import { effectScope, nextTick, reactive, type Ref } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Panel from "./ModelSettingsPanel.vue";
import Drawer from "./ModelConnectionDrawer.vue";
import { modelAccessApi, type ModelDestination } from "@/api/modelAccess";
import type { CatalogSnapshotV1, ConnectionDraftV1, ConnectionWriteV1, ModelEntryV1, ProviderDescriptorV1 } from "@shared/modelAccess";

vi.mock("vue", async load => ({ ...await load<typeof import("vue")>(), useSSRContext: () => ({ modules: new Set<string>() }) }));
vi.mock("@/api/modelAccess", () => ({ modelAccessApi: { catalog: vi.fn(), refreshCatalog: vi.fn(), test: vi.fn(), uploadLogo: vi.fn() } }));

const destination: ModelDestination = { destination_id: "approved", destination_revision: 3, display_name: "Approved service", network_mode: "connected", base_url: "https://open.bigmodel.cn/api/paas/v4" };
const openaiDestination = { ...destination, base_url: "https://api.openai.com/v1" };
const deepseekDestination = { ...destination, destination_id: "deepseek-official", base_url: "https://api.deepseek.com", display_name: "DeepSeek 官方 API" };
const kimiDestination = { ...destination, destination_id: "moonshot-cn-official", base_url: "https://api.moonshot.cn/v1", display_name: "Kimi 中国站官方 API" };
const bingDestination = { ...destination, destination_id: "bing-public", base_url: "https://www.bing.com", display_name: "Bing 公共网页搜索" };
const providers: ProviderDescriptorV1[] = [
  { provider_key: "glm", display_name: "GLM", adapter_ids: ["glm"], catalog_discovery: "unsupported" },
  { provider_key: "openai", display_name: "OpenAI", adapter_ids: ["openai_compatible"], catalog_discovery: "authenticated" },
  { provider_key: "deepseek", display_name: "DeepSeek", adapter_ids: ["openai_compatible"], catalog_discovery: "authenticated" },
  { provider_key: "moonshot", display_name: "Kimi · Moonshot", adapter_ids: ["openai_compatible"], catalog_discovery: "authenticated" },
  { provider_key: "bing", display_name: "Bing", adapter_ids: ["bing_browser"], catalog_discovery: "unsupported" },
  { provider_key: "ollama", display_name: "Ollama", adapter_ids: ["ollama"], catalog_discovery: "public" },
  { provider_key: "custom", display_name: "Custom", adapter_ids: ["openai_compatible", "jina_rerank"], catalog_discovery: "unsupported" },
  { provider_key: "brave", display_name: "Search", adapter_ids: ["brave_search"], catalog_discovery: "unsupported" },
];
const connection: ConnectionDraftV1 = { ...destination, connection_id: "connection", revision: 1, provider_key: "glm", adapter_id: "glm", service_kind: "model", credential_configured: true, credential_source: "encrypted", state: "draft", updated_at: "2026-09-14T00:00:00Z" };
const snapshot = (id: string): CatalogSnapshotV1 => ({ catalog_version: id, entries: [], refresh_state: "fresh" });
interface Props { connection?: ConnectionDraftV1; existingConnections?: ConnectionDraftV1[]; defaultModes?: string[]; initialProviderKey?: string; models: ModelEntryV1[]; providers: ProviderDescriptorV1[]; destinations: ModelDestination[]; saving: boolean; error: string; canActivate?: boolean; hasDefaultModel?: boolean }
interface State {
  availableDestinations: Ref<ModelDestination[]>; destinationHint: Ref<string>;
  step: Ref<"connection" | "models">; changeStep(target: "connection" | "models"): Promise<void>;
  value: Ref<ConnectionWriteV1>; key: Ref<string>; credentialAction: Ref<"retain" | "replace" | "remove">;
  catalog: Ref<CatalogSnapshotV1 | undefined>; localError: Ref<string>; drawer: Ref<HTMLElement | undefined>;
  chooseProvider(id: string): Promise<void>; chooseDestination(id: string): void;
  defaultModel: Ref<string>; toggleModel(id: string, name: string): void;
  defaultOptions: Ref<{ value: string; label: string }[]>;
  changeModelId(model: ConnectionWriteV1["models"][number], event: Event): void;
  applyCatalogDefaults(model: ConnectionWriteV1["models"][number], replace?: boolean): void;
  addModel(id?: string, name?: string): void; save(activate?: boolean, test?: boolean): void; close(): void; refreshCatalog(): Promise<void>; autoDiscover(): Promise<void>; containTab(event: KeyboardEvent): void;
}
const scopes: ReturnType<typeof effectScope>[] = [];
function setup(overrides: Partial<Props> = {}) {
  const props = reactive<Props>({ models: [], providers, destinations: [destination], saving: false, error: "", ...overrides });
  const scope = effectScope(); scopes.push(scope);
  const emit = vi.fn();
  const state = scope.run(() => (Drawer as unknown as { setup(props: Props, ctx: object): State }).setup(props, { emit, expose: vi.fn() }))!;
  return { state, props, emit, scope };
}
beforeEach(() => { vi.resetAllMocks(); vi.mocked(modelAccessApi.catalog).mockResolvedValue(snapshot("initial")); });
afterEach(() => { scopes.splice(0).forEach(scope => scope.stop()); vi.unstubAllGlobals(); });

describe("simplified model connection drawer", () => {
  it.each([
    ["openai", "https://api.openai.com/v1"],
    ["qwen", "https://dashscope.aliyuncs.com/compatible-mode/v1"],
    ["doubao", "https://ark.cn-beijing.volces.com/api/v3"],
    ["minimax", "https://api.minimax.cn/v1"],
    ["siliconflow", "https://api.siliconflow.cn/v1"],
    ["gemini", "https://generativelanguage.googleapis.com/v1beta/openai"],
    ["openrouter", "https://openrouter.ai/api/v1"],
    ["jina", "https://api.jina.ai/v1"],
  ])("fills the approved %s address and clears the previous provider key", async (providerKey, baseUrl) => {
    const approved = { ...destination, destination_id: providerKey, base_url: baseUrl };
    const descriptor: ProviderDescriptorV1 = { provider_key: providerKey, display_name: providerKey, adapter_ids: [providerKey === "jina" ? "jina_rerank" : "openai_compatible"], catalog_discovery: "unsupported" };
    const { state } = setup({ initialProviderKey: "glm", providers: [...providers.filter(p => p.provider_key !== providerKey), descriptor], destinations: [destination, approved] });
    state.key.value = "synthetic-previous-key";
    await state.chooseProvider(providerKey);
    expect(state.value.value.input.base_url).toBe(baseUrl);
    expect(state.key.value).toBe("");
    state.key.value = "synthetic-selected-key";
    await state.changeStep("models");
    expect(state.step.value).toBe("models");
    await state.chooseProvider("glm");
    expect(state.availableDestinations.value).not.toContainEqual(approved);
  });

  it("selects an approved Kimi address only for Kimi and refreshes without losing the unsaved key", async () => {
    const { state, props, emit } = setup({ initialProviderKey: "moonshot", destinations: [destination, deepseekDestination, bingDestination] });
    state.key.value = "synthetic-kimi-key";
    expect(state.availableDestinations.value).toEqual([]);
    await state.changeStep("models");
    expect(modelAccessApi.refreshCatalog).not.toHaveBeenCalled();
    props.destinations = [...props.destinations, kimiDestination];
    await nextTick();
    expect(state.availableDestinations.value).toEqual([kimiDestination]);
    expect(state.value.value.input).toMatchObject({ destination_id: "moonshot-cn-official", base_url: "https://api.moonshot.cn/v1" });
    expect(state.key.value).toBe("synthetic-kimi-key");
    vi.mocked(modelAccessApi.refreshCatalog).mockResolvedValue(snapshot("kimi-account"));
    await state.changeStep("models");
    expect(modelAccessApi.refreshCatalog).toHaveBeenCalledWith(expect.objectContaining({ connection_input: expect.objectContaining({ provider_key: "moonshot", destination_id: "moonshot-cn-official", destination_revision: 3, base_url: "https://api.moonshot.cn/v1" }) }));
    expect(emit).not.toHaveBeenCalled();
    await state.chooseProvider("deepseek");
    expect(state.availableDestinations.value).toEqual([deepseekDestination]);
    expect(state.key.value).toBe("");
  });

  it("blocks DeepSeek when only unrelated approved services exist, without sending its key", async () => {
    const { state, emit } = setup({ initialProviderKey: "deepseek", destinations: [destination, bingDestination] });
    state.key.value = "synthetic-deepseek-key";
    expect(state.availableDestinations.value).toEqual([]);
    expect(state.destinationHint.value).toContain("尚未登记 DeepSeek");
    expect(state.value.value.input.destination_id).toBe("");
    state.chooseDestination(destination.destination_id);
    await state.changeStep("models"); await state.autoDiscover();
    expect(state.step.value).toBe("connection");
    expect(modelAccessApi.refreshCatalog).not.toHaveBeenCalled();
    expect(emit).not.toHaveBeenCalled();
  });

  it("selects only the approved DeepSeek origin and keeps an entered key when addresses are refreshed", async () => {
    const { state, props } = setup({ initialProviderKey: "deepseek", destinations: [destination, bingDestination] });
    state.key.value = "synthetic-deepseek-key";
    props.destinations = [destination, bingDestination, deepseekDestination];
    await nextTick();
    expect(state.availableDestinations.value).toEqual([deepseekDestination]);
    expect(state.value.value.input).toMatchObject({ destination_id: "deepseek-official", destination_revision: 3, base_url: "https://api.deepseek.com" });
    expect(state.key.value).toBe("synthetic-deepseek-key");
    vi.mocked(modelAccessApi.refreshCatalog).mockResolvedValue(snapshot("deepseek-account"));
    await state.changeStep("models");
    expect(modelAccessApi.refreshCatalog).toHaveBeenCalledWith(expect.objectContaining({ connection_input: expect.objectContaining({ provider_key: "deepseek", destination_id: "deepseek-official", base_url: "https://api.deepseek.com" }) }));
    await state.chooseProvider("glm");
    expect(state.availableDestinations.value).toEqual([destination]);
    expect(state.value.value.input.destination_id).toBe(destination.destination_id);
    expect(state.key.value).toBe("");
  });

  it("requires an explicit choice for an unrecognized approved proxy and ignores provider-like labels", async () => {
    const proxy = { ...deepseekDestination, display_name: "DeepSeek", base_url: "https://api.deepseek.com.example.test/v1" };
    const { state } = setup({ initialProviderKey: "deepseek", destinations: [proxy] });
    expect(state.availableDestinations.value).toEqual([proxy]);
    expect(state.value.value.input.destination_id).toBe("");
    state.chooseDestination(proxy.destination_id);
    expect(state.value.value.input.base_url).toBe(proxy.base_url);
    await state.chooseProvider("glm");
    expect(state.value.value.input.destination_id).toBe("");
  });

  it("removes a stale selection after destination revision changes without granting a new endpoint", async () => {
    const { state, props } = setup({ initialProviderKey: "deepseek", destinations: [deepseekDestination] });
    props.destinations = [{ ...deepseekDestination, destination_revision: 4 }];
    await nextTick();
    expect(state.value.value.input.destination_revision).toBe(4);
    props.destinations = [destination];
    await nextTick();
    expect(state.value.value.input.destination_id).toBe("");
    expect(state.value.value.input.base_url).toBe("");
  });

  it("keeps search destinations out of models and selects the matching search service", async () => {
    const { state } = setup({ initialProviderKey: "bing", destinations: [deepseekDestination, bingDestination] });
    expect(state.availableDestinations.value).toEqual([bingDestination]);
    expect(state.value.value.input.destination_id).toBe(bingDestination.destination_id);
    await state.chooseProvider("custom");
    expect(state.availableDestinations.value).toEqual([deepseekDestination]);
    expect(state.value.value.input.destination_id).toBe("");
  });

  it("uses catalogue names for manual IDs, default choices and saves without changing the actual ID", async () => {
    const { state, emit } = setup({ connection });
    state.catalog.value = { ...snapshot("names"), entries: [{ provider_key: "glm", model_id: "vendor-chat-v2", display_name: "Vendor Chat V2", source: "builtin", account_listed: false, needs_review: true }] };
    const model = state.value.value.models[0];
    state.changeModelId(model, { target: { value: "vendor-chat-v2" } } as unknown as Event);
    expect(model.display_name).toBe("Vendor Chat V2");
    expect(state.defaultOptions.value).toContainEqual({ value: "vendor-chat-v2", label: "Vendor Chat V2" });
    model.display_name = "";
    state.save();
    expect(emit.mock.calls[0][1].models[0]).toMatchObject({ model_id: "vendor-chat-v2", display_name: "Vendor Chat V2" });
    model.capabilities = { context_tokens: 32000 };
    state.changeModelId(model, { target: { value: "unknown:Exact-ID" } } as unknown as Event);
    expect(model.display_name).toBe("unknown:Exact-ID");
    expect(model.capabilities).toEqual({});
    model.display_name = "My alias";
    state.changeModelId(model, { target: { value: "vendor-chat-v2" } } as unknown as Event);
    expect(model.display_name).toBe("My alias");
    await nextTick();
    expect(model.display_name).toBe("My alias");
  });

  it("refreshes a selected unsaved model name for the same ID without duplicating or publishing it", async () => {
    const { state, emit } = setup({ initialProviderKey: "deepseek", destinations: [deepseekDestination] });
    state.key.value = "synthetic-key";
    const catalog = (suffix: string): CatalogSnapshotV1 => ({ ...snapshot(suffix), entries: [{ provider_key: "deepseek", model_id: "deepseek-flash", display_name: `DeepSeek-V4.1-Flash-${suffix}`, source: "discovered", account_listed: true, needs_review: false }] });
    vi.mocked(modelAccessApi.refreshCatalog).mockResolvedValue(catalog("1017"));
    await state.refreshCatalog();
    state.addModel("deepseek-flash");
    await nextTick();
    expect(state.defaultOptions.value).toContainEqual({ value: "deepseek-flash", label: "DeepSeek-V4.1-Flash-1017" });
    vi.mocked(modelAccessApi.refreshCatalog).mockResolvedValue(catalog("1103"));
    await state.refreshCatalog(); await nextTick();
    expect(state.defaultOptions.value).toContainEqual({ value: "deepseek-flash", label: "DeepSeek-V4.1-Flash-1103" });
    expect(state.value.value.models).toHaveLength(1);
    expect(emit).not.toHaveBeenCalled();
    state.save();
    expect(emit.mock.calls[0][1].models[0]).toMatchObject({ model_id: "deepseek-flash", display_name: "DeepSeek-V4.1-Flash-1103" });
    state.value.value.models[0].display_name = "团队模型";
    vi.mocked(modelAccessApi.refreshCatalog).mockResolvedValue(catalog("1201"));
    await state.refreshCatalog(); await nextTick();
    expect(state.value.value.models[0].display_name).toBe("团队模型");
    vi.mocked(modelAccessApi.refreshCatalog).mockRejectedValue(new Error("catalog unavailable"));
    await state.refreshCatalog(); await nextTick();
    expect(state.catalog.value?.catalog_version).toBe("1201");
    expect(state.localError.value).toContain("catalog unavailable");
  });

  it("fills existing ID-only names when the directory arrives, preserving aliases and model identity", async () => {
    const { state } = setup({ connection });
    state.addModel("vendor-chat-v2");
    state.addModel("vendor-chat-v3", "Personal alias");
    state.catalog.value = { ...snapshot("names"), entries: ["v2", "v3"].map(version => ({ provider_key: "glm", model_id: `vendor-chat-${version}`, display_name: `Vendor Chat ${version}`, source: "builtin", account_listed: false, needs_review: true })) };
    await nextTick();
    expect(state.value.value.models.map(model => [model.model_id, model.display_name])).toEqual([["vendor-chat-v2", "Vendor Chat v2"], ["vendor-chat-v3", "Personal alias"]]);
  });

  it("fills the provider name immediately and preserves a user supplied name when switching providers", async () => {
    const { state } = setup({ initialProviderKey: "glm" });
    expect(state.value.value.input.display_name).toBe("GLM");
    await state.chooseProvider("openai");
    expect(state.value.value.input.display_name).toBe("OpenAI");
    state.value.value.input.display_name = "Finance team";
    await state.chooseProvider("glm");
    expect(state.value.value.input.display_name).toBe("Finance team");
    state.value.value.input.display_name = " ";
    await state.chooseProvider("openai");
    expect(state.value.value.input.display_name).toBe("OpenAI");
  });

  it("keeps a saved connection name and existing logo when editing a standard provider", async () => {
    const { state, emit } = setup({ connection: { ...connection, display_name: "Internal GLM", logo_asset_id: "existing-logo" } });
    expect(state.value.value.input.display_name).toBe("Internal GLM");
    state.value.value.input.display_name = "Renamed GLM";
    state.addModel("glm-test");
    state.save();
    expect(emit).toHaveBeenCalledWith("save", expect.objectContaining({ input: expect.objectContaining({ display_name: "Renamed GLM", logo_asset_id: "existing-logo" }) }), ["glm-test"]);
    expect(modelAccessApi.uploadLogo).not.toHaveBeenCalled();
  });

  it("toggles catalogue selection and requires an explicit valid default before activation", () => {
    const { state, props, emit } = setup({ connection, canActivate: true });
    state.toggleModel("glm-test", "Test");
    state.save(true);
    expect(state.localError.value).toContain("默认对话模型");
    expect(emit).not.toHaveBeenCalled();
    state.defaultModel.value = "glm-test";
    state.toggleModel("glm-test", "Test");
    expect(state.defaultModel.value).toBe("");
    expect(state.value.value.models).toHaveLength(0);
    state.toggleModel("glm-test", "Test");
    state.defaultModel.value = "glm-test";
    props.canActivate = false;
    state.save(true);
    expect(emit).not.toHaveBeenCalled();
    props.canActivate = true;
    state.save(true);
    expect(emit).toHaveBeenCalledWith("save", expect.any(Object), ["glm-test"], { defaultModelId: "glm-test" });
  });
  it("validates connection choices and credentials before opening model selection", async () => {
    const { state, emit } = setup();
    await state.changeStep("models");
    expect(state.step.value).toBe("connection");
    expect(state.localError.value).toContain("供应商");
    await state.chooseProvider("custom");
    state.chooseDestination(destination.destination_id);
    await state.changeStep("models");
    expect(state.localError.value).toContain("接入协议");
    state.value.value.input.adapter_id = "openai_compatible";
    await state.changeStep("models");
    expect(state.localError.value).toContain("密钥");
    expect(state.step.value).toBe("connection");
    expect(emit).not.toHaveBeenCalled();
    expect(modelAccessApi.refreshCatalog).not.toHaveBeenCalled();
    expect(modelAccessApi.test).not.toHaveBeenCalled();
  });

  it("keeps selections and unsaved credentials across steps without saving or probing", async () => {
    const { state, emit } = setup({ initialProviderKey: "openai", destinations: [openaiDestination] });
    state.key.value = "synthetic-key";
    vi.mocked(modelAccessApi.refreshCatalog).mockResolvedValue(snapshot("account"));
    await state.changeStep("models");
    expect(state.step.value).toBe("models");
    state.addModel("selected-model", "Selected");
    await state.changeStep("connection");
    expect(state.key.value).toBe("synthetic-key");
    await state.changeStep("models");
    expect(state.value.value.models[0].model_id).toBe("selected-model");
    expect(modelAccessApi.refreshCatalog).toHaveBeenCalledTimes(1);
    expect(modelAccessApi.test).not.toHaveBeenCalled();
    expect(emit).not.toHaveBeenCalled();
  });

  it("allows manual model input after discovery fails without marking the connection verified", async () => {
    const { state, emit } = setup({ initialProviderKey: "openai", destinations: [openaiDestination] });
    state.key.value = "synthetic-key";
    vi.mocked(modelAccessApi.refreshCatalog).mockRejectedValue(new Error("目录暂不可用"));
    await state.changeStep("models");
    expect(state.step.value).toBe("models");
    expect(state.localError.value).toBe("目录暂不可用");
    expect(state.catalog.value).toBeUndefined();
    state.addModel("manual-model");
    expect(state.value.value.models[0].model_id).toBe("manual-model");
    expect(modelAccessApi.test).not.toHaveBeenCalled();
    expect(emit).not.toHaveBeenCalled();
  });

  it("blocks step changes during save and clears the key when cancelling from model selection", async () => {
    const { state, props, emit } = setup({ initialProviderKey: "glm" });
    state.key.value = "synthetic-key";
    await state.changeStep("models");
    props.saving = true;
    await state.changeStep("connection");
    expect(state.step.value).toBe("models");
    props.saving = false;
    state.close();
    expect(state.key.value).toBe("");
    expect(emit).toHaveBeenCalledWith("close");
  });

  it("automatically reads the account catalogue once per credential edit without saving or probing", async () => {
    const { state, emit } = setup({ initialProviderKey: "openai", destinations: [openaiDestination] });
    await state.autoDiscover();
    expect(modelAccessApi.refreshCatalog).not.toHaveBeenCalled();
    vi.mocked(modelAccessApi.refreshCatalog).mockResolvedValue(snapshot("account"));
    state.key.value = "synthetic-key";
    await state.autoDiscover(); await state.autoDiscover();
    expect(modelAccessApi.refreshCatalog).toHaveBeenCalledTimes(1);
    expect(modelAccessApi.refreshCatalog).toHaveBeenCalledWith(expect.objectContaining({ credential: { action: "replace", value: "synthetic-key" } }));
    expect(state.catalog.value?.catalog_version).toBe("account");
    expect(emit).not.toHaveBeenCalled(); expect(modelAccessApi.test).not.toHaveBeenCalled();
    state.key.value = "replacement-key";
    await state.autoDiscover();
    expect(modelAccessApi.refreshCatalog).toHaveBeenCalledTimes(2);
  });

  it("discovers using a saved credential reference and rejects results from an edited key", async () => {
    const { state } = setup({ connection: { ...connection, provider_key: "openai", adapter_id: "openai_compatible" } });
    let finish!: (result: CatalogSnapshotV1) => void;
    vi.mocked(modelAccessApi.refreshCatalog).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    const pending = state.autoDiscover();
    expect(modelAccessApi.refreshCatalog).toHaveBeenCalledWith(expect.objectContaining({ credential: { action: "retain" }, credential_connection_id: "connection" }));
    state.credentialAction.value = "replace"; state.key.value = "new-key";
    finish(snapshot("old-key")); await pending;
    expect(state.catalog.value).toBeUndefined();
  });

  it("shows built-in candidates for unsupported providers without sending a key or testing them", async () => {
    const { state } = setup({ initialProviderKey: "glm" });
    state.key.value = "synthetic-key";
    await state.autoDiscover();
    expect(modelAccessApi.catalog).toHaveBeenCalledWith("glm", undefined);
    expect(modelAccessApi.refreshCatalog).not.toHaveBeenCalled();
    expect(modelAccessApi.test).not.toHaveBeenCalled();
    await state.chooseProvider("openai");
    expect(state.key.value).toBe("");
    expect(modelAccessApi.refreshCatalog).not.toHaveBeenCalled();
  });

  it("keeps refresh errors visible without retrying on every focus change", async () => {
    const { state } = setup({ initialProviderKey: "openai", destinations: [openaiDestination] });
    state.key.value = "synthetic-key";
    vi.mocked(modelAccessApi.refreshCatalog).mockRejectedValue(new Error("MODEL_PROVIDER_REJECTED"));
    await state.autoDiscover(); await state.autoDiscover();
    expect(state.localError.value).toBe("MODEL_PROVIDER_REJECTED");
    expect(modelAccessApi.refreshCatalog).toHaveBeenCalledTimes(1);
  });

  it("preselects only a known provider and its sole adapter without saving or inventing a model", () => {
    const { state, emit } = setup({ initialProviderKey: "glm" });
    expect(state.value.value.input).toMatchObject({ provider_key: "glm", adapter_id: "glm" });
    expect(state.value.value.models[0].model_id).toBe("");
    expect(emit).not.toHaveBeenCalled();
    expect(setup({ initialProviderKey: "unknown" }).state.value.value.input.provider_key).toBe("");
    expect(setup({ initialProviderKey: "custom" }).state.value.value.input.adapter_id).toBe("");
    expect(setup({ connection, initialProviderKey: "ollama" }).state.value.value.input).toMatchObject({ provider_key: "glm", adapter_id: "glm" });
  });

  it("selects the approved matching destination only after a provider is chosen, then saves and requests all model tests", async () => {
    const { state, emit } = setup();
    expect(state.value.value.models).toHaveLength(1);
    expect(state.value.value.input.destination_id).toBe("");
    await state.chooseProvider("glm");
    expect(state.value.value.input).toMatchObject({ destination_id: "approved", destination_revision: 3, base_url: destination.base_url });
    expect(state.value.value.input.adapter_id).toBe("glm");
    state.value.value.models[0].model_id = "glm-5.1";
    state.key.value = "synthetic-secret";
    state.addModel("glm-4-flash");
    state.save();
    const [event, payload, tests] = emit.mock.calls[0];
    expect(event).toBe("save"); expect(tests).toEqual(["glm-5.1", "glm-4-flash"]);
    expect(payload.input.display_name).toBe("GLM");
    expect(payload.models.map((model: ConnectionWriteV1["models"][number]) => model.display_name)).toEqual(["GLM-5.1", "glm-4-flash"]);
    expect(payload.models[0].capabilities).toEqual({});
    expect(payload.credential).toEqual({ action: "replace", value: "synthetic-secret" });
    expect(state.key.value).toBe("synthetic-secret"); expect(modelAccessApi.test).not.toHaveBeenCalled();
  });

  it("does not guess between destinations or protocols", async () => {
    const { state, emit } = setup({ destinations: [destination, { ...destination, destination_id: "other", destination_revision: 8 }] });
    await state.chooseProvider("custom");
    expect(state.value.value.input.destination_id).toBe(""); expect(state.value.value.input.adapter_id).toBe("");
    state.save(); expect(emit).not.toHaveBeenCalled();
    state.chooseDestination("other");
    expect(state.value.value.input.destination_revision).toBe(8);
    state.save(); expect(state.localError.value).toContain("接入协议");
  });

  it("uses a catalog choice in the empty row without inventing capabilities", async () => {
    const { state } = setup(); await state.chooseProvider("glm");
    state.addModel("model-from-catalog", "Catalog label"); state.addModel("model-from-catalog");
    expect(state.value.value.models).toHaveLength(1);
    expect(state.value.value.models[0]).toMatchObject({ model_id: "model-from-catalog", display_name: "Catalog label", capabilities: {} });
  });

  it("copies only documented catalogue budgets so a chosen chat model can pass runtime capacity checks", () => {
    const { state } = setup({ initialProviderKey: "glm" });
    const metadata = { context_tokens: 200000, max_output_tokens: 128000 };
    state.catalog.value = { ...snapshot("official-budget"), entries: [{ provider_key: "glm", model_id: "glm-5.1", display_name: "GLM 5.1", source: "builtin", metadata, account_listed: false, needs_review: true }] };
    state.addModel("glm-5.1", "GLM 5.1");
    expect(state.value.value.models[0].capabilities).toEqual(metadata);
    expect(state.value.value.models[0].metadata_provenance.source_ref).toBe("catalog:official-budget/glm-5.1");
    state.value.value.models[0].capabilities.context_tokens = 100000;
    expect(metadata.context_tokens).toBe(200000);
  });

  it("prefills known types and capabilities, preserves manual changes and supports explicit reset", async () => {
    const { state, emit } = setup({ initialProviderKey: "deepseek", destinations: [deepseekDestination] });
    const metadata = { context_tokens: 1048576, max_output_tokens: 393216, streaming: true, structured_output: true, vision: false, tool_calls: true };
    state.catalog.value = { ...snapshot("defaults"), entries: [{ provider_key: "deepseek", model_id: "deepseek-v4-pro", display_name: "Pro", model_kind: "chat", source: "discovered", metadata, metadata_source_ref: "official-doc", account_listed: true, needs_review: false }] };
    state.addModel("deepseek-v4-pro"); await nextTick();
    const model = state.value.value.models[0];
    expect(model).toMatchObject({ model_kind: "chat", capabilities: metadata, metadata_provenance: { source: "admin_confirmed", source_ref: "official-doc" } });
    model.capabilities.context_tokens = 128000;
    model.capabilities.tool_calls = false;
    state.catalog.value = { ...state.catalog.value!, catalog_version: "updated" }; await nextTick();
    expect(model.capabilities.context_tokens).toBe(128000);
    expect(model.capabilities.tool_calls).toBe(false);
    state.applyCatalogDefaults(model, true);
    expect(model.capabilities).toEqual(metadata);
    expect(emit).not.toHaveBeenCalled();
    state.changeModelId(model, { target: { value: "unknown-model" } } as unknown as Event);
    expect(model.capabilities).toEqual({});
    expect(model.metadata_provenance.source_ref).toBeUndefined();
    state.changeModelId(model, { target: { value: "deepseek-v4-pro" } } as unknown as Event);
    expect(model.capabilities).toEqual(metadata);
    state.catalog.value = { ...state.catalog.value!, refresh_state: "stale" };
    model.capabilities = {};
    state.applyCatalogDefaults(model, true);
    expect(model.capabilities).toEqual({});
  });

  it("fills a blank selected model when its directory arrives without inferring unsupported capabilities", async () => {
    const { state } = setup({ initialProviderKey: "glm" });
    state.addModel("glm-5.1");
    state.catalog.value = { ...snapshot("partial"), entries: [{ provider_key: "glm", model_id: "glm-5.1", display_name: "GLM-5.1", model_kind: "chat", source: "builtin", metadata: { context_tokens: 200000, max_output_tokens: 128000 }, account_listed: false, needs_review: true }] };
    await nextTick();
    expect(state.value.value.models[0].capabilities).toEqual({ context_tokens: 200000, max_output_tokens: 128000 });
    expect(state.value.value.models[0].capabilities.vision).toBeUndefined();
  });

  it("retains an existing key without submitting a mask or asking for it again", () => {
    const { state, emit } = setup({ connection });
    expect(state.credentialAction.value).toBe("retain"); expect(state.key.value).toBe("");
    state.value.value.models[0].model_id = "glm-5.1";
    state.save(); expect(emit.mock.calls[0][1].credential).toEqual({ action: "retain" });
    expect(JSON.stringify(emit.mock.calls)).not.toContain("********");
  });

  it("requires a new key after changing the saved destination and keeps environment credentials read-only", async () => {
    const { state, emit } = setup({ connection, destinations: [destination, { ...destination, destination_id: "other" }] });
    state.chooseDestination("other"); await nextTick();
    expect(state.credentialAction.value).toBe("replace");
    state.value.value.models[0].model_id = "glm-5.1"; state.save(); expect(emit).not.toHaveBeenCalled();
    const existing = setup({ connection: { ...connection, credential_source: "env_compat" } });
    existing.state.value.value.models[0].model_id = "glm-5.1";
    existing.state.credentialAction.value = "replace"; existing.state.key.value = "replacement";
    existing.state.save(); expect(existing.emit).not.toHaveBeenCalled(); expect(existing.state.key.value).toBe("replacement");
  });

  it("keeps the entered key when a model id is missing", async () => {
    const { state, emit } = setup();
    await state.chooseProvider("glm");
    state.key.value = "synthetic-secret";
    state.save();
    expect(emit).not.toHaveBeenCalled();
    expect(state.localError.value).toContain("模型 ID");
    expect(state.key.value).toBe("synthetic-secret");
  });

  it("saves search without model rows and requests the connection-only test", async () => {
    const { state, emit } = setup({ destinations: [{ ...destination, base_url: "https://api.search.brave.com" }] }); await state.chooseProvider("brave"); state.key.value = "synthetic-secret";
    state.save(); expect(emit.mock.calls[0][1].models).toEqual([]); expect(emit.mock.calls[0][2]).toEqual([null]);
  });

  it("discards a late catalog result after provider change, including switching back", async () => {
    let finish!: (result: CatalogSnapshotV1) => void;
    vi.mocked(modelAccessApi.catalog).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    const { state } = setup({ connection });
    const pending = state.chooseProvider("glm");
    await state.chooseProvider("ollama"); await state.chooseProvider("glm");
    finish(snapshot("stale")); await pending;
    expect(state.catalog.value?.catalog_version).toBe("initial");
    expect(vi.mocked(modelAccessApi.catalog).mock.calls[1]).toEqual(["ollama", undefined]);
  });

  it("discards late refresh results and errors after switching provider", async () => {
    let finish!: (result: CatalogSnapshotV1) => void;
    vi.mocked(modelAccessApi.refreshCatalog).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    const { state } = setup({ connection });
    const pending = state.refreshCatalog(); await state.chooseProvider("ollama");
    finish(snapshot("stale-refresh")); await pending;
    expect(state.catalog.value?.catalog_version).toBe("initial"); expect(state.localError.value).toBe("");
  });

  it("clears the key on disposal and ignores pending catalog results", async () => {
    let finish!: (result: CatalogSnapshotV1) => void;
    vi.mocked(modelAccessApi.catalog).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    const { state, scope } = setup(); const pending = state.chooseProvider("glm"); state.key.value = "synthetic-secret";
    scope.stop(); finish(snapshot("after-disposal")); await pending;
    expect(state.key.value).toBe(""); expect(state.catalog.value).toBeUndefined();
  });

  it("clears the key before closing the drawer", () => {
    const { state, emit } = setup();
    state.key.value = "synthetic-secret";
    state.close();
    expect(state.key.value).toBe("");
    expect(emit).toHaveBeenCalledWith("close");
  });

  it("shared panel traps focus using only visible controls", () => {
    const state = (Panel as unknown as { setup(props: object, ctx: object): { panel: Ref<HTMLElement>; containTab(event: KeyboardEvent): void } }).setup({ title: "Test" }, { emit: vi.fn(), expose: vi.fn() });
    const control = (visible: boolean) => ({ getClientRects: () => visible ? [{}] : [], closest: () => null, focus: vi.fn() });
    const first = control(true), last = control(true), hidden = control(false);
    state.panel.value = { querySelectorAll: () => [first, last, hidden] } as unknown as HTMLElement;
    const doc = { activeElement: first };
    vi.stubGlobal("document", doc); vi.stubGlobal("getComputedStyle", () => ({ visibility: "visible" }));
    const preventDefault = vi.fn();
    state.containTab({ shiftKey: true, preventDefault } as unknown as KeyboardEvent);
    expect(last.focus).toHaveBeenCalledOnce(); expect(hidden.focus).not.toHaveBeenCalled();
    doc.activeElement = last;
    state.containTab({ shiftKey: false, preventDefault } as unknown as KeyboardEvent);
    expect(first.focus).toHaveBeenCalledOnce(); expect(preventDefault).toHaveBeenCalledTimes(2);
  });
  it("saves ordinary fields with retained credentials and preserves hidden capabilities, provenance and identity", () => {
    const model: ModelEntryV1 = { model_entry_id: "stable-model", connection_id: connection.connection_id, revision: 4,
      model_id: "embedding-id", display_name: "Embedding alias", model_kind: "embedding", catalog_presence: "manual", validation_state: "ready",
      capabilities: { embedding_dimensions: 1024, embedding_space_id: "bound-space", streaming: false, max_output_tokens: 999 },
      metadata_provenance: { source: "official", source_ref: "approved-doc", confirmed_at: "2026-10-22" } };
    const { state, emit } = setup({ connection, models: [model] });
    state.value.value.models[0].display_name = "New name";
    state.save(false, false);
    const [, payload, tests] = emit.mock.calls[0];
    expect(payload.credential).toEqual({ action: "retain" });
    expect(payload.connection_id).toBe(connection.connection_id);
    expect(payload.models[0]).toMatchObject({ model_entry_id: "stable-model", model_id: "embedding-id", capabilities: model.capabilities, metadata_provenance: { source: "official", source_ref: "approved-doc" } });
    expect(tests).toEqual([]);
    expect(model.display_name).toBe("Embedding alias");
  });

  it("refreshing a catalogue does not remove manual models or select all candidates", async () => {
    const { state } = setup({ connection: { ...connection, provider_key: "openai", adapter_id: "openai_compatible" } });
    state.addModel("manual-id", "Manual alias");
    vi.mocked(modelAccessApi.refreshCatalog).mockResolvedValue({ ...snapshot("new"), entries: [{ provider_key: "openai", model_id: "candidate-only", display_name: "Candidate", source: "discovered", account_listed: true, needs_review: false }] });
    await state.refreshCatalog();
    expect(state.value.value.models.map(model => model.model_id)).toEqual(["manual-id"]);
    expect(state.value.value.models[0].display_name).toBe("Manual alias");
  });

  it("requires a key for authenticated adapters even if removal is selected programmatically", async () => {
    const { state, emit } = setup({ initialProviderKey: "glm" });
    state.credentialAction.value = "remove";
    state.addModel("model"); state.save();
    expect(state.localError.value).toContain("需要 API Key"); expect(emit).not.toHaveBeenCalled();
  });

  it("prefills only an unambiguous existing approved destination for the chosen provider", async () => {
    const other = { ...destination, destination_id: "other", base_url: "https://other.invalid/v1" };
    const { state } = setup({ destinations: [destination, other], existingConnections: [connection] });
    await state.chooseProvider("glm");
    expect(state.value.value.input.destination_id).toBe("approved");
    expect(state.value.value.input.base_url).toBe(destination.base_url);
    await state.chooseProvider("openai");
    expect(state.value.value.input.destination_id).toBe("");
    expect(state.value.value.input.base_url).toBe("");
    const ambiguous = setup({ destinations: [destination, other], existingConnections: [connection, { ...connection, ...other }] });
    await ambiguous.state.chooseProvider("glm");
    expect(ambiguous.state.value.value.input.destination_id).toBe("");
  });

  it("keeps existing defaults when adding a service, scoped to the selected destination mode", async () => {
    const intranet = { ...destination, destination_id: "local", network_mode: "intranet" as const };
    const { state } = setup({ initialProviderKey: "glm", destinations: [destination, intranet], defaultModes: ["connected"] });
    state.chooseDestination("approved");
    expect(state.defaultOptions.value[0].label).toBe("保持当前默认模型");
    state.chooseDestination("local");
    expect(state.defaultOptions.value[0].label).toBe("请选择默认对话模型");
  });

});
