import { effectScope, nextTick, reactive, type Ref } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Drawer from "./ModelConnectionDrawer.vue";
import { modelAccessApi, type ModelDestination } from "@/api/modelAccess";
import type { CatalogSnapshotV1, ConnectionDraftV1, ConnectionWriteV1, ModelEntryV1, ProviderDescriptorV1 } from "@shared/modelAccess";

vi.mock("vue", async load => ({ ...await load<typeof import("vue")>(), useSSRContext: () => ({ modules: new Set<string>() }) }));
vi.mock("@/api/modelAccess", () => ({ modelAccessApi: { catalog: vi.fn(), refreshCatalog: vi.fn(), test: vi.fn(), uploadLogo: vi.fn() } }));

const destination: ModelDestination = { destination_id: "approved", destination_revision: 3, display_name: "Approved service", network_mode: "connected", base_url: "https://model.example/v1" };
const providers: ProviderDescriptorV1[] = [
  { provider_key: "glm", display_name: "GLM", adapter_ids: ["glm"], catalog_discovery: "unsupported" },
  { provider_key: "ollama", display_name: "Ollama", adapter_ids: ["ollama"], catalog_discovery: "public" },
  { provider_key: "custom", display_name: "Custom", adapter_ids: ["openai_compatible", "jina_rerank"], catalog_discovery: "unsupported" },
  { provider_key: "brave", display_name: "Search", adapter_ids: ["brave_search"], catalog_discovery: "unsupported" },
];
const connection: ConnectionDraftV1 = { ...destination, connection_id: "connection", revision: 1, provider_key: "glm", adapter_id: "glm", service_kind: "model", credential_configured: true, credential_source: "encrypted", state: "draft", updated_at: "2026-09-14T00:00:00Z" };
const snapshot = (id: string): CatalogSnapshotV1 => ({ catalog_version: id, entries: [], refresh_state: "fresh" });
interface Props { connection?: ConnectionDraftV1; initialProviderKey?: string; models: ModelEntryV1[]; providers: ProviderDescriptorV1[]; destinations: ModelDestination[]; saving: boolean; error: string }
interface State {
  value: Ref<ConnectionWriteV1>; key: Ref<string>; credentialAction: Ref<"retain" | "replace" | "remove">;
  catalog: Ref<CatalogSnapshotV1 | undefined>; localError: Ref<string>; drawer: Ref<HTMLElement | undefined>;
  chooseProvider(id: string): Promise<void>; chooseDestination(id: string): void;
  addModel(id?: string, name?: string): void; save(): void; close(): void; refreshCatalog(): Promise<void>; containTab(event: KeyboardEvent): void;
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
  it("preselects only a known provider and its sole adapter without saving or inventing a model", () => {
    const { state, emit } = setup({ initialProviderKey: "glm" });
    expect(state.value.value.input).toMatchObject({ provider_key: "glm", adapter_id: "glm" });
    expect(state.value.value.models[0].model_id).toBe("");
    expect(emit).not.toHaveBeenCalled();
    expect(setup({ initialProviderKey: "unknown" }).state.value.value.input.provider_key).toBe("");
    expect(setup({ initialProviderKey: "custom" }).state.value.value.input.adapter_id).toBe("");
    expect(setup({ connection, initialProviderKey: "ollama" }).state.value.value.input).toMatchObject({ provider_key: "glm", adapter_id: "glm" });
  });

  it("starts with one manual model and the sole approved destination, then saves and requests all model tests", async () => {
    const { state, emit } = setup();
    expect(state.value.value.models).toHaveLength(1);
    expect(state.value.value.input).toMatchObject({ destination_id: "approved", destination_revision: 3, base_url: destination.base_url });
    await state.chooseProvider("glm");
    expect(state.value.value.input.adapter_id).toBe("glm");
    state.value.value.models[0].model_id = "glm-5.1";
    state.key.value = "synthetic-secret";
    state.addModel("glm-4-flash");
    state.save();
    const [event, payload, tests] = emit.mock.calls[0];
    expect(event).toBe("save"); expect(tests).toEqual(["glm-5.1", "glm-4-flash"]);
    expect(payload.input.display_name).toBe("GLM");
    expect(payload.models.map((model: ConnectionWriteV1["models"][number]) => model.display_name)).toEqual(tests);
    expect(payload.models[0].capabilities).toEqual({});
    expect(payload.credential).toEqual({ action: "replace", value: "synthetic-secret" });
    expect(state.key.value).toBe(""); expect(modelAccessApi.test).not.toHaveBeenCalled();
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
    const { state, emit } = setup(); await state.chooseProvider("brave"); state.key.value = "synthetic-secret";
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

  it("traps focus using only visible controls, skipping collapsed advanced fields", () => {
    const { state } = setup();
    const control = (visible: boolean) => ({ getClientRects: () => visible ? [{}] : [], closest: () => null, focus: vi.fn() });
    const first = control(true), last = control(true), hidden = control(false);
    state.drawer.value = { querySelectorAll: () => [first, last, hidden] } as unknown as HTMLElement;
    const doc = { activeElement: first };
    vi.stubGlobal("document", doc); vi.stubGlobal("getComputedStyle", () => ({ visibility: "visible" }));
    const preventDefault = vi.fn();
    state.containTab({ shiftKey: true, preventDefault } as unknown as KeyboardEvent);
    expect(last.focus).toHaveBeenCalledOnce(); expect(hidden.focus).not.toHaveBeenCalled();
    doc.activeElement = last;
    state.containTab({ shiftKey: false, preventDefault } as unknown as KeyboardEvent);
    expect(first.focus).toHaveBeenCalledOnce(); expect(preventDefault).toHaveBeenCalledTimes(2);
  });
});
