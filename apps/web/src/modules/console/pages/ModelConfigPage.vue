<script setup lang="ts">
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import { computed, onBeforeUnmount, ref, watch } from "vue";
import {
  CircleCheck,
  CircleAlert,
  History,
  Plus,
  Search as SearchIcon,
  SlidersHorizontal,
} from "@lucide/vue";
import ProviderIcon from "@/components/ui/ProviderIcon.vue";
import ModelSettingsPanel from "@/modules/console/components/ModelSettingsPanel.vue";
import ModelConnectionDrawer from "@/modules/console/components/ModelConnectionDrawer.vue";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import { connectionDisplayName, matchesCatalogModel, modelDisplayName } from "@/utils/modelDisplayName";
import { useAuthStore } from "@/stores/auth";
import { useDialogueStore } from "@/stores/dialogue";
import { IdentityApiError } from "@/api/identity";
import { modelAccessApi, type ModelDestination } from "@/api/modelAccess";
import { fetchNetworkAvailability, networkReason } from "@/api/networkPolicy";
import type { NetworkAvailabilityV1 } from "@shared/networkPolicy";
import type {
  CatalogSnapshotV1,
  ConnectionDraftV1,
  ConnectionWriteV1,
  EnvironmentModelConfigurationV1,
  ModelAccessDraftV1,
  ModelAccessDraftWriteV1,
  ModelAccessReleaseV1,
  ModelAccessStateV1,
  ModelNetworkMode,
  ModelEntryV1,
  ModelPurposeId,
  ProviderDescriptorV1,
  PurposeBindingWriteV1,
  SearchServiceWriteV1,
} from "@shared/modelAccess";

const auth = useAuthStore();
const showcaseMode = Boolean(import.meta.env.VITE_SHOWCASE_VISITOR);
const dialogue = useDialogueStore();
const canRead = computed(() => auth.hasCapability("model_access.read"));
const canManage = computed(() => canRead.value && auth.hasCapability("model_access.manage"));
const canPublish = computed(() => canManage.value && auth.hasCapability("model_access.publish"));
const draft = ref<ModelAccessDraftV1>();
const state = ref<ModelAccessStateV1>();
const active = ref<ModelAccessReleaseV1>();
const environment = ref<EnvironmentModelConfigurationV1>();
const environmentError = ref("");
const providers = ref<ProviderDescriptorV1[]>([]);
const destinations = ref<ModelDestination[]>([]);
const releases = ref<ModelAccessReleaseV1[]>([]);
const nextCursor = ref<string | null>(null);
const loading = ref(false),
  busy = ref(false),
  error = ref(""),
  message = ref("");
const drawerOpen = ref(false),
  editing = ref<ConnectionDraftV1>();
const initialProviderKey = ref<string>();
const editingMode = computed(() => destinations.value.find(item => item.destination_id === editing.value?.destination_id)?.network_mode ?? "connected");
const providerSearch = ref("");
const catalogChecks = ref<Record<string, { revision: number; request: Promise<CatalogSnapshotV1>; snapshot?: CatalogSnapshotV1; failed?: boolean }>>({});
const tab = ref("services"),
  reason = ref("");
const selectedMode = ref<ModelNetworkMode>(showcaseMode ? "intranet" : "connected");
const availability = ref<NetworkAvailabilityV1 | null>();
const availabilityLoading = ref(false), availabilityError = ref("");
let availabilityRequest = 0;
const bindings = ref<PurposeBindingWriteV1[]>([]);
const search = ref<SearchServiceWriteV1 | null>(null),
  pendingBindings = ref(false);
const searchTests = ref<Record<string, { failed: boolean; text: string }>>({});
const hasPublishChanges = computed(() => pendingBindings.value || !state.value?.active_release_id ||
  Boolean(active.value && draft.value?.revision !== active.value.source_draft_revision));
const canActivateConnection = computed(() => canPublish.value && Boolean(draft.value && state.value) &&
  (!hasPublishChanges.value || (!draft.value?.connections.length && !pendingBindings.value)));
const activationHint = computed(() => !canPublish.value
  ? "当前账号可保存草稿，启用需由有发布权限的管理员完成。"
  : "已有未发布修改。本次先保存并测试，再在首页统一核对并启用，避免一并发布未核对的修改。");
const purposes: { id: ModelPurposeId; label: string; kind: string }[] = [
  { id: "answer", label: "回答生成", kind: "chat" },
  { id: "analysis_planning", label: "分析规划", kind: "chat" },
  { id: "query_understanding", label: "问题理解", kind: "chat" },
  { id: "question_decompose", label: "问题拆解", kind: "chat" },
  { id: "query_rewrite", label: "问题改写", kind: "chat" },
  { id: "conversation_title", label: "会话标题", kind: "chat" },
  { id: "workspace_intent", label: "工作区意图", kind: "chat" },
  { id: "attachment_analysis", label: "附件分析", kind: "chat" },
  { id: "knowledge_analysis", label: "知识分析", kind: "chat" },
  { id: "knowledge_base_rerank", label: "知识库重排", kind: "chat" },
  { id: "knowledge_base_profile", label: "知识库画像", kind: "chat" },
  { id: "document_topics", label: "文档标签生成", kind: "chat" },
  { id: "document_rerank", label: "文档重排", kind: "rerank" },
  { id: "embedding", label: "向量化", kind: "embedding" },
  { id: "ocr", label: "文字识别", kind: "ocr" },
];
const structuredPurposes = new Set<ModelPurposeId>([
  "analysis_planning",
  "query_understanding",
  "conversation_title",
  "workspace_intent",
  "knowledge_analysis",
  "knowledge_base_rerank",
  "knowledge_base_profile",
  "document_topics",
]);
const modes: { id: ModelNetworkMode; label: string }[] = [
  { id: "connected", label: "云端问答" },
  { id: "intranet", label: "内网问答" },
];
const selectedPurpose = ref("answer");
const currentPurpose = computed(() => purposes.find(purpose => purpose.id === selectedPurpose.value)!);
const modeLabel = computed(() => modes.find(mode => mode.id === selectedMode.value)?.label);
const detailPanel = ref<"availability" | "history" | "binding" | "search" | null>(null);
const bindingEdit = ref<PurposeBindingWriteV1>();
const searchEdit = ref<SearchServiceWriteV1 | null>(null);
const editOriginal = ref("");
const editingSettings = computed(() => detailPanel.value === "binding" || detailPanel.value === "search");
const editChanged = computed(() => editingSettings.value &&
  JSON.stringify(detailPanel.value === "binding" ? bindingEdit.value : searchEdit.value) !== editOriginal.value);
const panelTitle = computed(() => ({
  availability: "当前账号问答准入",
  history: "变更记录",
  binding: `${currentPurpose.value.label} · ${modeLabel.value}`,
  search: "搜索设置",
})[detailPanel.value ?? "binding"]);
const drawerView = ref<"connection" | "models" | "model">("connection");
const editingModelId = ref<string>();
const addingSearch = ref(false);
const searchProviders = computed(() => providers.value.filter(provider => !modelProviders.value.includes(provider)));
const selectedSearch = computed(() => searchConnections.value.find(item => item.connection_id === search.value?.connection_id));
const purposeRows = computed(() => purposes.map(purpose => {
  const binding = bindingFor(purpose.id, selectedMode.value);
  const model = binding && draft.value?.models.find(item => item.model_entry_id === binding.model_entry_id);
  return { purpose, binding, name: model ? modelOptionLabel(model) : binding ? "模型不可用" : "未配置" };
}));

function openBinding(purpose: ModelPurposeId) {
  selectedPurpose.value = purpose;
  const binding = bindingFor(purpose, selectedMode.value);
  bindingEdit.value = binding ? { ...binding } : {
    purpose_id: purpose, network_mode: selectedMode.value, model_entry_id: "", timeout_seconds: 60,
  };
  editOriginal.value = JSON.stringify(bindingEdit.value);
  detailPanel.value = "binding";
}

function openSearchSettings() {
  searchEdit.value = search.value && { ...search.value };
  editOriginal.value = JSON.stringify(searchEdit.value);
  detailPanel.value = "search";
}

function applySettings() {
  if (!canManage.value || busy.value || !editChanged.value) return;
  if (detailPanel.value === "binding" && bindingEdit.value) {
    const edit = bindingEdit.value;
    const existing = bindingFor(edit.purpose_id, edit.network_mode);
    if (!edit.model_entry_id) {
      if (existing) assign(edit.purpose_id, edit.network_mode, "");
      detailPanel.value = null;
      return;
    }
    const updated = { ...edit, max_output_tokens: edit.max_output_tokens || null };
    if (existing) Object.assign(existing, updated);
    else bindings.value.push(updated);
  } else if (detailPanel.value === "search") {
    search.value = searchEdit.value;
  } else return;
  pendingBindings.value = true;
  detailPanel.value = null;
}
function modelsOf(connection: ConnectionDraftV1) { return draft.value?.models.filter(model => model.connection_id === connection.connection_id) ?? []; }
const kindLabels: Record<string, string> = { chat: "对话", embedding: "向量化", rerank: "重排", ocr: "文字识别" };
function modelStatus(model: ModelEntryV1) {
  if (state.value?.disabled_connection_ids.includes(model.connection_id)) return "服务已停用";
  if (model.validation_state === "validation_failed") return "校验失败";
  if (model.catalog_presence === "missing") return "目录缺失 · 待核实";
  const connection = draft.value?.connections.find(item => item.connection_id === model.connection_id);
  const published = active.value?.models.find(item => item.model_entry_id === model.model_entry_id);
  const sameConnection = active.value?.connections.some(item => item.connection_id === model.connection_id && item.revision === connection?.revision);
  if (published?.revision === model.revision && sameConnection) return "配置已发布";
  return model.validation_state === "ready" ? "校验通过 · 待发布" : "草稿 · 待校验";
}
function modelOptionLabel(model: ModelEntryV1) {
  const connection = draft.value?.connections.find(item => item.connection_id === model.connection_id);
  const entry = connection && freshEntries(connection).find(item => item.model_id === model.model_id);
  const name = modelDisplayName(model, connection?.provider_key, entry);
  return name.toLowerCase() === model.model_id.toLowerCase() ? name : `${name} · ${model.model_id}`;
}
const modelsForEdit = computed(
  () =>
    draft.value?.models.filter((model) => model.connection_id === editing.value?.connection_id) ??
    [],
);
const searchConnections = computed(
  () => draft.value?.connections.filter((item) => item.service_kind === "search") ?? [],
);
const settingsTabs = [
  { id: "services", label: "模型服务", icon: SlidersHorizontal },
  { id: "bindings", label: "用途分配", icon: CircleCheck },
  { id: "search", label: "搜索服务", icon: SearchIcon },
];
function moveSettingsTab(event: KeyboardEvent) {
  if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
  event.preventDefault();
  const buttons = Array.from((event.currentTarget as HTMLElement).querySelectorAll<HTMLButtonElement>('[role="tab"]'));
  const current = buttons.indexOf(event.target as HTMLButtonElement);
  const index = event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1
    : (current + (event.key === "ArrowRight" ? 1 : -1) + buttons.length) % buttons.length;
  buttons[index]?.focus();
  buttons[index]?.click();
}
const modelProviders = computed(() =>
  providers.value.filter(
    (provider) =>
      !provider.adapter_ids.some(
        (adapter) =>
          adapter === "brave_search" || adapter === "bing_browser" || adapter === "so_browser",
      ),
  ),
);
const modelConnections = computed(
  () => draft.value?.connections.filter((item) => item.service_kind === "model") ?? [],
);
const environmentLabel = computed(() => {
  const mode = environment.value?.runtime_mode;
  if (mode === "managed") return "环境配置 · 未启用";
  if (mode === "test") return "测试环境 · 未启用";
  return "环境配置";
});
const matchesProvider = (name: string) => name.toLocaleLowerCase().includes(providerSearch.value.trim().toLocaleLowerCase());
function freshEntries(connection: ConnectionDraftV1) {
  const check = catalogChecks.value[connection.connection_id];
  if (check?.revision !== connection.revision || check.snapshot?.refresh_state !== "fresh"
    || state.value?.disabled_connection_ids.includes(connection.connection_id)) return [];
  return check.snapshot.entries.filter(entry => entry.account_listed || entry.source === "official");
}
function serviceModels(connection: ConnectionDraftV1) {
  const entries = new Map(freshEntries(connection).map(entry => [entry.model_id, entry]));
  return modelsOf(connection).map(model => {
    const entry = entries.get(model.model_id);
    return { model, entry, name: modelDisplayName(model, connection.provider_key, entry) };
  });
}
const visibleConnections = computed(() => modelConnections.value.filter(connection => matchesProvider(connection.display_name)
  || matchesProvider(connection.provider_key)
  || modelsOf(connection).some(model => matchesProvider(model.model_id) || matchesProvider(model.display_name))
  || freshEntries(connection).some(entry => matchesCatalogModel(entry, providerSearch.value))
  || matchesProvider(modelProviders.value.find(provider => provider.provider_key === connection.provider_key)?.display_name ?? connection.provider_key)));
let lifetime = 0;
watch(
  [() => auth.identityRevision, canRead],
  () => {
    lifetime += 1;
    draft.value = undefined;
    state.value = undefined;
    active.value = undefined;
    environment.value = undefined;
    environmentError.value = "";
    providers.value = [];
    destinations.value = [];
    releases.value = [];
    bindings.value = [];
    search.value = null;
    searchEdit.value = null;
    bindingEdit.value = undefined;
    editOriginal.value = "";
    searchTests.value = {};
    drawerOpen.value = false;
    initialProviderKey.value = undefined;
    providerSearch.value = "";
    catalogChecks.value = {};
    pendingBindings.value = false;
    reason.value = "";
    error.value = "";
    message.value = "";
    busy.value = false;
    loading.value = false;
    selectedMode.value = showcaseMode ? "intranet" : "connected";
    tab.value = "services";
    detailPanel.value = null;
    selectedPurpose.value = "answer";
    availabilityRequest += 1;
    availability.value = undefined;
    availabilityLoading.value = false;
    availabilityError.value = "";
    if (canRead.value) void load();
  },
  { immediate: true, flush: "sync" },
);
onBeforeUnmount(() => { lifetime += 1; });
async function refreshAvailability() {
  if (!canRead.value) return;
  const current = lifetime, request = ++availabilityRequest;
  availabilityLoading.value = true;
  availabilityError.value = "";
  try {
    const result = await fetchNetworkAvailability();
    if (current === lifetime && request === availabilityRequest) availability.value = result;
  } catch {
    if (current === lifetime && request === availabilityRequest)
      availabilityError.value = "暂时无法读取当前账号的问答准入状态。配置与草稿已保留，可稍后刷新状态。";
  } finally {
    if (current === lifetime && request === availabilityRequest) availabilityLoading.value = false;
  }
}
function acceptDraft(value: ModelAccessDraftV1) {
  draft.value = value;
  searchTests.value = {};
  bindings.value = value.purpose_bindings.map(
    ({ purpose_id, network_mode, model_entry_id, timeout_seconds, max_output_tokens }) => ({
      purpose_id,
      network_mode,
      model_entry_id,
      timeout_seconds,
      max_output_tokens,
    }),
  );
  const config = value.search_service;
  search.value = config
    ? {
        connection_id: config.connection_id,
        adapter_id: config.adapter_id,
        timeout_seconds: config.timeout_seconds,
        max_results: config.max_results,
        max_pages: config.max_pages,
        max_page_bytes: config.max_page_bytes,
        max_total_bytes: config.max_total_bytes,
      }
    : null;
  pendingBindings.value = false;
}
function displayError(caught: unknown) {
  if (caught instanceof IdentityApiError) {
    if (caught.code === "MODEL_ACCESS_DISABLED")
      return "模型接入中心尚未启用，请由部署管理员完成配置后重试。";
    if (caught.code === "egress_destination_denied")
      return "模型服务地址未通过安全校验，请检查服务地址、DNS 解析及代理设置。";
    if (caught.status === 409)
      return "配置已被其他操作修改。当前输入已保留，请重新加载并核对最新版本后重试。";
    if (caught.status === 403) return "当前账号没有执行此操作的权限。";
  }
  return caught instanceof Error ? caught.message : "模型配置服务暂时不可用，请重试。";
}
async function load() {
  const current = lifetime;
  loading.value = true;
  error.value = "";
  try {
    const [config, currentState, providerList, destinationList, history, environmentResult] = await Promise.all([
      modelAccessApi.draft(),
      modelAccessApi.state(),
      modelAccessApi.providers(),
      modelAccessApi.destinations(),
      modelAccessApi.releases(),
      modelAccessApi.environment().then(
        value => ({ value, error: "" }),
        caught => ({ value: undefined, error: `环境配置同步失败：${displayError(caught)}` }),
      ),
    ]);
    const currentRelease = currentState.active_release_id
      ? await modelAccessApi.release(currentState.active_release_id)
      : undefined;
    if (current !== lifetime) return;
    acceptDraft(config);
    state.value = currentState;
    active.value = currentRelease;
    environment.value = environmentResult.value;
    environmentError.value = environmentResult.error;
    providers.value = providerList;
    destinations.value = destinationList;
    releases.value = history.items;
    nextCursor.value = history.next_cursor;
    checkCloudCatalogs();
    void refreshAvailability();
  } catch (caught) {
    if (current === lifetime) error.value = displayError(caught);
  } finally {
    if (current === lifetime) loading.value = false;
  }
}
function checkCloudCatalogs() {
  if (!canManage.value || !auth.hasCapability("network.external_model.use")) return;
  const current = lifetime;
  for (const connection of modelConnections.value) {
    const id = connection.connection_id;
    const provider = providers.value.find(item => item.provider_key === connection.provider_key);
    if (!provider || provider.catalog_discovery === "unsupported" || connection.adapter_id === "jina_rerank" ||
        (provider.catalog_discovery === "authenticated" && !connection.credential_configured) ||
        state.value?.disabled_connection_ids.includes(id) ||
        !destinations.value.some(item => item.destination_id === connection.destination_id &&
          item.destination_revision === connection.destination_revision && item.network_mode === "connected" &&
          item.base_url === connection.base_url)) continue;
    const request = modelAccessApi.refreshCatalog({ connection_id: id, connection_revision: connection.revision });
    catalogChecks.value[id] = { revision: connection.revision, request };
    void request.then(snapshot => {
      if (current !== lifetime || catalogChecks.value[id]?.request !== request) return;
      catalogChecks.value[id].snapshot = snapshot;
    }, () => {
      if (current === lifetime && catalogChecks.value[id]?.request === request)
        catalogChecks.value[id].failed = true;
    });
  }
}
function catalogWarning(connection: ConnectionDraftV1) {
  const check = catalogChecks.value[connection.connection_id];
  if (check?.revision !== connection.revision || state.value?.disabled_connection_ids.includes(connection.connection_id)) return "";
  if (check.failed || (check.snapshot && check.snapshot.refresh_state !== "fresh")) return "目录刷新失败";
  if (serviceModels(connection).some(({ model, entry }) => entry?.account_listed && entry.model_version && entry.version_source !== "reference"
    && (model.recorded_version || entry.previous_version) && model.recorded_version !== entry.model_version)) return "检测到版本变化";
  return "";
}
function testPurpose(kind?: string): ModelPurposeId {
  if (kind === "rerank") return "document_rerank";
  if (kind === "embedding" || kind === "ocr") return kind;
  return "answer";
}
async function retestModel(connection: ConnectionDraftV1, model: ModelEntryV1) {
  if (!canManage.value || busy.value || state.value?.disabled_connection_ids.includes(connection.connection_id)) return;
  await perform(async isCurrent => {
    const result = await modelAccessApi.test({
      connection_id: connection.connection_id, connection_revision: connection.revision,
      model_id: model.model_id, purpose_id: testPurpose(model.model_kind),
    });
    if (!isCurrent()) return;
    if (result.status !== "passed") throw new Error(`${model.model_id} 测试失败（${result.error_code ?? "请稍后重试"}）`);
    message.value = `${model.model_id} 连接测试通过。`;
  });
}
function acceptCatalog(connection: ConnectionDraftV1, snapshot: CatalogSnapshotV1) {
  catalogChecks.value[connection.connection_id] = {
    revision: connection.revision, request: Promise.resolve(snapshot), snapshot,
  };
}
async function perform(action: (isCurrent: () => boolean) => Promise<void>) {
  const current = lifetime;
  busy.value = true;
  error.value = "";
  message.value = "";
  try {
    await action(() => current === lifetime);
  } catch (caught) {
    if (current === lifetime) {
      error.value = displayError(caught);
      message.value = "";
    }
  } finally {
    if (current === lifetime) busy.value = false;
  }
}
async function reloadDestinations() {
  await perform(async isCurrent => {
    const items = await modelAccessApi.destinations();
    if (isCurrent()) destinations.value = items;
  });
}
function connectionWrite(connection: ConnectionDraftV1): ConnectionWriteV1 {
  const {
    display_name,
    provider_key,
    adapter_id,
    service_kind,
    base_url,
    destination_id,
    destination_revision,
    logo_asset_id,
  } = connection;
  return {
    connection_id: connection.connection_id,
    input: {
      display_name,
      provider_key,
      adapter_id,
      service_kind,
      base_url,
      destination_id,
      destination_revision,
      logo_asset_id,
    },
    credential: { action: "retain" },
    models: (draft.value?.models ?? [])
      .filter((model) => model.connection_id === connection.connection_id)
      .map((model) => ({
        model_entry_id: model.model_entry_id,
        model_id: model.model_id,
        recorded_version: model.recorded_version,
        display_name: model.display_name,
        model_kind: model.model_kind,
        capabilities: { ...model.capabilities },
        reasoning_effort: model.reasoning_effort ?? null,
        metadata_provenance: {
          source: model.metadata_provenance.source,
          source_ref: model.metadata_provenance.source_ref,
        },
      })),
  };
}
function writeDraft(): ModelAccessDraftWriteV1 {
  if (!draft.value) throw new Error("请先加载配置。");
  return {
    schema_version: "model-access.v1",
    expected_revision: draft.value.revision,
    connections: draft.value.connections.map(connectionWrite),
    purpose_bindings: bindings.value,
    search_service: search.value,
  };
}
let connectionOpener: HTMLElement | null = null;
let connectionScroll: { element: HTMLElement; top: number } | null = null;
watch([drawerOpen, busy], ([open, saving]) => {
  // Save closes the panel before its API work finishes; wait until the trigger is enabled.
  if (!open && !saving && connectionOpener?.isConnected) {
    connectionOpener.focus({ preventScroll: true });
    if (connectionScroll) connectionScroll.element.scrollTop = connectionScroll.top;
    connectionOpener = null;
    connectionScroll = null;
  }
}, { flush: "post" });

function openConnection(connection?: ConnectionDraftV1, providerKey?: string, view: "connection" | "models" | "model" = "connection", modelId?: string, searchService = false) {
  if (!canManage.value || busy.value) return;
  detailPanel.value = null;
  drawerView.value = view;
  editingModelId.value = modelId;
  addingSearch.value = connection?.service_kind === "search" || searchService;
  // Opening disables the trigger before the child can remember it.
  connectionOpener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  const scroll = document.querySelector<HTMLElement>(".route-stage");
  connectionScroll = scroll ? { element: scroll, top: scroll.scrollTop } : null;
  initialProviderKey.value = providerKey;
  editing.value = connection ? { ...connection, display_name: connectionDisplayName(connection, providers.value) } : undefined;
  drawerOpen.value = true;
  error.value = "";
}
async function saveConnection(connection: ConnectionWriteV1, testedModels: (string | null)[] = [], activation?: { defaultModelId: string }) {
  if (!canManage.value || busy.value) return;
  if (activation && !canActivateConnection.value) { error.value = activationHint.value; return; }
  const current = lifetime;
  await perform(async (isCurrent) => {
    const payload = writeDraft();
    const index = payload.connections.findIndex(
      (item) => item.connection_id && item.connection_id === connection.connection_id,
    );
    if (index < 0) payload.connections.push(connection);
    else payload.connections[index] = connection;
    const validModels = new Set(
      payload.connections.flatMap((item) => item.models.map((model) => model.model_entry_id)),
    );
    payload.purpose_bindings = payload.purpose_bindings.filter((binding) =>
      validModels.has(binding.model_entry_id),
    );
    const saved = await modelAccessApi.save(payload);
    if (current !== lifetime) return;
    acceptDraft(saved);
    drawerOpen.value = false;
    message.value = "连接已保存为草稿，尚未发布。";
    const savedConnection = connection.connection_id
      ? saved.connections.find((item) => item.connection_id === connection.connection_id)
      : saved.connections.find(
          (item) =>
            !payload.connections.some(
              (previous) => previous.connection_id === item.connection_id,
            ),
        );
    if (!savedConnection) throw new Error("连接已保存，请重新加载后核验保存版本。");
    if (activation?.defaultModelId) {
      const model = saved.models.find(item => item.connection_id === savedConnection.connection_id && item.model_id === activation.defaultModelId && item.model_kind === "chat");
      if (!model) throw new Error("连接已保存，默认模型已变更，请重新选择。");
      const mode = destinations.value.find(item => item.destination_id === savedConnection.destination_id)?.network_mode;
      if (!mode) throw new Error("连接已保存，接收方已变更，请重新加载后选择默认模型。");
      applyDefaultModel(mode, model.model_entry_id);
      const updated = await modelAccessApi.save(writeDraft());
      if (!isCurrent()) return;
      acceptDraft(updated);
    }
    if (activation) {
      const checked = await modelAccessApi.validate(draft.value!.revision);
      if (!isCurrent()) return;
      const issues = checked.issues.filter(item => item.code !== "MODEL_TEST_REQUIRED");
      if (issues.length) { error.value = validationMessage(issues); message.value = "连接已保存为草稿，当前服务保持不变。"; return; }
    }
    const tested = new Set<string>();
    if (testedModels.length) {
      message.value = "连接已保存，正在核验保存版本…";
      const testConnection = draft.value!.connections.find(item => item.connection_id === savedConnection.connection_id)!;
      for (const model of testedModels) {
        const entry = draft.value!.models.find(
          (item) => item.connection_id === savedConnection.connection_id && item.model_id === model,
        );
        const purpose = testPurpose(entry?.model_kind);
        const result = await modelAccessApi.test({
          connection_id: savedConnection.connection_id,
          connection_revision: testConnection.revision,
          ...(model ? { model_id: model, purpose_id: purpose } : {}),
        });
        if (current !== lifetime) return;
        if (result.status !== "passed")
          throw new Error(`连接已保存，${model ? `模型 ${model} ` : ""}保存版本核验失败：${model ? result.error_code ?? "请重新测试" : searchFailure(result.error_code)}。未发布本次修改，原已发布配置继续生效。`);
        if (entry) tested.add(`${entry.model_entry_id}:${purpose}`);
      }
      message.value = "保存版本连接测试通过，尚未发布。";
    }
    if (activation) await publishDraft(isCurrent, tested);
  });
}
async function saveBindings(successMessage = "用途分配已保存为草稿，尚未发布。") {
  const current = lifetime;
  await perform(async () => {
    const saved = await modelAccessApi.save(writeDraft());
    if (current !== lifetime) return;
    acceptDraft(saved);
    message.value = successMessage;
  });
}
function bindingFor(purpose: ModelPurposeId, mode: ModelNetworkMode) {
  return bindings.value.find((item) => item.purpose_id === purpose && item.network_mode === mode);
}
const publishedEmbeddings = computed(() => active.value?.purpose_bindings.filter(b => b.purpose_id === "embedding") ?? []);
const embeddingAssignmentChanged = computed(() => Boolean(active.value) && modes.some(mode =>
  bindingFor("embedding", mode.id)?.model_entry_id !== publishedEmbeddings.value.find(b => b.network_mode === mode.id)?.model_entry_id));
function restorePublishedEmbeddings() {
  if (!canManage.value || busy.value || !embeddingAssignmentChanged.value) return;
  if (publishedEmbeddings.value.some(b => !modelOptions("embedding", b.network_mode).some(option => option.value === b.model_entry_id))) {
    error.value = "已发布的向量模型在草稿中不可用，请先恢复对应的模型服务。";
    return;
  }
  bindings.value = [
    ...bindings.value.filter(b => b.purpose_id !== "embedding"),
    ...publishedEmbeddings.value.map(({ purpose_id, network_mode, model_entry_id, timeout_seconds, max_output_tokens }) =>
      ({ purpose_id, network_mode, model_entry_id, timeout_seconds, max_output_tokens })),
  ];
  pendingBindings.value = true;
  error.value = "";
  message.value = "已恢复两个模式的向量化分配，保存并发布后生效。";
}
function setDefaultModel(mode: ModelNetworkMode, selected: string | number) {
  if (!canManage.value || busy.value) return false;
  const id = String(selected);
  if (id && !modelOptions("chat", mode).some((option) => option.value === id)) return false;
  applyDefaultModel(mode, id);
  return true;
}
async function saveDefaultModel(mode: ModelNetworkMode, selected: string | number) {
  if (loading.value || !draft.value || !state.value) return;
  const id = String(selected);
  if (id === (bindingFor("answer", mode)?.model_entry_id ?? "")) return;
  if (!setDefaultModel(mode, id)) return;
  await saveBindings("默认对话模型已保存为草稿。");
}
function applyDefaultModel(mode: ModelNetworkMode, id: string) {
  const previous = bindingFor("answer", mode)?.model_entry_id;
  // Planning always requires an explicit assignment, even when it shares the answer model.
  for (const purpose of purposes.filter((item) => item.kind === "chat" && item.id !== "analysis_planning")) {
    const existing = bindingFor(purpose.id, mode);
    if (purpose.id !== "answer" && existing && existing.model_entry_id !== previous) continue;
    if (existing && id) existing.model_entry_id = id;
    else assign(purpose.id, mode, id);
  }
  pendingBindings.value = true;
}
function assign(purpose: ModelPurposeId, mode: ModelNetworkMode, model: string | number) {
  bindings.value = bindings.value.filter(
    (item) => item.purpose_id !== purpose || item.network_mode !== mode,
  );
  if (model)
    bindings.value.push({
      purpose_id: purpose,
      network_mode: mode,
      model_entry_id: String(model),
      timeout_seconds: 60,
    });
  pendingBindings.value = true;
}
function modelOptions(kind: string, mode: ModelNetworkMode) {
  return [
    { value: "", label: "未配置" },
    ...(draft.value?.models ?? [])
      .filter((model) => {
        const connection = draft.value?.connections.find(
          (item) => item.connection_id === model.connection_id,
        );
        const destination = destinations.value.find(
          (item) => item.destination_id === connection?.destination_id,
        );
        return (
          model.model_kind === kind &&
          connection?.service_kind === "model" &&
          !state.value?.disabled_connection_ids.includes(connection.connection_id) &&
          (mode === "connected" || destination?.network_mode === "intranet")
        );
      })
      .map((model) => ({
        value: model.model_entry_id,
        label: modelOptionLabel(model),
      })),
  ];
}
function setSearch(id: string | number) {
  const connection = searchConnections.value.find((item) => item.connection_id === id);
  if (connection && connection.connection_id === search.value?.connection_id) {
    searchEdit.value = { ...search.value };
    return;
  }
  searchEdit.value = connection
    ? {
        connection_id: connection.connection_id,
        adapter_id: connection.adapter_id,
        timeout_seconds: 10,
        max_results: 5,
        max_pages: 5,
        max_page_bytes: 1048576,
        max_total_bytes: 5242880,
      }
    : null;
}
function searchFailure(code?: string | null): string {
  const messages: Record<string, string> = {
    SEARCH_BROWSER_UNAVAILABLE: "搜索浏览器未就绪，请检查后端 Chromium 安装。",
    SEARCH_TIMEOUT: "搜索请求超时，请稍后重试。",
    SEARCH_VERIFICATION_REQUIRED: "搜索站点要求验证，本次测试未通过。",
    SEARCH_PROVIDER_REJECTED: "搜索站点拒绝请求，请稍后重试。",
    SEARCH_LAYOUT_UNAVAILABLE: "搜索页面暂时无法解析，需检查搜索适配器。",
    SEARCH_RESULTS_UNSAFE: "返回结果未通过安全检查。",
    SEARCH_RESULTS_EMPTY: "测试未返回搜索结果，请稍后重试。",
    MODEL_CONNECTION_DISABLED: "连接已停用，请先恢复。",
  };
  return messages[code ?? ""] ?? "搜索连接测试失败，请检查服务地址和网络后重试。";
}
async function testSearchConnection(connection: ConnectionDraftV1) {
  if (!canManage.value || busy.value || connection.service_kind !== "search" || state.value?.disabled_connection_ids.includes(connection.connection_id)) return;
  await perform(async isCurrent => {
    searchTests.value[connection.connection_id] = { failed: false, text: "正在测试连接…" };
    try {
      const result = await modelAccessApi.test({ connection_id: connection.connection_id, connection_revision: connection.revision });
      if (!isCurrent()) return;
      searchTests.value[connection.connection_id] = { failed: result.status !== "passed", text: result.status === "passed" ? "本次连接测试通过 · 不代表持续可用" : searchFailure(result.error_code) };
    } catch (caught) {
      if (isCurrent()) searchTests.value[connection.connection_id] = { failed: true, text: displayError(caught) };
    }
  });
}
function statusOf(connection: ConnectionDraftV1) {
  if (state.value?.disabled_connection_ids.includes(connection.connection_id)) return "已停用";
  const published = active.value?.connections.find(
    (item) => item.connection_id === connection.connection_id,
  );
  if (published)
    return published.revision === connection.revision ? "配置已发布" : "旧版本已发布 · 有草稿修改";
  return {
    draft: "草稿 · 尚未发布",
    validation_failed: "验证失败",
    ready: "连接已就绪 · 尚未发布",
    disabled: "已停用",
  }[connection.state];
}
function validationMessage(issues: { field_path: string; code: string }[]) {
  const grouped = new Map<string, Set<string>>();
  for (const issue of issues) {
    const parts = issue.field_path.split(".");
    const part = parts.at(-1);
    const binding = /^purpose_bindings\.\d+$/.test(issue.field_path)
      ? draft.value?.purpose_bindings[Number(part)]
      : undefined;
    const label = issue.field_path === "purpose_bindings"
      ? "默认模型"
      : issue.field_path === "search_service"
        ? "搜索服务"
        : purposes.find((item) => item.id === (binding?.purpose_id ?? part))?.label ?? "模型参数";
    const hint =
      (
        {
          MODEL_NOT_CONFIGURED: "请选择模型",
          MODEL_CAPABILITY_MISSING: "请在模型编辑面板中补全能力与容量",
          MODEL_INDEX_INCOMPATIBLE: "需先完成兼容索引准备",
          MODEL_CONNECTION_DISABLED: "连接已停用，请先恢复",
          MODEL_TEST_REQUIRED: "需要重新测试",
          egress_destination_denied: "服务地址未获准",
        } as Record<string, string>
      )[issue.code] ?? "请检查配置";
    const mode = modes.find(item => item.id === (binding?.network_mode ?? parts[1]));
    const heading = mode ? `${mode.label} · ${hint}` : hint;
    if (!grouped.has(heading)) grouped.set(heading, new Set());
    grouped.get(heading)!.add(label);
  }
  return `暂不能发布：${[...grouped.entries()]
    .map(([hint, labels]) => `${hint}（${[...labels].join("、")}）`)
    .join("；")}`;
}
function probePurpose(purpose: ModelPurposeId): ModelPurposeId {
  if (["embedding", "ocr", "document_rerank"].includes(purpose)) return purpose;
  return structuredPurposes.has(purpose) ? "query_understanding" : "answer";
}
async function publish() {
  if (!canPublish.value || !draft.value || !state.value || busy.value || !hasPublishChanges.value) return;
  await perform(isCurrent => publishDraft(isCurrent));
}
async function publishDraft(isCurrent: () => boolean, tested = new Set<string>()) {
    if (!canPublish.value || !isCurrent()) return;
    if (pendingBindings.value) {
      const saved = await modelAccessApi.save(writeDraft());
      if (!isCurrent()) return;
      acceptDraft(saved);
    }
    const checked = await modelAccessApi.validate(draft.value!.revision);
    if (!isCurrent()) return;
    const issues = checked.issues.filter((item) => item.code !== "MODEL_TEST_REQUIRED");
    if (issues.length) {
      error.value = validationMessage(issues);
      return;
    }
    const requiredTests = new Set(checked.issues.map(item => item.field_path));
    message.value = requiredTests.size ? "正在检查模型连接…" : "正在发布已核验的配置…";
    for (const [index, binding] of draft.value!.purpose_bindings.entries()) {
      if (!requiredTests.has(`purpose_bindings.${index}`)) continue;
      const model = draft.value!.models.find(
        (item) => item.model_entry_id === binding.model_entry_id,
      );
      const connection = draft.value!.connections.find(
        (item) => item.connection_id === model?.connection_id,
      );
      if (!model || !connection) throw new Error("请重新选择任务使用的模型。");
      const purpose = probePurpose(binding.purpose_id);
      const key = `${model.model_entry_id}:${purpose}`;
      if (tested.has(key)) continue;
      tested.add(key);
      const result = await modelAccessApi.test({
        connection_id: connection.connection_id,
        connection_revision: connection.revision,
        model_id: model.model_id,
        purpose_id: purpose,
      });
      if (!isCurrent()) return;
      if (result.status !== "passed") {
        const label = purposes.find(item => item.id === binding.purpose_id)?.label ?? "模型";
        const check = purpose === "query_understanding" ? "结构化 JSON 回复" : label;
        if (result.error_code === "MODEL_PROVIDER_TIMEOUT")
          throw new Error(`${check}测试超时，服务未在测试时限内响应，请稍后重试。`);
        throw new Error(`${model.model_id} 的${check}测试失败（${result.error_code ?? "未返回结果"}）。请在模型服务中复测该能力。`);
      }
    }
    if (search.value && requiredTests.has("search_service")) {
      const connection = draft.value!.connections.find(
        (item) => item.connection_id === search.value!.connection_id,
      );
      if (!connection) throw new Error("请重新选择搜索连接。");
      const result = await modelAccessApi.test({
        connection_id: connection.connection_id,
        connection_revision: connection.revision,
      });
      if (!isCurrent()) return;
      if (result.status !== "passed") throw new Error(searchFailure(result.error_code));
    }
    const previousRelease = active.value;
    const result = await modelAccessApi.publish(
      draft.value!.revision,
      state.value!.activation_revision,
      reason.value.trim() || "更新模型配置",
    );
    if (!isCurrent()) return;
    state.value = result.state;
    active.value = result.release;
    reason.value = "";
    await load();
    if (isCurrent()) message.value = "新配置已发布。";
    if (isCurrent()) await syncConversationDefault(previousRelease, result.release, isCurrent);
}
async function syncConversationDefault(previous: ModelAccessReleaseV1 | undefined, release: ModelAccessReleaseV1, isCurrent: () => boolean) {
  if (!dialogue.networkBinding) return;
  const mode = dialogue.networkBinding.answer_method === "intranet" ? "intranet" : "connected";
  const defaultOf = (value: ModelAccessReleaseV1 | undefined) => value?.purpose_bindings.find(binding => binding.purpose_id === "answer" && binding.network_mode === mode)?.model_entry_id;
  if (defaultOf(previous) === defaultOf(release)) return;
  const synced = await dialogue.syncDefaultAnswerModel();
  if (isCurrent()) message.value += synced
    ? dialogue.defaultModelSyncSession
      ? " 当前回答完成后，会话将同步默认模型及图标。"
      : " 当前会话已同步默认模型，名称和图标已更新。"
    : " 当前会话暂未切换（可能正在生成或服务不可用），请在聊天页重新选择默认模型。";
}
async function rollback(release: ModelAccessReleaseV1) {
  await perform(async (isCurrent) => {
    const previousRelease = active.value;
    const result = await modelAccessApi.rollback(
      release.release_id,
      state.value!.activation_revision,
      reason.value.trim() || "恢复历史模型配置",
    );
    if (!isCurrent()) return;
    state.value = result.state;
    active.value = result.release;
    reason.value = "";
    await load();
    if (isCurrent()) message.value = "已创建回退版本并启用。";
    if (isCurrent()) await syncConversationDefault(previousRelease, result.release, isCurrent);
  });
}
async function toggleConnection(connection: ConnectionDraftV1) {
  await perform(async (isCurrent) => {
    const disabled = state.value!.disabled_connection_ids.includes(connection.connection_id);
    const result = await modelAccessApi.connectionState(
      connection.connection_id,
      disabled ? "restore" : "disable",
      state.value!.activation_revision,
      reason.value.trim() || `${disabled ? "恢复" : "停用"}连接：${connection.display_name}`,
    );
    if (!isCurrent()) return;
    state.value = result;
    void refreshAvailability();
    reason.value = "";
    message.value = disabled ? "连接已恢复。" : "连接已停用，后续调用将被阻止。";
  });
}
async function moreHistory() {
  await perform(async (isCurrent) => {
    const page = await modelAccessApi.releases(nextCursor.value ?? undefined);
    if (!isCurrent()) return;
    releases.value.push(...page.items);
    nextCursor.value = page.next_cursor;
  });
}
</script>

<template>
  <div class="model-page" :inert="drawerOpen || Boolean(detailPanel) || undefined">
    <ConsolePageHeader title="模型配置">
      <template #actions>
        <ConsoleRefreshButton :disabled="loading || busy || !canRead" aria-label="重新加载模型配置" :loading="loading" @refresh="load" />
        <button class="primary" :disabled="!canManage || busy || loading || !draft" @click="openConnection()"><Plus :size="16" />添加模型服务</button>
      </template>
    </ConsolePageHeader>
    <p v-if="showcaseMode" class="muted">
      合成演示 · 用途分配草稿保存在当前标签页。模型连接、探测和发布在演示中停用。
    </p>
    <p v-if="!canRead" class="empty" role="status">当前账号没有模型配置读取权限，请联系管理员。</p>
    <p v-if="error && !drawerOpen && !detailPanel" class="error" role="alert">{{ error }}</p>
    <p v-if="message && !error" class="notice" :class="{ 'notice-success': !busy && !loading }" role="status">{{ message }}</p>
    <p v-if="loading" class="empty" role="status">正在加载模型配置…</p>
    <template v-if="draft && state && canRead">
      <div class="settings-navigation">
        <nav class="settings-tabs" role="tablist" aria-label="模型配置" @keydown="moveSettingsTab">
          <button v-for="item in settingsTabs" :id="`model-tab-${item.id}`" :key="item.id" role="tab" :aria-selected="tab === item.id" :tabindex="tab === item.id ? 0 : -1" :aria-controls="`model-panel-${item.id}`" @click="tab = item.id">{{ item.label }}</button>
        </nav>
        <div class="actions">
          <button class="text-button" aria-haspopup="dialog" @click="detailPanel = 'availability'">问答准入</button>
          <button class="text-button" aria-haspopup="dialog" @click="detailPanel = 'history'"><History :size="16" />变更记录</button>
        </div>
      </div>
      <section v-if="tab === 'services'" id="model-panel-services" class="tab-content" role="tabpanel" aria-labelledby="model-tab-services">
        <section class="purpose-panel">
          <div class="default-model-field">
            <h2>默认对话模型</h2>
            <AppSelect
              :model-value="bindingFor('answer', selectedMode)?.model_entry_id ?? ''"
              :options="modelOptions('chat', selectedMode)"
              :aria-label="`默认文字模型 ${modes.find(mode => mode.id === selectedMode)?.label}`"
              :disabled="!canManage || busy || loading || !draft.models.length"
              @update:model-value="saveDefaultModel(selectedMode, $event)"
            />
            <small>{{ modeLabel }}</small>
            <small v-if="busy || pendingBindings || hasPublishChanges" role="status">{{ busy ? '正在处理…' : pendingBindings ? '有未保存的修改。' : '草稿已保存，待发布生效。' }}</small>
            <button v-if="hasPublishChanges" :disabled="!canPublish || busy || loading" @click="publish">发布配置</button>
          </div>
          <label v-if="modelConnections.length" class="provider-search field-shell"><SearchIcon :size="16" /><input v-model="providerSearch" aria-label="搜索模型服务" placeholder="搜索服务、模型 ID 或版本"></label>
        </section>
        <p v-if="environmentError" class="error" role="alert">{{ environmentError }}请重新加载。</p>
        <div v-if="environment?.models.length" class="connection-grid">
          <article v-for="model in environment.models" :key="'environment-' + model.provider_key" class="connection-row environment-card">
            <ProviderIcon :provider-key="model.provider_key" :size="36" administration />
            <div class="connection-info">
              <h3>{{ model.provider_key === 'glm' ? '智谱 GLM' : 'Ollama' }}</h3>
              <p>{{ environmentLabel }}</p>
              <p>{{ model.role === 'primary' ? '对话主模型' : '对话备用模型' }} · {{ model.model_id }}</p>
              <p>{{ model.credential_configured ? '凭据已配置 · 未验证连通性' : '本地服务 · 未验证连通性' }}</p>
            </div>
          </article>
        </div>

        <article v-for="connection in visibleConnections" :key="connection.connection_id" class="service-panel">
          <header class="service-heading">
            <ProviderIcon :provider-key="connection.provider_key" :logo-asset-id="connection.logo_asset_id" :size="36" administration />
            <div class="service-name">
              <h2>{{ connection.display_name }}</h2>
              <span v-if="statusOf(connection) !== '配置已发布'">{{ statusOf(connection) }}</span>
              <span v-if="catalogWarning(connection)" role="status">{{ catalogWarning(connection) }}</span>
            </div>
            <div class="service-actions">
              <button :disabled="!canManage || busy" @click="openConnection(connection)">连接设置</button>
              <button :disabled="!canManage || busy" @click="openConnection(connection, undefined, 'models')">管理模型</button>
              <button v-if="active?.connections.some(item => item.connection_id === connection.connection_id)" :disabled="!canPublish || busy" @click="toggleConnection(connection)">{{ state.disabled_connection_ids.includes(connection.connection_id) ? '恢复' : '停用' }}</button>
            </div>
          </header>
          <table class="model-table">
            <caption class="sr-only">{{ connection.display_name }}的模型</caption><colgroup><col class="name-col"><col class="kind-col"><col class="state-col"><col class="action-col"></colgroup>
            <thead><tr><th>模型名称</th><th>模型类型</th><th>配置状态</th><th>操作</th></tr></thead>
            <tbody>
              <tr v-for="{ model, entry, name } in serviceModels(connection)" :key="model.model_entry_id" class="model-row">
                <td><strong>{{ name }}</strong></td>
                <td>{{ kindLabels[model.model_kind] }}</td>
                <td class="model-state">
                  {{ modelStatus(model) }}
                  <small v-if="entry?.source === 'official'">仅官方文档列出，账号未确认</small>
                </td>
                <td>
                  <div class="row-actions">
                    <button class="text-button" :disabled="!canManage || busy" :aria-label="`编辑 ${name}`" @click="openConnection(connection, undefined, 'model', model.model_entry_id)">编辑</button>
                    <button v-if="entry?.account_listed" class="text-button" :disabled="!canManage || busy" title="调用此模型进行连接测试，可能产生 API 费用" @click="retestModel(connection, model)">重新测试</button>
                  </div>
                </td>
              </tr>
              <tr v-if="!modelsOf(connection).length"><td colspan="4" class="muted">暂无模型</td></tr>
            </tbody>
          </table>
        </article>
        <p v-if="!visibleConnections.length" class="empty service-panel" role="status">{{ providerSearch ? '没有匹配的服务，请更换关键词。' : '暂无模型服务' }}</p>
      </section>
      <section v-if="tab === 'bindings'" id="model-panel-bindings" class="service-panel tab-content" role="tabpanel" aria-labelledby="model-tab-bindings">
        <header class="settings-heading">
          <div class="mode-switch" role="group" aria-label="配置场景">
            <button v-for="mode in modes" :key="mode.id" :aria-pressed="selectedMode === mode.id" :class="{ selected: selectedMode === mode.id }" @click="selectedMode = mode.id">{{ mode.label }}</button>
          </div>
          <button v-if="canManage && pendingBindings" class="primary" :disabled="busy" @click="saveBindings()">保存用途分配</button>
        </header>
        <div class="binding-list">
          <div class="binding-row binding-heading" aria-hidden="true"><span>用途</span><span>分配模型</span><span>超时</span><span>操作</span></div>
          <div v-for="{ purpose, binding, name } in purposeRows" :key="`${purpose.id}-${selectedMode}`" class="binding-row">
            <strong>{{ purpose.label }}</strong>
            <span class="binding-model" :class="{ muted: !binding }" :title="name">{{ name }}</span>
            <span>{{ binding ? binding.timeout_seconds + ' 秒' : '—' }}</span>
            <button
              class="text-button"
              :aria-label="`${purpose.label} ${modeLabel}`"
              :disabled="busy || loading || (!canManage && !binding)"
              aria-haspopup="dialog"
              @click="openBinding(purpose.id)"
            >
              {{ canManage ? (binding ? "编辑" : "分配") : "查看" }}
            </button>
          </div>
        </div>
        <p v-if="embeddingAssignmentChanged" class="muted">向量化分配已更改。继续使用现有知识库向量模型时，可恢复已发布的分配；启用新的向量空间需先构建兼容索引。</p>
        <button v-if="embeddingAssignmentChanged" :disabled="!canManage || busy" @click="restorePublishedEmbeddings">恢复已发布的向量化分配</button>
      </section>
      <section v-if="tab === 'search'" id="model-panel-search" class="service-panel tab-content" role="tabpanel" aria-labelledby="model-tab-search">
        <header class="settings-heading"><div><h2>搜索服务</h2></div><button :disabled="!canManage || busy || !searchProviders.length" @click="openConnection(undefined, undefined, 'connection', undefined, true)"><Plus :size="16" />添加搜索服务</button></header>
        <p v-if="!searchConnections.length" class="muted">尚未配置搜索连接。</p>
        <article v-for="connection in searchConnections" :key="connection.connection_id" class="service-heading search-connection">
          <ProviderIcon :provider-key="connection.provider_key" :size="32" administration />
          <div class="service-name">
            <h3>{{ connectionDisplayName(connection, providers) }}</h3>
            <p class="muted">{{ statusOf(connection) }} · {{ active?.search_service?.connection_id === connection.connection_id ? '当前搜索连接' : '尚未设为当前搜索连接' }}</p>
          </div>
          <p role="status" :class="searchTests[connection.connection_id]?.failed ? 'error' : 'muted'">{{ searchTests[connection.connection_id]?.text ?? '本次尚未测试连接' }}</p>
          <button :disabled="!canManage || busy || state.disabled_connection_ids.includes(connection.connection_id)" title="仅发送固定公开关键词，不保存或发布配置" @click="testSearchConnection(connection)">测试连接</button>
          <button :disabled="!canManage || busy" @click="openConnection(connection)">连接设置</button>
          <button v-if="active?.connections.some(item => item.connection_id === connection.connection_id)" :disabled="!canPublish || busy" @click="toggleConnection(connection)">{{ state.disabled_connection_ids.includes(connection.connection_id) ? '恢复' : '停用' }}</button>
        </article>
        <div v-if="searchConnections.length || search" class="settings-heading search-summary">
          <div>
            <h3>搜索配置</h3>
            <p class="muted">{{ selectedSearch ? connectionDisplayName(selectedSearch, providers) : search ? "连接不可用" : "未配置搜索服务" }}<template v-if="search"> · 超时 {{ search.timeout_seconds }} 秒 · 最多 {{ search.max_results }} 条结果</template></p>
          </div>
          <div class="actions">
            <button :disabled="busy || loading" aria-haspopup="dialog" @click="openSearchSettings"><SlidersHorizontal :size="16" />搜索设置</button>
            <button v-if="canManage && pendingBindings" :disabled="busy" class="primary" @click="saveBindings('搜索配置已保存为草稿，尚未发布。')">保存搜索配置</button>
          </div>
        </div>
      </section>
      <section v-if="draft.connections.length && hasPublishChanges" class="publish-panel">
        <div>
          <h2>有待启用的修改</h2>
          <p v-if="pendingBindings || !bindings.length" class="muted">{{ pendingBindings ? "有未保存的修改" : "尚未选择默认模型" }}</p>
        </div>
        <details>
          <summary>变更说明（选填）</summary>
          <label>变更说明<input
            v-model="reason"
            aria-label="变更说明"
            maxlength="500"
            placeholder="更新模型配置"
            :disabled="!canPublish || busy"
          ></label>
        </details>
        <div class="actions">
          <button v-if="pendingBindings" :disabled="!canManage || busy" @click="saveBindings()">
            仅保存草稿
          </button><button
            class="primary"
            :disabled="!canPublish || busy || drawerOpen || !hasPublishChanges"
            @click="publish"
          >
            {{ busy ? "处理中…" : "保存并发布" }}
          </button>
        </div>
      </section>
    </template>
  </div>
  <ModelConnectionDrawer
    v-if="drawerOpen && canManage" :key="editing?.connection_id ?? initialProviderKey ?? 'new'"
    :initial-provider-key="initialProviderKey" :initial-view="drawerView" :initial-model-id="editingModelId"
    :initial-filter="editing && drawerView === 'models' && freshEntries(editing).some(item => matchesCatalogModel(item, providerSearch)) ? providerSearch : ''"
    :connection="editing" :models="modelsForEdit" :providers="addingSearch ? searchProviders : modelProviders" :destinations="destinations"
    :existing-connections="draft?.connections"
    :opening-catalog="editing && catalogChecks[editing.connection_id]?.revision === editing.revision ? catalogChecks[editing.connection_id].request : undefined"
    :can-activate="canActivateConnection && !addingSearch" :activation-hint="activationHint"
    :has-default-model="Boolean(editing && bindingFor('answer', editingMode))"
    :default-modes="bindings.filter(binding => binding.purpose_id === 'answer').map(binding => binding.network_mode)"
    :default-model-id="modelsForEdit.find(model => model.model_entry_id === bindingFor('answer', editingMode)?.model_entry_id)?.model_id"
    :saving="busy" :error="error"
    @catalog-refreshed="acceptCatalog" @close="drawerOpen = false" @save="saveConnection" @refresh-destinations="reloadDestinations"
  />

  <ModelSettingsPanel
    v-if="detailPanel && canRead && draft && state"
    :title="panelTitle"
    :compact="editingSettings"
    :busy="busy"
    :dirty="editChanged"
    @close="detailPanel = null"
  >
    <p v-if="error && !editingSettings" class="error" role="alert">{{ error }}</p>
    <section v-if="detailPanel === 'availability'" class="runtime-availability settings-panel">
      <header class="actions availability-actions">
        <ConsoleRefreshButton :disabled="availabilityLoading || busy" :loading="availabilityLoading" label="刷新状态" @refresh="refreshAvailability" />
      </header>
      <p v-if="availabilityLoading" class="muted" role="status">{{ availability ? '正在更新，以下为上次检查结果。' : '正在读取当前状态…' }}</p>
      <p v-else-if="availabilityError" class="muted" role="status">{{ availabilityError }}{{ availability ? '以下为上次检查结果。' : '' }}</p>
      <p v-else-if="availability === null" class="muted" role="status">准入检查尚未开放</p>
      <dl v-if="availability" :aria-busy="availabilityLoading">
        <div v-for="method in availability.methods" :key="method.answer_method" :class="{ available: method.available }">
          <dt><component :is="method.available ? CircleCheck : CircleAlert" :size="16" aria-hidden="true" />{{ { cloud: '云端问答', intranet: '内网问答', web_search: '联网搜索' }[method.answer_method] }}</dt>
          <dd>{{ method.available ? '准入检查通过' : networkReason(method.reason_code) }}</dd>
        </div>
      </dl>
    </section>
    <section v-else-if="detailPanel === 'history'" class="settings-panel">
      <header>
        <p class="muted">
          当前草稿版本 {{ draft.revision }} ·
          {{ draft.validation_state }}。回退会重新校验并创建新版本。
        </p>
      </header>
      <p v-if="!releases.length" class="empty">尚无发布记录</p>
      <article v-for="release in releases" :key="release.release_id" class="release-row">
        <div>
          <strong>{{ release.change_reason }}</strong>
          <p class="muted">
            {{ new Date(release.created_at).toLocaleString() }} · {{ release.created_by }}
          </p>
          <small>{{ release.release_id
          }}{{ release.release_id === state.active_release_id ? " · 当前发布版本" : "" }}</small>
        </div>
        <button
          :disabled="!canPublish || busy || release.release_id === state.active_release_id"
          @click="rollback(release)"
        >
          回退到此版本
        </button>
      </article>
      <button v-if="nextCursor" :disabled="busy" @click="moreHistory">加载更多</button>
    </section>
    <form v-else id="model-settings-edit" class="settings-panel edit-fields" @submit.prevent="applySettings">
      <template v-if="detailPanel === 'binding' && bindingEdit">
        <label>分配模型
          <AppSelect
            v-model="bindingEdit.model_entry_id"
            :options="modelOptions(currentPurpose.kind, selectedMode)"
            :aria-label="`${currentPurpose.label} ${modeLabel}`"
            :disabled="!canManage || busy"
          />
        </label>
        <div v-if="bindingEdit.model_entry_id" class="search-fields">
          <label>超时（秒）<input v-model.number="bindingEdit.timeout_seconds" aria-label="超时（秒）" required type="number" min="1" max="600" :disabled="!canManage || busy"></label>
          <label>输出上限（Token）<input v-model.number="bindingEdit.max_output_tokens" aria-label="输出上限（Token）" type="number" min="1" placeholder="使用默认上限" :disabled="!canManage || busy"></label>
        </div>
      </template>
      <template v-else-if="detailPanel === 'search'">
        <label>搜索连接<AppSelect
          :model-value="searchEdit?.connection_id ?? ''"
          :options="[
            { value: '', label: '未配置搜索服务' },
            ...searchConnections.map((item) => ({
              value: item.connection_id,
              label: connectionDisplayName(item, providers),
            })),
          ]"
          aria-label="搜索连接"
          :disabled="!canManage || busy"
          @update:model-value="setSearch"
        /></label>
        <div v-if="searchEdit" class="search-fields search-limits">
          <label
            v-for="field in [
              { key: 'timeout_seconds', label: '超时（秒）', max: 10 },
              { key: 'max_results', label: '最多结果数', max: 10 },
              { key: 'max_pages', label: '最多正文页数', max: 5 },
              { key: 'max_page_bytes', label: '每页最大字节数', max: 1048576 },
              { key: 'max_total_bytes', label: '总计最大字节数', max: 5242880 },
            ] as const"
            :key="field.key"
          >{{ field.label
          }}<input
            v-model.number="searchEdit[field.key]"
            type="number"
            required
            :min="field.key === 'max_pages' ? 0 : 1"
            :max="field.max"
            :disabled="!canManage || busy"
          ></label>
        </div>
      </template>
    </form>
    <template v-if="editingSettings" #footer="{ close }">
      <div class="actions edit-actions">
        <button @click="close">{{ canManage ? "取消" : "关闭" }}</button>
        <button v-if="canManage" class="primary" type="submit" form="model-settings-edit" :disabled="busy || !editChanged">应用修改</button>
      </div>
    </template>
  </ModelSettingsPanel>
</template>
<style scoped>
.model-page { width: 100%; min-width: 0; margin: 0 auto; display: grid; gap: var(--console-section-gap); color: var(--console-text-primary); }
h1,h2,h3,p { margin: 0; } h1 { font-size: var(--text-title); font-weight: var(--weight-semibold); } h2 { font-size: var(--text-chat); } h3 { font-size: var(--text-body); } p { line-height: var(--leading-ui); }
.muted,small { color: var(--console-text-secondary); font-size: var(--text-label); font-weight: var(--weight-regular); } small { overflow-wrap: anywhere; }
button { display: inline-flex; align-items: center; justify-content: center; gap: 8px; min-height: 36px; border: var(--border-width) solid var(--console-border); border-radius: 7px; background: var(--console-card-bg); padding: 8px 14px; color: inherit; font: inherit; font-size: var(--text-body); cursor: pointer; }
button:hover:not(:disabled) { background: var(--console-neutral-soft); } button:disabled { opacity: .48; cursor: not-allowed; }
button:focus-visible,summary:focus-visible,[role="tabpanel"]:focus-visible { outline: 2px solid var(--console-primary); outline-offset: 3px; }
button.primary { background: var(--console-primary); color: var(--c-on-brand); border-color: var(--console-primary); } button.primary:hover:not(:disabled) { filter: brightness(.94); }
.purpose-panel,.service-panel { min-width: 0; padding: 20px; border-radius: var(--console-card-radius); background: var(--console-card-bg); }
.purpose-panel { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 24px; padding-block: 14px; }
.purpose-panel h2 { font-size: var(--text-body); font-weight: var(--weight-semibold); }
.default-model-field { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; max-width: 100%; } .default-model-field :deep(.app-select) { width: 300px; max-width: 100%; } .default-model-field small { white-space: nowrap; }
.model-page :deep(.app-select__trigger) { font-size: var(--text-body); font-weight: var(--weight-regular); line-height: var(--leading-ui); }
.default-model-field :deep(.app-select__trigger) { box-shadow: none; } /* taste-skill-ignore: removes the inherited control shadow */
.settings-tabs { display: flex; flex-wrap: wrap; gap: 4px; padding-bottom: 8px; border-bottom: var(--border-width) solid var(--console-border); }
.settings-tabs button { min-height: 44px; border-color: transparent; background: transparent; font-size: var(--text-label); }
.settings-tabs button[aria-selected="true"] { color: var(--console-primary-ink); background: var(--console-primary-soft); font-weight: var(--weight-semibold); }
.settings-panel { min-width: 0; display: grid; gap: 14px; padding-top: 20px; }
.settings-panel header p { margin-top: 6px; }
.settings-heading { display: flex; align-items: center; justify-content: space-between; gap: 16px; }
.settings-heading button { min-width: 100px; font-size: var(--text-label); }
.availability-actions { justify-content: flex-end; }
.runtime-availability dl { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; margin: 0; font-size: var(--text-label); }
.runtime-availability dl > div { min-width: 0; display: grid; align-content: start; gap: 6px; }
.runtime-availability dt { display: flex; align-items: center; gap: 6px; font-weight: var(--weight-medium); }
.runtime-availability dt svg { flex: none; }
.runtime-availability .available dt { color: var(--c-success); }
.runtime-availability dd { margin: 0; color: var(--console-text-secondary); overflow-wrap: anywhere; }
.provider-search { display: flex; align-items: center; gap: 8px; width: 220px; padding: 0 10px; color: var(--console-text-secondary); }
.provider-search input { width: 100%; min-width: 0; min-height: 34px; }
.connection-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(340px, 100%), 1fr)); gap: 4px 20px; }
.connection-row { display: flex; align-items: center; gap: 12px; min-width: 0; min-height: 72px; padding: 10px; border-radius: 8px; box-sizing: border-box; }
.connection-row { background: var(--console-neutral-soft); }
.connection-info { flex: 1; min-width: 0; } .connection-info h3 { font-size: var(--text-body); font-weight: var(--weight-semibold); overflow-wrap: anywhere; }
summary { cursor: pointer; font-size: var(--text-label); }
.mode-switch { display: inline-flex; align-self: start; gap: 4px; padding: 3px; border-radius: 8px; background: var(--console-neutral-soft); }
.mode-switch button { min-height: 40px; background: transparent; border-color: transparent; } .mode-switch button.selected { background: var(--console-card-bg); border-color: var(--console-border); }
label { display: grid; gap: 8px; font-size: var(--text-body); } input { min-height: 36px; box-sizing: border-box; }
.search-fields { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.publish-panel { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 8px 16px; margin-top: 20px; padding-block: 16px; border-top: var(--border-width) solid var(--console-border); }
.publish-panel > div:first-child { grid-column: 1; grid-row: 1; } .publish-panel h2 { margin-bottom: 5px; font-size: var(--text-body); font-weight: var(--weight-medium); } .publish-panel > details { grid-column: 1; grid-row: 2; color: var(--console-text-secondary); } .publish-panel > details label { margin-top: 10px; } .actions { display: flex; gap: 9px; } .publish-panel > .actions { grid-column: 2; grid-row: 1 / 3; }
.empty { padding: 24px; color: var(--console-text-secondary); text-align: center; }
.notice { border-radius: 8px; background: var(--console-neutral-soft); padding: 12px 16px; font-size: var(--text-label); }
.notice-success { color: var(--c-success); background: var(--c-success-bg); }
.error { border: 1px solid currentColor; border-radius: 8px; padding: 12px 16px; color: var(--c-danger); background: var(--c-danger-bg); font-size: var(--text-label); }
.release-row { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 14px 0; } .release-row > div { min-width: 0; }
@media (max-width: 760px) {
  .search-fields { grid-template-columns: minmax(0, 1fr); }
  .runtime-availability dl { grid-template-columns: minmax(0, 1fr); }
  .runtime-availability dl > div { grid-template-columns: 90px minmax(0, 1fr); gap: 8px; }
  .settings-tabs button { padding-inline: 10px; }
  .release-row { align-items: flex-start; flex-direction: column; }
  .provider-search { box-sizing: border-box; max-width: 100%; }
  .publish-panel { grid-template-columns: minmax(0, 1fr); }
  .publish-panel > .actions { grid-column: 1; grid-row: 3; }
}

.tab-content { display: grid; gap: 16px; min-width: 0; }
.settings-navigation { display: flex; align-items: center; justify-content: space-between; gap: 12px; border-bottom: var(--border-width) solid var(--console-border); }
.settings-tabs { border: 0; padding: 0; }
.settings-tabs button { border-radius: 6px 6px 0 0; font-size: var(--text-body); }
.text-button { background: transparent; border-color: transparent; color: var(--console-primary-ink); }
.service-heading { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; }
.service-heading { padding-bottom: 16px; }
.service-name { flex: 1; min-width: 100px; overflow-wrap: anywhere; }
.service-name p { margin-top: 4px; }
.service-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.service-name span { color: var(--c-warning); margin-right: 10px; font-size: var(--text-label); }
.model-table { border-collapse: collapse; table-layout: fixed; width: 100%; font-size: var(--text-body); }
.kind-col { width: 17%; } .state-col { width: 25%; } .action-col { width: 11rem; }
.model-table th { color: var(--console-text-secondary); font-weight: var(--weight-medium); background: var(--console-neutral-soft); }
.model-table th,.model-table td { padding: 10px 12px; text-align: left; overflow-wrap: anywhere; border-bottom: var(--border-width) solid var(--console-border); }
.model-table th:last-child { text-align: right; padding-right: 20px; }
.model-row td { padding-block: 7px; }
.model-row strong { font-weight: var(--weight-medium); }
.row-actions { display: flex; justify-content: flex-end; gap: 4px; }
.row-actions button { padding: 4px 8px; font-size: var(--text-label); }
.model-state { font-size: var(--text-label); }
.model-state small { display: block; }
.binding-list { min-width: 0; }
.binding-row {
  display: grid;
  grid-template-columns: minmax(120px, 22%) minmax(0, 1fr) 100px 72px;
  align-items: center;
  gap: 16px;
  padding: 6px 12px;
  border-bottom: var(--border-width) solid var(--console-border);
}
.binding-heading { background: var(--console-neutral-soft); color: var(--console-text-secondary); padding-block: 11px; }
.binding-heading span:last-child { text-align: center; }
.binding-model { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.edit-fields { padding: 0; gap: 18px; }
.edit-fields label, .edit-fields input { min-width: 0; }
.edit-actions { justify-content: flex-end; }
.search-summary { padding-top: 8px; }
.search-limits label:nth-child(3) { grid-column: 1 / -1; }
.search-connection { border-bottom: var(--border-width) solid var(--console-border); }
.runtime-availability dl { grid-template-columns: minmax(0,1fr); }
.runtime-availability dl > div { grid-template-columns: 100px minmax(0,1fr); padding-block: 10px; border-bottom: var(--border-width) solid var(--console-border); }
.publish-panel { margin-top: 0; padding: 16px 20px; border: var(--border-width) solid var(--console-border); border-radius: var(--console-card-radius); background: var(--console-card-bg); }
.sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
@media (max-width: 600px) {
  .service-panel { padding: 14px; }
  .service-actions { width: 100%; }
  .settings-navigation { align-items: start; flex-direction: column; gap: 4px; }
  .settings-tabs { width: 100%; } .settings-tabs button { flex: 1; padding-inline: 8px; }
  .binding-row { grid-template-columns: minmax(0,1fr) 90px; gap: 10px; }
  .binding-heading { display: none; }
  .binding-row .binding-model { grid-row: 2; }
  .binding-row button { grid-column: 2; grid-row: 1 / 3; }
  .binding-row span:not(.binding-model) { grid-column: 1; }
  .model-table,.model-table tbody { display: block; }
  .model-table thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  .model-row { display: flex; flex-wrap: wrap; align-items: center; gap: 5px 12px; padding: 8px 0; border-bottom: var(--border-width) solid var(--console-border); }
  .model-row td { padding: 0; border: 0; font-size: var(--text-label); }
  .model-row td:first-child { flex-basis: 100%; min-width: 0; }
  .model-row td:nth-child(2) { color: var(--console-text-secondary); }
  .model-row td:last-child { margin-left: auto; }
  .default-model-field { width: 100%; } .default-model-field :deep(.app-select) { width: 100%; }
  .settings-heading { flex-wrap: wrap; }
}
</style>
