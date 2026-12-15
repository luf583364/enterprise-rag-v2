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
import { catalogVersionLabel, connectionDisplayName, matchesCatalogModel, modelDisplayName } from "@/utils/modelDisplayName";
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
const currentBinding = computed(() => bindingFor(currentPurpose.value.id, selectedMode.value));
const detailPanel = ref<"availability" | "history" | "budget" | null>(null);
const budgetDraft = ref<PurposeBindingWriteV1>();
const budgetOriginal = ref("");
const drawerView = ref<"connection" | "models" | "model">("connection");
const editingModelId = ref<string>();
const addingSearch = ref(false);
const searchProviders = computed(() => providers.value.filter(provider => !modelProviders.value.includes(provider)));
function openBudget(purpose: ModelPurposeId) {
  selectedPurpose.value = purpose;
  const binding = bindingFor(purpose, selectedMode.value);
  if (!binding) return;
  budgetDraft.value = { ...binding };
  budgetOriginal.value = JSON.stringify(budgetDraft.value);
  detailPanel.value = "budget";
}
function applyBudget() {
  if (!canManage.value || busy.value || !budgetDraft.value) return;
  Object.assign(currentBinding.value!, budgetDraft.value, { max_output_tokens: budgetDraft.value.max_output_tokens || null });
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
const environmentNotice = computed(() => {
  if (!environment.value?.enabled || !environment.value.models.length) return "";
  const mode = environment.value.runtime_mode;
  const status = mode === "managed"
    ? "当前由发布配置管理模型，以下环境模型仅供核对。"
    : mode === "test" ? "测试环境不启用这些模型。"
    : "对话模型从环境配置读取，实际调用仍受权限和网络策略约束。";
  return `${status}环境配置变更后需重启服务，再重新加载此页；连接状态尚未测试。`;
});
const configurationStatus = computed(() => {
  if (environment.value?.enabled) {
    if (environment.value.runtime_mode === "managed") return "发布配置管理中";
    if (environment.value.runtime_mode === "test") return "测试环境";
    if (environment.value.models.length) return "环境配置已识别";
  }
  return state.value?.active_release_id ? "已有发布配置" : "草稿尚未发布";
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
const activeCapabilityNotice = computed(() => {
  if (!active.value) return "";
  return "模型配置已发布；知识库问答是否可用以当前运行状态为准。";
});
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
function catalogNotice(connection: ConnectionDraftV1) {
  const check = catalogChecks.value[connection.connection_id];
  const snapshot = check.snapshot;
  if (check.failed || (snapshot && snapshot.refresh_state !== "fresh")) return "模型目录检查失败，可在“管理模型”中重试。";
  if (!snapshot) return "正在检查云端模型目录…";
  const models = serviceModels(connection);
  const configured = new Set(models.map(({ model }) => model.model_id));
  const candidates = snapshot.entries.filter(item => item.account_listed && !configured.has(item.model_id));
  const suggestions = snapshot.entries.filter(item => item.source === "official" && !configured.has(item.model_id));
  const examples = candidates.slice(0, 3).map(item => modelDisplayName(item, connection.provider_key, item)).join("、");
  const notices = [];
  if (candidates.length) notices.push(`账号目录有 ${candidates.length} 个待添加模型（${examples}）。`);
  if (suggestions.length) notices.push(`官方文档另有 ${suggestions.length} 个候选，账号权限待核对。`);
  if (models.some(({ model, entry }) => entry?.account_listed && entry.model_version && entry.version_source !== "reference"
    && (model.recorded_version || entry.previous_version) && model.recorded_version !== entry.model_version))
    notices.push("检测到版本变化，建议重新测试后在管理模型中更新记录。");
  else if (models.some(({ model, entry }) => !model.recorded_version && entry?.account_listed && entry.model_version && entry.version_source !== "reference"))
    notices.push("已查到版本，可在「管理模型」中首次记录。");
  if (models.some(({ entry }) => entry?.previous_display_name && !entry.model_version))
    notices.push("同一模型 ID 的目录名称已变化，请核对。");
  if (snapshot.entries.some(item => item.documentation_unavailable)) notices.push("官方资料暂时无法核对，已读取账号目录。");
  return notices.join(" ") || "账号目录已核对。";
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
  await saveBindings("默认对话模型已保存，刷新后会保留；发布后新会话生效。");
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
  search.value = connection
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
  pendingBindings.value = true;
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
    if (isCurrent()) message.value = "新配置已发布；网络服务开放后，新会话将使用该版本。";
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
    <ConsolePageHeader crumb="平台配置 / 模型配置" title="模型配置" subtitle="管理模型服务，为不同任务分配合适的模型。">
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
      <section class="admission-bar" aria-label="当前账号检查结果">
        <span class="muted">当前账号</span>
        <span v-for="method in availability?.methods" :key="method.answer_method" class="admission-status">
          <component :is="method.available ? CircleCheck : CircleAlert" :size="15" :class="{ passed: method.available }" aria-hidden="true" />
          {{ { cloud: '云端问答', intranet: '内网问答', web_search: '联网搜索' }[method.answer_method] }} · {{ method.available ? '准入检查通过' : '未通过准入' }}
        </span>
        <span v-if="availabilityLoading" class="muted" role="status">{{ availability ? '更新中 · 当前为上次结果' : '正在检查准入…' }}</span>
        <span v-else-if="availabilityError" class="muted" role="status">{{ availability ? '刷新失败 · 当前为上次结果' : '准入状态读取失败' }}</span>
        <span v-else-if="!availability" class="muted" role="status">准入检查尚未开放</span>
        <button class="text-button" @click="detailPanel = 'availability'">查看详情</button>
      </section>
      <div class="settings-navigation">
        <nav class="settings-tabs" role="tablist" aria-label="模型配置" @keydown="moveSettingsTab">
          <button v-for="item in settingsTabs" :id="`model-tab-${item.id}`" :key="item.id" role="tab" :aria-selected="tab === item.id" :tabindex="tab === item.id ? 0 : -1" :aria-controls="`model-panel-${item.id}`" @click="tab = item.id">{{ item.label }}</button>
        </nav>
        <button class="text-button" @click="detailPanel = 'history'"><History :size="16" />变更记录</button>
      </div>
      <section v-if="tab === 'services'" id="model-panel-services" class="tab-content" role="tabpanel" aria-labelledby="model-tab-services">
        <section class="purpose-panel">
          <div><h2>默认对话模型</h2><p class="muted">选择后自动保存，发布后供新会话使用。专项任务可单独设置。</p></div>
          <div class="default-model-field">
            <AppSelect
              :model-value="bindingFor('answer', selectedMode)?.model_entry_id ?? ''"
              :options="modelOptions('chat', selectedMode)"
              :aria-label="`默认文字模型 ${modes.find(mode => mode.id === selectedMode)?.label}`"
              :disabled="!canManage || busy || loading || !draft.models.length"
              @update:model-value="saveDefaultModel(selectedMode, $event)"
            />
            <small>当前查看：{{ modes.find(mode => mode.id === selectedMode)?.label }}</small>
            <small role="status">{{ busy ? '正在处理…' : pendingBindings ? '有未保存的修改，请重试保存。' : hasPublishChanges ? '草稿已保存，待发布生效。' : '当前配置已发布。' }}</small>
            <button v-if="hasPublishChanges" :disabled="!canPublish || busy || loading" @click="publish">发布配置</button>
          </div>
        </section>

        <div class="service-toolbar"><p class="muted">{{ configurationStatus }} · {{ modelConnections.length }} 个服务</p><label v-if="modelConnections.length" class="provider-search field-shell"><SearchIcon :size="16" /><input v-model="providerSearch" aria-label="搜索模型服务" placeholder="搜索服务、模型 ID 或版本"></label></div>
        <p v-if="activeCapabilityNotice" class="muted" role="status">{{ activeCapabilityNotice }}</p>
        <p v-if="environmentError" class="error" role="alert">{{ environmentError }}请重新加载。</p>
        <p v-if="environmentNotice" class="muted" role="status">{{ environmentNotice }}</p>
        <div v-if="environment?.models.length" class="connection-grid">
          <article v-for="model in environment.models" :key="'environment-' + model.provider_key" class="connection-row environment-card">
            <ProviderIcon :provider-key="model.provider_key" :size="36" administration />
            <div class="connection-info">
              <h3>{{ model.provider_key === 'glm' ? '智谱 GLM' : 'Ollama' }}</h3>
              <p>来自环境配置 · 自动同步</p>
              <p>{{ model.role === 'primary' ? '对话主模型' : '对话备用模型' }} · {{ model.model_id }}</p>
              <p>{{ model.credential_configured ? '凭据已配置 · 未验证连通性' : '本地服务 · 未验证连通性' }}</p>
              <p>由部署环境维护；无需重复添加。</p>
            </div>
          </article>
        </div>

        <article v-for="connection in visibleConnections" :key="connection.connection_id" class="service-panel">
          <header class="service-heading">
            <ProviderIcon :provider-key="connection.provider_key" :logo-asset-id="connection.logo_asset_id" :size="36" administration />
            <div class="service-name"><h2>{{ connection.display_name }}</h2><p class="muted">{{ modelsOf(connection).length }} 个模型 · {{ statusOf(connection) }}</p></div>
            <div class="service-actions">
              <button :disabled="!canManage || busy" @click="openConnection(connection)">连接设置</button>
              <button :disabled="!canManage || busy" @click="openConnection(connection, undefined, 'models')">管理模型</button>
              <button v-if="active?.connections.some(item => item.connection_id === connection.connection_id)" :disabled="!canPublish || busy" @click="toggleConnection(connection)">{{ state.disabled_connection_ids.includes(connection.connection_id) ? '恢复' : '停用' }}</button>
            </div>
          </header>
          <p v-if="catalogChecks[connection.connection_id]?.revision === connection.revision && !state?.disabled_connection_ids.includes(connection.connection_id)" class="muted" role="status">{{ catalogNotice(connection) }}</p>
          <table class="model-table">
            <caption class="sr-only">{{ connection.display_name }}的模型</caption><colgroup><col class="name-col"><col class="kind-col"><col class="state-col"><col class="action-col"></colgroup>
            <thead><tr><th>模型名称</th><th>模型类型</th><th>配置状态</th><th>操作</th></tr></thead>
            <tbody>
              <tr v-for="{ model, entry, name } in serviceModels(connection)" :key="model.model_entry_id">
                <td>
                  <strong>{{ name }}</strong>
                  <small class="muted">模型 ID · {{ model.model_id }}</small>
                  <small v-if="model.recorded_version" class="muted">已记录 · {{ model.recorded_version }}</small>
                  <template v-if="entry">
                    <small v-if="entry.model_version" class="catalog-version">{{ catalogVersionLabel(entry) }}</small>
                    <small v-else class="muted">目录名称 · {{ entry.display_name }}（未单列版本）</small>
                    <small v-if="entry.previous_version && !model.recorded_version">上次版本 · {{ entry.previous_version }}</small>
                    <small v-else-if="entry.previous_display_name && !entry.model_version">上次目录名称 · {{ entry.previous_display_name }}</small>
                    <small v-if="entry.source === 'official'">仅官方文档列出，账号未确认</small>
                    <small class="muted">
                      {{ entry.version_source === 'deepseek_official' ? 'DeepSeek 官方规格表' : entry.source === 'official' ? '官方文档' : '账号目录' }}
                      {{ entry.last_seen_at ? ' · 核对于 ' + new Date(entry.last_seen_at).toLocaleString('zh-CN', { hour12: false }) : '' }}
                    </small>
                    <a v-if="connection.provider_key === 'deepseek'" href="https://api-docs.deepseek.com/zh-cn/updates/" target="_blank" rel="noopener noreferrer">查看更新内容</a>
                    <a v-else-if="connection.provider_key === 'glm'" href="https://docs.bigmodel.cn/cn/guide/start/model-overview" target="_blank" rel="noopener noreferrer">查看官方模型概览</a>
                  </template>
                </td>
                <td>{{ kindLabels[model.model_kind] }}</td><td><span class="model-state">{{ modelStatus(model) }}</span></td>
                <td><div class="row-actions">
                  <button :disabled="!canManage || busy" :aria-label="`编辑 ${name}`" @click="openConnection(connection, undefined, 'model', model.model_entry_id)">编辑</button>
                  <button v-if="entry?.account_listed" :disabled="!canManage || busy" title="调用此模型进行连接测试，可能产生 API 费用" @click="retestModel(connection, model)">重新测试</button>
                </div></td>
              </tr><tr v-if="!modelsOf(connection).length"><td colspan="4" class="muted">尚未添加模型。点击“管理模型”选择目录候选或手动添加。</td></tr>
            </tbody>
          </table>
        </article>
        <p v-if="!visibleConnections.length" class="empty service-panel" role="status">{{ providerSearch ? '没有匹配的服务，请更换关键词。' : '还没有配置模型服务。点击“添加模型服务”开始。' }}</p>
      </section>
      <section v-if="tab === 'bindings'" id="model-panel-bindings" class="service-panel tab-content" role="tabpanel" aria-labelledby="model-tab-bindings">
        <header class="settings-heading"><div><h2>用途分配</h2><p class="muted">分析规划需独立分配；向量化、文字识别和重排使用专用模型。</p></div></header>
        <div class="mode-switch" role="group" aria-label="配置场景"><button v-for="mode in modes" :key="mode.id" :aria-pressed="selectedMode === mode.id" :class="{ selected: selectedMode === mode.id }" @click="selectedMode = mode.id">{{ mode.label }}</button></div>
        <p class="muted">当前配置：{{ modes.find(mode => mode.id === selectedMode)?.label }}。切换仅查看配置，不改变聊天模式；修改保存为草稿，发布后生效。</p>
        <div class="binding-list">
          <div v-for="purpose in purposes" :key="`${purpose.id}-${selectedMode}`" class="binding-row">
            <label :id="`purpose-${purpose.id}`">{{ purpose.label }}</label>
            <AppSelect :model-value="bindingFor(purpose.id, selectedMode)?.model_entry_id ?? ''" :options="modelOptions(purpose.kind, selectedMode)" :aria-label="`${purpose.label} ${modes.find(mode => mode.id === selectedMode)?.label}`" :disabled="!canManage || busy" @update:model-value="assign(purpose.id, selectedMode, $event)" />
            <button :disabled="!bindingFor(purpose.id, selectedMode) || busy" :aria-label="`${purpose.label}调用参数`" @click="openBudget(purpose.id)">调用参数</button>
          </div>
        </div>
        <p v-if="embeddingAssignmentChanged" class="muted">向量化分配已更改。继续使用现有知识库向量模型时，可恢复已发布的分配；启用新的向量空间需先构建兼容索引。</p>
        <div class="actions"><button :disabled="!canManage || !pendingBindings || busy" @click="saveBindings()">保存用途分配</button>
          <button v-if="embeddingAssignmentChanged" :disabled="!canManage || busy" @click="restorePublishedEmbeddings">恢复已发布的向量化分配</button>
        </div>
      </section>
      <section v-if="tab === 'search'" id="model-panel-search" class="service-panel tab-content" role="tabpanel" aria-labelledby="model-tab-search">
        <header class="settings-heading"><div><h2>搜索服务</h2><p class="muted">独立连接和凭据，仅发送获准的搜索关键词。</p></div><button :disabled="!canManage || busy || !searchProviders.length" @click="openConnection(undefined, undefined, 'connection', undefined, true)"><Plus :size="16" />添加搜索服务</button></header>
        <p v-if="!searchConnections.length" class="muted">尚未配置搜索连接。</p>
        <article v-for="connection in searchConnections" :key="connection.connection_id" class="service-heading search-connection">
          <ProviderIcon :provider-key="connection.provider_key" :size="32" administration />
          <div class="service-name">
            <h3>{{ connectionDisplayName(connection, providers) }}</h3>
            <p class="muted">{{ statusOf(connection) }} · {{ active?.search_service?.connection_id === connection.connection_id ? '当前搜索连接' : '尚未设为当前搜索连接' }}</p>
            <p role="status" :class="searchTests[connection.connection_id]?.failed ? 'error' : 'muted'">{{ searchTests[connection.connection_id]?.text ?? '本次尚未测试连接' }}</p>
          </div>
          <button :disabled="!canManage || busy || state.disabled_connection_ids.includes(connection.connection_id)" @click="testSearchConnection(connection)">测试连接</button>
          <button :disabled="!canManage || busy" @click="openConnection(connection)">连接设置</button>
          <button v-if="active?.connections.some(item => item.connection_id === connection.connection_id)" :disabled="!canPublish || busy" @click="toggleConnection(connection)">{{ state.disabled_connection_ids.includes(connection.connection_id) ? '恢复' : '停用' }}</button>
        </article>
        <p v-if="searchConnections.length" class="muted">测试仅发送固定公开关键词，不保存或发布配置。</p>
        <label>搜索连接<AppSelect
          :model-value="search?.connection_id ?? ''"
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
        <div v-if="search" class="search-fields">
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
            v-model.number="search[field.key]"
            type="number"
            min="1"
            :max="field.max"
            :disabled="!canManage || busy"
            @input="pendingBindings = true"
          ></label>
        </div>
        <button :disabled="!canManage || !pendingBindings || busy" @click="saveBindings()">
          保存搜索配置
        </button>
      </section>
      <section v-if="draft.connections.length && hasPublishChanges" class="publish-panel">
        <div>
          <h2>有待启用的修改</h2>
          <p class="muted">
            {{ pendingBindings
              ? "有未保存的修改。"
              : !bindings.length
                ? "尚未选择默认模型，点击后可查看需要补齐的配置。"
                : "连接已保存在草稿中。发布后生效，保存与测试不会影响当前服务。" }}
          </p>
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
    @catalog-refreshed="acceptCatalog"
    :can-activate="canActivateConnection && !addingSearch" :activation-hint="activationHint"
    :has-default-model="Boolean(editing && bindingFor('answer', editingMode))"
    :default-modes="bindings.filter(binding => binding.purpose_id === 'answer').map(binding => binding.network_mode)"
    :default-model-id="modelsForEdit.find(model => model.model_entry_id === bindingFor('answer', editingMode)?.model_entry_id)?.model_id"
    :saving="busy" :error="error" @close="drawerOpen = false" @save="saveConnection" @refresh-destinations="reloadDestinations"
  />

  <ModelSettingsPanel v-if="detailPanel && canRead && draft && state" :title="detailPanel === 'availability' ? '当前账号问答准入' : detailPanel === 'history' ? '变更记录' : `${currentPurpose.label} · 调用参数`" :busy="busy" :dirty="detailPanel === 'budget' && JSON.stringify(budgetDraft) !== budgetOriginal" @close="detailPanel = null">
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <section v-if="detailPanel === 'availability'" class="runtime-availability settings-panel">
      <header class="settings-heading">
        <h2>当前账号问答准入</h2>
        <ConsoleRefreshButton :disabled="availabilityLoading || busy" :loading="availabilityLoading" label="刷新状态" @refresh="refreshAvailability" />
      </header>
      <p class="muted">准入检查不调用模型；模型连通、资料许可与版本仍在实际请求时核验。</p>
      <p v-if="availabilityLoading" class="muted" role="status">{{ availability ? '正在更新，以下为上次检查结果。' : '正在读取当前状态…' }}</p>
      <p v-else-if="availabilityError" class="muted" role="status">{{ availabilityError }}{{ availability ? '以下为上次检查结果。' : '' }}</p>
      <p v-else-if="availability === null" class="muted" role="status">回答方式配置尚未开放，不代表模型已可调用。</p>
      <dl v-if="availability" :aria-busy="availabilityLoading">
        <div v-for="method in availability.methods" :key="method.answer_method" :class="{ available: method.available }">
          <dt><component :is="method.available ? CircleCheck : CircleAlert" :size="16" aria-hidden="true" />{{ { cloud: '云端问答', intranet: '内网问答', web_search: '联网搜索' }[method.answer_method] }}</dt>
          <dd>{{ method.available ? '准入检查通过' : networkReason(method.reason_code) }}</dd>
        </div>
      </dl>
    </section>
    <section v-else-if="detailPanel === 'history'" class="settings-panel">
      <header>
        <h2>变更记录</h2>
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
    <form v-else-if="budgetDraft" id="binding-budget" class="settings-panel" @submit.prevent="applyBudget">
      <p class="muted">{{ modes.find(mode => mode.id === selectedMode)?.label }} · {{ currentPurpose.label }}</p>
      <label>超时（秒）<input v-model.number="budgetDraft.timeout_seconds" aria-label="超时（秒）" required type="number" min="1" max="300" :disabled="!canManage || busy"></label>
      <label>输出上限（Token）<input v-model.number="budgetDraft.max_output_tokens" aria-label="输出上限（Token）" type="number" min="1" placeholder="使用默认上限" :disabled="!canManage || busy"></label>
      <p class="muted">应用到当前表单，保存草稿并发布后生效。</p>
    </form>
    <template v-if="detailPanel === 'budget'" #footer="{ close }"><div class="actions"><button @click="close">取消</button><button class="primary" type="submit" form="binding-budget" :disabled="!canManage || busy">应用修改</button></div></template>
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
.purpose-panel p { margin-top: 4px; } .default-model-field { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; max-width: 100%; } .default-model-field :deep(.app-select) { width: 300px; max-width: 100%; } .default-model-field small { white-space: nowrap; }
.model-page :deep(.app-select__trigger) { font-size: var(--text-body); font-weight: var(--weight-regular); line-height: var(--leading-ui); }
.default-model-field :deep(.app-select__trigger) { box-shadow: none; } /* taste-skill-ignore: removes the inherited control shadow */
.settings-tabs { display: flex; flex-wrap: wrap; gap: 4px; padding-bottom: 8px; border-bottom: var(--border-width) solid var(--console-border); }
.settings-tabs button { min-height: 44px; border-color: transparent; background: transparent; font-size: var(--text-label); }
.settings-tabs button[aria-selected="true"] { color: var(--console-primary-ink); background: var(--console-primary-soft); font-weight: var(--weight-semibold); }
.settings-panel { min-width: 0; display: grid; gap: 14px; padding-top: 20px; }
.settings-panel header p { margin-top: 6px; }
.settings-heading { display: flex; align-items: center; justify-content: space-between; gap: 16px; }
.settings-heading button { min-width: 100px; font-size: var(--text-label); }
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
.admission-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 20px; padding: 12px 16px; border: var(--border-width) solid var(--console-border); border-radius: 10px; background: var(--console-card-bg); font-size: var(--text-label); }
.admission-status { display: inline-flex; align-items: center; gap: 6px; }
.passed { color: var(--c-success); }
.admission-bar .text-button { margin-left: auto; }
.settings-navigation { display: flex; align-items: center; justify-content: space-between; gap: 12px; border-bottom: var(--border-width) solid var(--console-border); }
.settings-tabs { border: 0; padding: 0; }
.settings-tabs button { border-radius: 6px 6px 0 0; font-size: var(--text-body); }
.text-button { background: transparent; border-color: transparent; color: var(--console-primary-ink); }
.service-toolbar,.service-heading { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; }
.service-toolbar { justify-content: space-between; }
.service-heading { padding-bottom: 16px; }
.service-name { flex: 1; min-width: 100px; overflow-wrap: anywhere; }
.service-name p { margin-top: 4px; }
.service-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.model-table { border-collapse: collapse; table-layout: fixed; width: 100%; font-size: var(--text-body); }
.name-col { width: 40%; } .kind-col { width: 16%; } .state-col { width: 30%; } .action-col { width: 14%; }
.model-table th { color: var(--console-text-secondary); font-weight: var(--weight-medium); background: var(--console-neutral-soft); }
.model-table th,.model-table td { padding: 12px; text-align: left; overflow-wrap: anywhere; border-bottom: var(--border-width) solid var(--console-border); }
.model-table td:last-child,.model-table th:last-child { text-align: right; }
.model-table strong { font-weight: var(--weight-medium); }
.model-table small { display: block; margin-top: 4px; }
.model-table a { display: inline-block; margin-top: 6px; color: var(--c-brand-link); font-size: var(--text-label); }
.catalog-version { font-weight: var(--weight-semibold); }
.row-actions { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: 6px; }
.model-state { font-size: var(--text-label); }
.binding-list { min-width: 0; }
.binding-row { display: grid; grid-template-columns: 150px minmax(0,1fr) 100px; align-items: center; gap: 16px; padding: 14px 0; border-bottom: var(--border-width) solid var(--console-border); }
.binding-row :deep(.app-select) { min-width: 0; }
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
  .binding-row label { grid-column: 1 / -1; }
  .model-table th,.model-table td { padding: 10px 4px; font-size: var(--text-label); }
  .name-col { width: 35%; } .kind-col { width: 17%; } .state-col { width: 27%; } .action-col { width: 21%; }
  .model-table button { padding: 6px 8px; font-size: var(--text-label); }
  .default-model-field { width: 100%; } .default-model-field :deep(.app-select) { width: 100%; }
  .settings-heading { flex-wrap: wrap; }
}
</style>
