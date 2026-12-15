<script setup lang="ts">
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import { computed, nextTick, onScopeDispose, onMounted, ref, watch } from "vue";
import { Plus, Check, ArrowLeft } from "@lucide/vue";
import ModelSettingsPanel from "./ModelSettingsPanel.vue";
import ModelFields from "./ModelFields.vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import { catalogVersionLabel, matchesCatalogModel, modelDisplayName } from "@/utils/modelDisplayName";
import { modelAccessApi, type ConnectionProbe, type ModelDestination } from "@/api/modelAccess";
import type { CatalogSnapshotV1, ConnectionDraftV1, ModelEntryV1, ModelAccessDraftWriteV1, ProviderDescriptorV1 } from "@shared/modelAccess";


type ConnectionWrite = ModelAccessDraftWriteV1["connections"][number];
type ModelWrite = ConnectionWrite["models"][number];
const props = defineProps<{
  initialProviderKey?: string;
  initialView?: "connection" | "models" | "model";
  initialModelId?: string;
  initialFilter?: string;
  openingCatalog?: Promise<CatalogSnapshotV1>;
  connection?: ConnectionDraftV1;
  existingConnections?: ConnectionDraftV1[];
  models: ModelEntryV1[];
  providers: ProviderDescriptorV1[];
  destinations: ModelDestination[];
  saving: boolean;
  error: string;
  canActivate?: boolean;
  activationHint?: string;
  defaultModelId?: string;
  hasDefaultModel?: boolean;
  defaultModes?: string[];
}>();
const emit = defineEmits<{ close: []; "refresh-destinations": []; "catalog-refreshed": [connection: ConnectionDraftV1, snapshot: CatalogSnapshotV1]; save: [value: ConnectionWrite, testedModels: (string | null)[], activation?: { defaultModelId: string }] }>();
const drawer = ref<HTMLElement>();
const step = ref<"connection" | "models">(props.initialView === "models" || props.initialView === "model" ? "models" : "connection");
const feedback = ref<HTMLElement>();
const initialProvider = props.providers.find(item => item.provider_key === (props.connection?.provider_key ?? props.initialProviderKey));
const value = ref<ConnectionWrite>({
  ...(props.connection ? { connection_id: props.connection.connection_id } : {}),
  input: {
    display_name: props.connection?.display_name || initialProvider?.display_name || "",
    provider_key: props.connection?.provider_key ?? initialProvider?.provider_key ?? "",
    adapter_id: props.connection?.adapter_id ?? (initialProvider?.adapter_ids.length === 1 ? initialProvider.adapter_ids[0] : ""),
    service_kind: props.connection?.service_kind ?? "model",
    base_url: props.connection?.base_url ?? "",
    destination_id: props.connection?.destination_id ?? "",
    destination_revision: props.connection?.destination_revision ?? 1,
    logo_asset_id: props.connection?.logo_asset_id ?? null,
  },
  credential: props.connection ? { action: "retain" } : { action: "remove" },
  models: props.models.map(model => ({
    model_entry_id: model.model_entry_id, model_id: model.model_id, display_name: model.display_name,
    recorded_version: model.recorded_version,
    model_kind: model.model_kind, capabilities: { ...model.capabilities },
    reasoning_effort: model.reasoning_effort ?? null,
    metadata_provenance: { source: model.metadata_provenance.source, source_ref: model.metadata_provenance.source_ref ?? null },
  })),
});
const key = ref("");
const credentialAction = ref<"retain" | "replace" | "remove">(props.connection ? "retain" : "replace");
const catalog = ref<CatalogSnapshotV1>();
const filter = ref(props.initialFilter ?? "");
const busy = ref(false);
const localError = ref("");
const message = ref("");
const defaultModel = ref(props.defaultModelId ?? "");
let catalogRequest = 0;
let catalogContext = 0;
let lastAutomaticContext = -1;
let disposed = false;
const provider = computed(() => props.providers.find(item => item.provider_key === value.value.input.provider_key));
const supportsCatalog = computed(() => provider.value && provider.value.catalog_discovery !== "unsupported" && value.value.input.adapter_id !== "jina_rerank");
// Presentation hints only: an official origin never adds a server-approved destination.
const officialOrigins: Record<string, string> = {
  "https://api.deepseek.com": "deepseek", "https://open.bigmodel.cn": "glm",
  "https://api.moonshot.cn": "moonshot",
  "https://dashscope.aliyuncs.com": "qwen",
  "https://ark.cn-beijing.volces.com": "doubao",
  "https://api.minimax.cn": "minimax",
  "https://api.siliconflow.cn": "siliconflow",
  "https://generativelanguage.googleapis.com": "gemini",
  "https://openrouter.ai": "openrouter", "https://api.jina.ai": "jina",
  "https://api.openai.com": "openai", "https://www.bing.com": "bing",
  "https://www.so.com": "so", "https://api.search.brave.com": "brave",
};
function destinationProviders(item: ModelDestination): string[] {
  const bindings = [...(props.existingConnections ?? []), ...(props.connection ? [props.connection] : [])]
    .filter(connection => connection.destination_id === item.destination_id && connection.destination_revision === item.destination_revision && connection.base_url === item.base_url);
  if (bindings.length) return bindings.map(connection => connection.provider_key);
  try { const key = officialOrigins[new URL(item.base_url).origin]; return key ? [key] : []; }
  catch { return []; }
}
const availableDestinations = computed(() => props.destinations.filter(item => {
  if (!provider.value) return false;
  const keys = destinationProviders(item);
  if (!keys.length) return true; // Unrecognized approved proxies remain explicit manual choices.
  return keys.includes(provider.value.provider_key) ||
    (provider.value.provider_key === "custom" && keys.some(key => !["bing", "so", "brave"].includes(key)));
}));
const destination = computed(() => availableDestinations.value.find(item => item.destination_id === value.value.input.destination_id && item.destination_revision === value.value.input.destination_revision));
const destinationHint = computed(() => !availableDestinations.value.length
  ? `尚未登记 ${provider.value?.display_name ?? "此服务"} 的可用接收地址。请由部署管理员登记后重新读取地址。`
  : "请选择该供应商的服务地址；使用代理时请确认代理支持此供应商。未选择地址前不会发送 API Key。");
const freshModels = computed(() => new Map((catalog.value?.refresh_state === "fresh" ? catalog.value.entries : [])
  .map(entry => [entry.model_id, entry])));
function visibleName(model: ModelWrite) {
  if (!model.display_name || !model.model_entry_id) return model.display_name;
  const original = props.models.find(item => item.model_entry_id === model.model_entry_id);
  if (model.display_name !== original?.display_name) return model.display_name;
  return modelDisplayName(model, value.value.input.provider_key, freshModels.value.get(model.model_id));
}
const candidates = computed(() => (catalog.value?.entries ?? [])
  .filter(item => matchesCatalogModel(item, filter.value))
  .map(item => ({ ...item, display_name: modelDisplayName(item, value.value.input.provider_key, freshModels.value.get(item.model_id)) })));
const availableVersions = computed(() => {
  const versions = new Map<string, string>();
  if (!props.connection || credentialAction.value !== "retain" || catalog.value?.refresh_state !== "fresh") return versions;
  for (const entry of catalog.value.entries) {
    if (entry.account_listed && entry.model_version && (entry.version_source === "account" || entry.version_source === "deepseek_official"))
      versions.set(entry.model_id, entry.model_version);
  }
  return versions;
});
function catalogModelName(modelId: string): string {
  const id = modelId.trim();
  const model = catalog.value?.entries.find(item => item.model_id === id) ?? { model_id: id };
  return modelDisplayName(model, value.value.input.provider_key, freshModels.value.get(id));
}
watch(catalog, (current, previous) => {
  if (!current) return;
  for (const model of value.value.models) {
    const prior = previous?.entries.find(item => item.model_id === model.model_id);
    const wasCatalogName = prior && model.display_name === modelDisplayName(prior, value.value.input.provider_key, previous?.refresh_state === "fresh" ? prior : undefined);
    if (!model.model_entry_id && (!model.display_name.trim() || model.display_name === model.model_id || wasCatalogName)) {
      model.display_name = catalogModelName(model.model_id);
    }
    applyCatalogDefaults(model);
  }
});

function defaultsFor(model: ModelWrite) {
  if (!catalog.value || ["stale", "failed"].includes(catalog.value.refresh_state)) return undefined;
  return catalog.value.entries.find(item => item.model_id === model.model_id.trim() && item.metadata);
}
function applyCatalogDefaults(model: ModelWrite, replace = false) {
  const candidate = defaultsFor(model);
  if (!candidate || (!replace && Object.values(model.capabilities).some(value => value != null))) return;
  if (!replace && model.model_entry_id && candidate.model_kind && model.model_kind !== candidate.model_kind) return;
  model.capabilities = { ...candidate.metadata };
  if (candidate.model_kind) model.model_kind = candidate.model_kind;
  model.metadata_provenance = { source: "admin_confirmed", source_ref: candidate.metadata_source_ref || `catalog:${catalog.value!.catalog_version}/${model.model_id}` };
}
const selectedCount = computed(() => value.value.models.filter(model => model.model_id.trim()).length);
const hasExistingDefault = computed(() => props.defaultModes ? props.defaultModes.includes(destination.value?.network_mode ?? "") : props.hasDefaultModel);
const defaultOptions = computed(() => [
  { value: "", label: hasExistingDefault.value ? "保持当前默认模型" : "请选择默认对话模型" },
  ...value.value.models.filter(model => model.model_kind === "chat" && model.model_id.trim()).map(model => ({ value: model.model_id, label: visibleName(model).trim() || catalogModelName(model.model_id) })),
]);
const showConnectionOptions = ref(Boolean(props.connection));
const needsConnectionOptions = computed(() => Boolean(provider.value) && (showConnectionOptions.value || !destination.value || !value.value.input.adapter_id || provider.value?.provider_key === "custom"));
const supportsNoKey = computed(() => ["ollama", "bing_browser", "so_browser"].includes(value.value.input.adapter_id));
const kindOptions = [{ value: "chat", label: "对话" }, { value: "embedding", label: "向量化" }, { value: "rerank", label: "重排" }, { value: "ocr", label: "文字识别" }];
const readOnlyCredential = computed(() => props.connection?.credential_source === "env_compat");
const canDiscover = computed(() => Boolean(
  provider.value && supportsCatalog.value &&
  value.value.input.service_kind === "model" && value.value.input.adapter_id &&
  destination.value && value.value.input.base_url &&
  (credentialAction.value === "replace" ? key.value.trim() :
    credentialAction.value === "retain" ? props.connection?.credential_configured &&
      props.connection.provider_key === value.value.input.provider_key &&
      props.connection.destination_id === value.value.input.destination_id &&
      props.connection.destination_revision === value.value.input.destination_revision &&
      props.connection.base_url === value.value.input.base_url :
    provider.value.catalog_discovery === "public")
));
watch(() => [value.value.input.provider_key, value.value.input.adapter_id, value.value.input.destination_id, value.value.input.destination_revision, value.value.input.base_url, credentialAction.value, key.value], () => {
  // A response for a previous key or destination must never become the current account catalogue.
  catalogRequest += 1;
  catalogContext += 1;
  catalog.value = undefined;
}, { flush: "sync" });
watch(() => [value.value.input.destination_id, value.value.input.destination_revision, value.value.input.base_url], () => {
  const saved = props.connection;
  if (saved && (saved.destination_id !== value.value.input.destination_id || saved.destination_revision !== value.value.input.destination_revision || saved.base_url !== value.value.input.base_url)) { credentialAction.value = readOnlyCredential.value ? "retain" : "replace"; key.value = ""; }
});
watch(availableDestinations, items => {
  if (props.connection) return;
  if (!destination.value) Object.assign(value.value.input, { destination_id: "", destination_revision: 1, base_url: "" });
  const matches = items.filter(item => destinationProviders(item).includes(value.value.input.provider_key));
  if (!value.value.input.destination_id && matches.length === 1) chooseDestination(matches[0].destination_id);
}, { immediate: true, flush: "sync" });
watch(() => value.value.input.adapter_id, adapter => {
  value.value.input.service_kind = isSearchAdapter(adapter) ? "search" : "model";
  if (!props.connection && ["ollama", "bing_browser", "so_browser"].includes(adapter)) credentialAction.value = "remove";
  if (value.value.input.service_kind === "model" && !value.value.models.length) addModel();
  for (const model of value.value.models) if (!model.model_id && !model.model_entry_id) model.model_kind = adapter === "jina_rerank" ? "rerank" : "chat";
}, { immediate: true, flush: "sync" });

onMounted(async () => {
  await nextTick();
  drawer.value?.focus();
  if (!value.value.input.provider_key || step.value !== "models") return;
  if (props.openingCatalog) {
    lastAutomaticContext = catalogContext;
    const request = ++catalogRequest;
    try {
      const result = await props.openingCatalog;
      if (!disposed && request === catalogRequest) catalog.value = result;
    } catch {
      if (!disposed && request === catalogRequest) {
        localError.value = "账号目录检查失败，可重新获取。";
        await loadCatalog(true);
      }
    }
  } else { await loadCatalog(); await autoDiscover(); }
});
onScopeDispose(() => { disposed = true; catalogRequest += 1; key.value = ""; });
watch(() => [props.error, localError.value, props.saving], async () => {
  if ((props.error || localError.value) && !props.saving) { await nextTick(); feedback.value?.focus(); }
});

function close() {
  key.value = "";
  emit("close");
}

function validateConnection() {
  if (!value.value.input.provider_key) throw new Error("请选择供应商。");
  if (!destination.value) throw new Error(destinationHint.value);
  if (!value.value.input.adapter_id) throw new Error("请选择接入协议。");
  if (!value.value.input.base_url.trim()) throw new Error("请填写服务地址。");
  credential();
}
async function changeStep(target: "connection" | "models") {
  if (busy.value || props.saving) return;
  if (target === "models") {
    try { validateConnection(); }
    catch (error) { localError.value = error instanceof Error ? error.message : "请检查连接信息。"; return; }
  }
  step.value = target;
  localError.value = "";
  await nextTick();
  drawer.value?.querySelector<HTMLElement>("[data-step-title]")?.focus();
  if (target === "models" && value.value.input.service_kind === "model") await autoDiscover();
}
function chooseDestination(id: string | number) {
  const item = availableDestinations.value.find(entry => entry.destination_id === id);
  if (!item) return;
  Object.assign(value.value.input, { destination_id: item.destination_id, destination_revision: item.destination_revision, base_url: item.base_url });
  message.value = "";
}
async function chooseProvider(id: string | number) {
  const useProviderName = !value.value.input.display_name.trim() || value.value.input.display_name === provider.value?.display_name;
  if (value.value.input.provider_key !== String(id)) {
    key.value = "";
    credentialAction.value = props.connection?.provider_key === String(id) ? "retain" : "replace";
    if (!props.connection) Object.assign(value.value.input, { destination_id: "", destination_revision: 1, base_url: "" });
  }
  value.value.input.provider_key = String(id);
  if (useProviderName) value.value.input.display_name = provider.value?.display_name ?? "";
  const adapters = provider.value?.adapter_ids ?? [];
  value.value.input.adapter_id = adapters.length === 1 ? adapters[0] : "";
  value.value.input.service_kind = isSearchAdapter(value.value.input.adapter_id) ? "search" : "model";
  catalog.value = undefined;
  localError.value = "";
  message.value = "";
  await loadCatalog();
  if (step.value === "models") await autoDiscover();
}

function isSearchAdapter(adapter: string): boolean {
  return adapter === "brave_search" || adapter === "bing_browser" || adapter === "so_browser";
}
async function loadCatalog(failedRefresh = false) {
  const request = ++catalogRequest;
  const providerKey = value.value.input.provider_key;
  const connectionId = props.connection?.provider_key === providerKey ? props.connection.connection_id : undefined;
  try {
    const result = await modelAccessApi.catalog(providerKey, connectionId);
    if (!disposed && request === catalogRequest && providerKey === value.value.input.provider_key)
      catalog.value = failedRefresh ? { ...result, refresh_state: "stale" } : result;
  } catch {
    if (!disposed && request === catalogRequest) localError.value = "模型目录读取失败，仍可手动输入模型。";
  }
}
function credential(): ConnectionWrite["credential"] {
  if (readOnlyCredential.value && credentialAction.value !== "retain") throw new Error("环境凭据只读，请由部署管理员修改。");
  if (credentialAction.value === "retain" && props.connection && (props.connection.destination_id !== value.value.input.destination_id || props.connection.destination_revision !== value.value.input.destination_revision || props.connection.base_url !== value.value.input.base_url)) throw new Error("接收方或地址已改变，不能沿用原密钥。");
  if (credentialAction.value === "replace") {
    if (!key.value.trim()) throw new Error("请填写新密钥；不需要密钥的服务请选择无需密钥。");
    return { action: "replace", value: key.value };
  }
  if (credentialAction.value === "remove" && !supportsNoKey.value) throw new Error("此服务需要 API Key。");
  return { action: credentialAction.value };
}
function probe(): ConnectionProbe {
  if (credentialAction.value === "retain") {
    const saved = props.connection;
    if (!saved) throw new Error("请填写连接密钥。");
    if (saved.destination_id !== value.value.input.destination_id || saved.destination_revision !== value.value.input.destination_revision) throw new Error("接收方已改变，请重新输入密钥。");
    return { connection_input: value.value.input, credential: { action: "retain" }, credential_connection_id: saved.connection_id };
  }
  const secret = credential();
  if (secret.action === "retain") throw new Error("请填写连接密钥。");
  return { connection_input: value.value.input, credential: secret };
}
async function run(action: () => Promise<void>) {
  busy.value = true; localError.value = ""; message.value = "";
  try { await action(); }
  catch (error) { localError.value = error instanceof Error ? error.message : "操作失败，请重试。"; }
  finally { busy.value = false; }
}
async function refreshCatalog() {
  const request = ++catalogRequest;
  const providerKey = value.value.input.provider_key;
  await run(async () => {
    try {
      validateConnection();
      const saved = props.connection, input = value.value.input;
      const sameConnection = saved && credentialAction.value === "retain" &&
        (["provider_key", "adapter_id", "base_url", "destination_id", "destination_revision"] as const).every(key => saved[key] === input[key]);
      const result = await modelAccessApi.refreshCatalog(sameConnection
        ? { connection_id: saved.connection_id, connection_revision: saved.revision } : probe());
      if (!disposed && request === catalogRequest && providerKey === value.value.input.provider_key) {
        catalog.value = result;
        if (sameConnection) emit("catalog-refreshed", saved, result);
      }
    } catch (error) {
      if (disposed || request !== catalogRequest) return;
      if (catalog.value) {
        catalog.value = { ...catalog.value, refresh_state: "stale" };
        if (props.connection && credentialAction.value === "retain" && !catalogContext)
          emit("catalog-refreshed", props.connection, catalog.value);
      }
      throw error;
    }
  });
}
async function autoDiscover() {
  if (disposed || busy.value || props.saving || !value.value.input.provider_key) return;
  if (!supportsCatalog.value) {
    if (!catalog.value) await loadCatalog();
    return;
  }
  if (!canDiscover.value || lastAutomaticContext === catalogContext) return;
  lastAutomaticContext = catalogContext;
  await refreshCatalog();
}
function addModel(modelId = "", displayName = "") {
  if (modelId && value.value.models.some(model => model.model_id === modelId)) return;
  const model: ModelWrite = { model_id: modelId, display_name: displayName.trim() || catalogModelName(modelId), model_kind: value.value.input.adapter_id === "jina_rerank" ? "rerank" : "chat", capabilities: {}, metadata_provenance: { source: "admin_confirmed" } };
  applyCatalogDefaults(model);
  const empty = modelId ? value.value.models.findIndex(item => !item.model_id && !item.model_entry_id) : -1;
  if (empty >= 0) value.value.models.splice(empty, 1, model);
  else value.value.models.push(model);
}
function changeModelId(model: ModelWrite, event: Event) {
  const previousName = catalogModelName(model.model_id);
  const useCatalogName = !model.display_name.trim() || model.display_name === model.model_id || model.display_name === previousName;
  model.model_id = (event.target as HTMLInputElement).value;
  model.recorded_version = null;
  model.reasoning_effort = null;
  if (useCatalogName) model.display_name = catalogModelName(model.model_id);
  model.capabilities = {};
  model.metadata_provenance = { source: "admin_confirmed" };
  applyCatalogDefaults(model, true);
}
function removeModel(index: number) {
  if (defaultModel.value === value.value.models[index]?.model_id) defaultModel.value = "";
  value.value.models.splice(index, 1);
}
function toggleModel(modelId: string, displayName: string) {
  const index = value.value.models.findIndex(model => model.model_id === modelId);
  if (index >= 0) removeModel(index);
  else addModel(modelId, displayName);
}
function save(activate = false, test = true) {
  if (busy.value || props.saving) return;
  localError.value = "";
  try {
    validateConnection();
    if (activate && !props.canActivate) throw new Error(props.activationHint || "当前不能直接启用，请先保存草稿。");
    if (activate && !defaultModel.value && !hasExistingDefault.value) throw new Error("请选择默认对话模型。");
    if (activate && defaultModel.value && !defaultOptions.value.some(option => option.value === defaultModel.value)) throw new Error("默认模型已变更，请重新选择。");
    const models = value.value.input.service_kind === "search" ? [] : value.value.models.map(model => ({
      ...model, model_id: model.model_id.trim(),
      display_name: (editingModel.value && editingModel.value !== model ? model.display_name : visibleName(model)).trim() || catalogModelName(model.model_id),
      capabilities: { ...model.capabilities }, metadata_provenance: { ...model.metadata_provenance },
    }));
    if (value.value.input.service_kind === "model" && (!models.length || models.some(model => !model.model_id))) throw new Error("请填写模型 ID。");
    const payload = { ...value.value, input: { ...value.value.input, display_name: value.value.input.display_name.trim() || provider.value?.display_name || value.value.input.provider_key }, models, credential: credential() };
    const testedModels = !test ? [] : payload.input.service_kind === "search" ? [null] : props.initialView === "model" && editingModel.value ? [editingModel.value.model_id] : models.map(model => model.model_id);
    if (activate) emit("save", payload, testedModels, { defaultModelId: defaultModel.value });
    else emit("save", payload, testedModels);
    // Keep the write-only key in this mounted form for a failed save retry; disposal clears it.
  } catch (error) { localError.value = error instanceof Error ? error.message : "请检查配置"; }
}
async function uploadLogo(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0];
  if (!file) return;
  await run(async () => {
    if (!["image/png", "image/jpeg", "image/webp"].includes(file.type) || file.size > 256 * 1024) throw new Error("Logo 需为 PNG、JPEG 或 WebP，大小不超过 256 KiB。");
    value.value.input.logo_asset_id = (await modelAccessApi.uploadLogo(file)).logo_asset_id;
  });
}
const detailIndex = ref(props.initialView === "model" ? value.value.models.findIndex(model => model.model_entry_id === props.initialModelId) : -1);
const editingModel = computed(() => value.value.models[detailIndex.value]);
const initialValue = JSON.stringify(value.value);
const dirty = computed(() => Boolean(key.value) || credentialAction.value !== (props.connection ? "retain" : supportsNoKey.value ? "remove" : "replace") || JSON.stringify(value.value) !== initialValue);
const title = computed(() => editingModel.value ? "编辑模型" : props.connection ? step.value === "connection" ? "连接设置" : "管理模型" : "添加模型服务");
function editModel(index: number) { detailIndex.value = index; void nextTick(() => drawer.value?.querySelector<HTMLElement>('input')?.focus()); }
function manualModel() {
  let index = value.value.models.findIndex(model => !model.model_id && !model.model_entry_id);
  if (index < 0) { addModel(); index = value.value.models.length - 1; }
  editModel(index);
}
function backToModels() { detailIndex.value = -1; }
function selectVisible() { for (const candidate of candidates.value) addModel(candidate.model_id, candidate.display_name); }
</script>

<template>
  <ModelSettingsPanel :title="title" :compact="!connection" :busy="saving || busy" :dirty="dirty" @close="close" @ready="drawer = $event">
    <ol v-if="!connection && !editingModel" class="connection-steps" aria-label="配置步骤">
      <li :class="{ current: step === 'connection' }"><span>1</span>连接设置</li>
      <li :class="{ current: step === 'models' }"><span>2</span>{{ value.input.service_kind === 'search' ? '确认服务' : '选择模型' }}</li>
    </ol>
    <form id="model-connection-form" class="drawer-content" :inert="saving || busy || undefined" @submit.prevent="editingModel && initialView !== 'model' ? backToModels() : connection ? save(false, false) : step === 'connection' ? changeStep('models') : save(Boolean(canActivate))" @input="message = ''; localError = ''">
      <template v-if="editingModel">
        <button v-if="initialView !== 'model'" type="button" class="text-button" @click="backToModels"><ArrowLeft :size="16" />返回模型列表</button>
        <ModelFields v-model:model="value.models[detailIndex]" :display-name="visibleName(editingModel)" :defaults="defaultsFor(editingModel)" :loading-defaults="busy" @apply-defaults="applyCatalogDefaults(editingModel!, true)" @change-id="changeModelId(editingModel!, $event)" />
      </template>
      <template v-else-if="step === 'connection'">
        <div class="fields">
          <label class="wide">供应商<AppSelect :model-value="value.input.provider_key" :options="providers.map(item => ({ value: item.provider_key, label: item.display_name }))" aria-label="供应商" @update:model-value="chooseProvider" /></label>
          <label class="wide">API Key
            <input v-if="credentialAction === 'replace'" v-model="key" aria-label="API Key" type="password" autocomplete="new-password" spellcheck="false" placeholder="输入服务密钥">
            <input v-else aria-label="API Key" :value="credentialAction === 'retain' && connection?.credential_configured ? '********' : ''" :placeholder="credentialAction === 'remove' ? '无需密钥' : '尚未配置密钥'" readonly autocomplete="off">
            <small>{{ readOnlyCredential ? '环境凭据只读，请由部署管理员修改。' : credentialAction === 'retain' ? '保留已保存的密钥，无需重新输入。' : '密钥仅保留在当前表单，保存成功或关闭后清空。' }}</small>
          </label>
          <div v-if="!readOnlyCredential && (connection || supportsNoKey)" class="credential-actions wide">
            <button v-if="credentialAction !== 'replace'" type="button" @click="credentialAction = 'replace'">更换 Key</button>
            <button v-if="connection && credentialAction !== 'retain'" type="button" @click="credentialAction = 'retain'; key = ''">保留原密钥</button>
            <button v-if="supportsNoKey && credentialAction !== 'remove'" type="button" @click="credentialAction = 'remove'; key = ''">无需密钥</button>
          </div>
        </div>
        <p v-if="destination" class="muted">服务地址：{{ value.input.base_url }} · {{ destination.network_mode === 'intranet' ? '内网' : '外部服务' }}</p>
        <button v-if="provider && !needsConnectionOptions" type="button" class="text-button" @click="showConnectionOptions = true">修改连接名称与地址</button>
        <section v-if="needsConnectionOptions" class="connection-advanced">
          <h3>连接信息</h3>
          <div class="fields">
            <label class="wide">获准接收方<AppSelect :model-value="value.input.destination_id" :options="availableDestinations.map(item => ({ value: item.destination_id, label: item.display_name }))" aria-label="获准接收方" @update:model-value="chooseDestination" /></label>
            <div v-if="!destination" class="notice wide" role="status"><p>{{ destinationHint }}</p><button type="button" class="text-button" :disabled="busy || saving" @click="emit('refresh-destinations')">重新读取地址</button></div>
            <label v-if="provider && provider.adapter_ids.length !== 1" class="wide">接入协议<AppSelect v-model="value.input.adapter_id" :options="provider.adapter_ids.map(id => ({ value: id, label: id }))" aria-label="接入协议" /></label>
            <label class="wide">服务地址<input v-model="value.input.base_url" aria-label="服务地址" maxlength="2048" type="url" placeholder="选择供应商后自动填写已登记地址"><small>使用与所选供应商、地区对应的 API Key；自定义服务需选择已登记地址。</small></label>
            <label class="wide">连接名称<input v-model="value.input.display_name" aria-label="连接名称" maxlength="80" placeholder="默认使用供应商名称"><small>根据所选供应商自动填写，可改成便于区分的名称；留空时使用供应商名称。</small></label>
            <label v-if="value.input.provider_key === 'custom'" class="wide">自定义服务图标（选填）<input type="file" accept="image/png,image/jpeg,image/webp" aria-label="连接图标" :disabled="busy || saving" @change="uploadLogo"><small>仅用于区分自建服务，不影响模型调用。不上传则使用默认图标。PNG / JPEG / WebP，最大 256 KiB、1024 像素。</small></label>
          </div>
        </section>
      </template>
      <template v-else-if="value.input.service_kind === 'model'">
        <section class="catalog" aria-label="模型目录" :aria-busy="busy">
          <div class="section-heading"><h3>模型目录 <small v-if="catalog">{{ catalog.entries.length }} 个候选模型</small></h3><ConsoleRefreshButton v-if="supportsCatalog" :disabled="busy || saving || !canDiscover" :loading="busy" label="重新获取" @refresh="refreshCatalog" /></div>
          <p v-if="!supportsCatalog" class="muted">当前连接协议暂未接入账号模型查询，可从内置候选中选择或填写模型 ID。</p>
          <p v-else class="muted">根据连接信息获取模型；选择需要的模型加入下方列表，目录列出不代表调用成功。</p>
          <p v-if="catalog?.entries.some(item => item.documentation_unavailable)" class="notice">官方资料暂时无法核对。带日期的版本为上次核对记录。</p>
          <p v-if="catalog?.error_code" role="status" class="notice">获取失败（{{ catalog.error_code }}）。保留的旧目录仅供参考，可重试或手动填写。</p>
          <p v-if="catalog?.entries.some(item => item.account_listed && item.needs_review && (!item.model_kind || item.model_kind === 'chat'))" class="muted">部分型号缺少容量参数。选择后可在“编辑模型”中查看来源并补齐参数。</p>
          <input v-if="catalog?.entries.length" v-model="filter" aria-label="筛选模型" placeholder="搜索名称、模型 ID 或版本">
          <p v-if="!candidates.length" class="muted">{{ busy ? '正在读取模型目录…' : '暂无匹配模型，可手动填写 ID。' }}</p>
          <button v-if="candidates.length" type="button" class="text-button" :disabled="busy || saving" @click="selectVisible">选择当前结果</button>
          <div class="catalog-list">
            <button v-for="item in candidates" :key="item.model_id" type="button"
              :aria-pressed="value.models.some(model => model.model_id === item.model_id)"
              :disabled="busy || saving" @click="toggleModel(item.model_id, item.display_name)">
              <strong>{{ item.display_name }}</strong>
              <span>{{ item.display_name !== item.model_id ? item.model_id + " · " : "" }}
                {{ catalog?.refresh_state === 'stale' ? '历史目录 · 待核验' : item.source === 'official' ? '官方文档列出 · 账号未确认' : item.source === 'builtin' ? '官方候选 · 待测试' : item.account_listed ? '接口已列出 · 待测试' : '旧记录 · 待核验' }}
                {{ item.model_version ? ' · ' + catalogVersionLabel(item) : '' }}
              </span>
              <Check v-if="value.models.some(model => model.model_id === item.model_id)" :size="16" aria-label="已选择" />
              <Plus v-else :size="16" aria-label="选择" />
            </button>
          </div>
        </section>
        <label v-if="!connection">默认对话模型<AppSelect v-model="defaultModel" :options="defaultOptions" aria-label="本次默认对话模型" /><small>保存并启用时生效；专用任务的独立分配保持不变。</small></label>
        <div class="section-heading"><h3>已选模型 <small>{{ selectedCount }} 个</small></h3><button type="button" class="add-model" @click="manualModel()"><Plus :size="16" />手动添加模型</button></div>

        <div class="selected-list">
          <article v-for="(model, index) in value.models" :key="model.model_entry_id ?? index" class="selected-model">
            <div><strong>{{ visibleName(model) || model.model_id || '手动添加的模型' }}</strong><small>{{ kindOptions.find(kind => kind.value === model.model_kind)?.label }}{{ model.model_id && model.model_id !== visibleName(model) ? ' · ' + model.model_id : '' }}</small>
              <small v-if="model.recorded_version">记录版本 · {{ model.recorded_version }}</small>
              <button v-if="availableVersions.has(model.model_id) && availableVersions.get(model.model_id) !== model.recorded_version"
                class="text-button" type="button" :disabled="busy || saving"
                @click="model.recorded_version = availableVersions.get(model.model_id)">更新版本记录为 {{ availableVersions.get(model.model_id) }}</button>
            </div>
            <button type="button" :aria-label="`编辑模型 ${index + 1}`" @click="editModel(index)">编辑</button>
            <button type="button" :aria-label="`移除模型 ${index + 1}`" @click="removeModel(index)">移除</button>
          </article>
        </div>
      </template>
      <p v-else class="notice">搜索服务使用独立凭据，保存后在主页面“搜索服务”中分配。</p>
    </form>
    <template #footer="{ close: requestClose }">
      <footer>
        <p v-if="localError || error" ref="feedback" role="alert" tabindex="-1" class="error">{{ localError || error }}</p>
        <p v-else class="muted">{{ editingModel && initialView !== 'model' ? '返回列表保留本次编辑，最终保存前不会写入配置。' : connection ? '保存修改仅写入草稿；测试会调用服务，可能产生 API 费用，均不会自动发布。' : step === 'connection' ? '下一步读取模型目录，不保存配置。' : canActivate ? '启用前会校验并调用模型测试，可能产生 API 费用；失败时保留草稿，不改变当前服务。' : activationHint || '保存并测试会调用所选模型，可能产生 API 费用；不会自动发布。' }}</p>
        <div class="footer-actions">
          <button type="button" :disabled="busy || saving" @click="requestClose">取消</button>
          <template v-if="editingModel && initialView !== 'model'"><button class="primary" type="submit" form="model-connection-form">返回模型列表</button></template>
          <template v-else-if="connection">
            <button :disabled="busy || saving" @click="save()">保存并测试</button>
            <button class="primary" type="submit" form="model-connection-form" :disabled="busy || saving">{{ saving ? '保存中…' : '保存修改' }}</button>
          </template>
          <template v-else>
            <button v-if="step === 'models'" :disabled="busy || saving" @click="changeStep('connection')">上一步</button>
            <button v-if="step === 'models' && canActivate" :disabled="busy || saving" @click="save()">仅保存并测试</button>
            <button class="primary" type="submit" form="model-connection-form" :disabled="busy || saving || !destination">{{ saving ? '处理中…' : busy ? '正在获取…' : step === 'connection' ? (value.input.service_kind === 'search' ? '下一步：确认服务' : '下一步：选择模型') : canActivate ? '保存并启用' : '保存并测试' }}</button>
          </template>
        </div>
      </footer>
    </template>
  </ModelSettingsPanel>
</template>

<style scoped>
h2,h3,p { margin: 0; } h2 { font-size: var(--text-section); } h3 { font-size: var(--text-body); } p,small { line-height: var(--leading-ui); } header p,.muted,small { color: var(--c-text-muted); font-size: var(--text-label); font-weight: var(--weight-regular); }
.drawer-content { min-width: 0; display: grid; align-content: start; gap: 20px; }
.drawer-content :deep(.app-select__trigger) { font-size: var(--text-body); font-weight: var(--weight-regular); line-height: var(--leading-ui); }
.connection-steps { flex: none; display: flex; gap: 24px; margin: 0; padding: 0 0 16px; margin-bottom: 20px; list-style: none; border-bottom: var(--border-width) solid var(--c-border); }
.connection-steps li { display: flex; align-items: center; gap: 8px; color: var(--c-text-muted); font-size: var(--text-label); }
.connection-steps span { display: grid; place-items: center; width: 24px; height: 24px; border-radius: 50%; background: var(--c-surface-soft); }
.connection-steps .current { color: var(--c-text); font-weight: var(--weight-semibold); }
.connection-steps .current span { background: var(--c-brand); color: var(--c-on-brand); }
.fields { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 18px; } label { min-width: 0; display: grid; gap: 8px; font-size: var(--text-body); font-weight: var(--weight-semibold); } .wide { grid-column: 1 / -1; }
input { box-sizing: border-box; width: 100%; min-height: 38px; } button:focus-visible { outline: 2px solid var(--c-brand); outline-offset: 2px; }
.credential-actions { display: flex; gap: 8px; flex-wrap: wrap; } .connection-advanced .fields { margin-top: 14px; }
.notice { padding: 12px; border-radius: 8px; color: var(--c-text); background: var(--c-surface-soft); font-size: var(--text-caption); } .error { color: var(--c-danger, #b34034); font-size: var(--text-label); }
.catalog { min-width: 0; border: var(--border-width) solid var(--c-border); border-radius: 10px; padding: 16px; display: grid; gap: 14px; } .section-heading { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; }
.catalog-list { display: flex; flex-direction: column; max-height: 280px; overflow: auto; overscroll-behavior: contain; gap: 6px; padding: 3px; }
.catalog-list button { flex: 0 0 auto; min-height: 64px; display: grid; grid-template-columns: minmax(0, 1fr) 20px; grid-template-rows: auto auto; gap: 4px 12px; text-align: left; }
.catalog-list strong { grid-column: 1; grid-row: 1; overflow-wrap: anywhere; }
.catalog-list span { grid-column: 1; grid-row: 2; font-size: var(--text-caption); line-height: var(--leading-ui); color: var(--c-text-muted); overflow-wrap: anywhere; }
.catalog-list svg { grid-column: 2; grid-row: 1 / 3; align-self: center; justify-self: center; }
.catalog-list button[aria-pressed="true"] { background: var(--c-surface-soft); border-color: var(--c-brand); }
button { display: inline-flex; justify-content: center; align-items: center; gap: 7px; min-height: 36px; padding: 8px 14px; border: var(--border-width) solid var(--c-border); border-radius: 7px; color: var(--c-text); background: var(--c-surface); cursor: pointer; font: inherit; font-size: var(--text-body); } button:disabled { opacity: .5; cursor: not-allowed; } .primary { background: var(--c-brand); color: var(--c-on-brand); border-color: var(--c-brand); } footer { flex: none; display: grid; gap: 12px; padding: 0; } .footer-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 12px; } .footer-actions button:first-child { margin-right: auto; }
.add-model { border-style: dashed; }
@media (max-width: 600px) { .fields { grid-template-columns: minmax(0, 1fr); } .drawer-content,footer { padding: 0; } .connection-steps { padding: 0 0 12px; } }
.selected-list { display: grid; }
.selected-model { display: flex; align-items: center; gap: 8px; padding: 12px 0; border-bottom: var(--border-width) solid var(--c-border); }
.selected-model > div { flex: 1; min-width: 0; display: grid; gap: 4px; overflow-wrap: anywhere; }
.selected-model button { flex: none; padding: 6px 10px; }
.text-button { justify-self: start; background: transparent; border-color: transparent; color: var(--c-brand); padding-inline: 0; }
</style>
