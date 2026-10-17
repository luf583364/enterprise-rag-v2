<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import {
  History,
  Plus,
  RefreshCw,
  Search as SearchIcon,
  SlidersHorizontal,
} from "@lucide/vue";
import ProviderIcon from "@/components/ui/ProviderIcon.vue";
import ModelConnectionDrawer from "@/modules/console/components/ModelConnectionDrawer.vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import { useAuthStore } from "@/stores/auth";
import { IdentityApiError } from "@/api/identity";
import { modelAccessApi, type ModelDestination } from "@/api/modelAccess";
import { fetchNetworkAvailability, networkReason } from "@/api/networkPolicy";
import type { NetworkAvailabilityV1 } from "@shared/networkPolicy";
import type {
  ConnectionDraftV1,
  ConnectionWriteV1,
  EnvironmentModelConfigurationV1,
  ModelAccessDraftV1,
  ModelAccessDraftWriteV1,
  ModelAccessReleaseV1,
  ModelAccessStateV1,
  ModelNetworkMode,
  ModelPurposeId,
  ProviderDescriptorV1,
  PurposeBindingWriteV1,
  SearchServiceWriteV1,
} from "@shared/modelAccess";

const auth = useAuthStore();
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
const providerSearch = ref("");
const tab = ref("connections"),
  reason = ref("");
const selectedMode = ref<ModelNetworkMode>("connected");
const availability = ref<NetworkAvailabilityV1 | null>();
const availabilityLoading = ref(false), availabilityError = ref("");
let availabilityRequest = 0;
const bindings = ref<PurposeBindingWriteV1[]>([]);
const search = ref<SearchServiceWriteV1 | null>(null),
  pendingBindings = ref(false);
const hasPublishChanges = computed(() => pendingBindings.value || !state.value?.active_release_id ||
  Boolean(active.value && draft.value?.revision !== active.value.source_draft_revision));
const purposes: { id: ModelPurposeId; label: string; kind: string }[] = [
  { id: "answer", label: "回答生成", kind: "chat" },
  { id: "query_understanding", label: "问题理解", kind: "chat" },
  { id: "question_decompose", label: "问题拆解", kind: "chat" },
  { id: "query_rewrite", label: "问题改写", kind: "chat" },
  { id: "conversation_title", label: "会话标题", kind: "chat" },
  { id: "workspace_intent", label: "工作区意图", kind: "chat" },
  { id: "attachment_analysis", label: "附件分析", kind: "chat" },
  { id: "knowledge_analysis", label: "知识分析", kind: "chat" },
  { id: "knowledge_base_rerank", label: "知识库重排", kind: "chat" },
  { id: "knowledge_base_profile", label: "知识库画像", kind: "chat" },
  { id: "document_rerank", label: "文档重排", kind: "rerank" },
  { id: "embedding", label: "向量化", kind: "embedding" },
  { id: "ocr", label: "文字识别", kind: "ocr" },
];
const structuredPurposes = new Set<ModelPurposeId>([
  "query_understanding",
  "conversation_title",
  "workspace_intent",
  "knowledge_analysis",
  "knowledge_base_rerank",
  "knowledge_base_profile",
]);
const modes: { id: ModelNetworkMode; label: string }[] = [
  { id: "connected", label: "云端问答" },
  { id: "intranet", label: "内网问答" },
];
const currentModes = computed(() => modes.filter((mode) => mode.id === selectedMode.value));
const modelsForEdit = computed(
  () =>
    draft.value?.models.filter((model) => model.connection_id === editing.value?.connection_id) ??
    [],
);
const searchConnections = computed(
  () => draft.value?.connections.filter((item) => item.service_kind === "search") ?? [],
);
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
const visibleConnections = computed(() => modelConnections.value.filter(connection => matchesProvider(connection.display_name)
  || matchesProvider(connection.provider_key)
  || matchesProvider(modelProviders.value.find(provider => provider.provider_key === connection.provider_key)?.display_name ?? connection.provider_key)));
const availableProviders = computed(() => modelProviders.value.filter(provider =>
  !modelConnections.value.some(connection => connection.provider_key === provider.provider_key)
  && (matchesProvider(provider.display_name) || matchesProvider(provider.provider_key))));
function providerDescription(provider: ProviderDescriptorV1): string {
  if (provider.adapter_ids.includes("ollama")) return "连接本地部署的模型";
  if (provider.adapter_ids.includes("glm")) return "智谱开放平台模型服务";
  if (provider.adapter_ids.includes("openai_compatible")) return "OpenAI 兼容接口";
  if (provider.adapter_ids.includes("jina_rerank")) return "连接向量重排服务";
  return "配置模型连接";
}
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
    drawerOpen.value = false;
    initialProviderKey.value = undefined;
    providerSearch.value = "";
    pendingBindings.value = false;
    reason.value = "";
    error.value = "";
    message.value = "";
    busy.value = false;
    loading.value = false;
    selectedMode.value = "connected";
    tab.value = "connections";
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
  availability.value = undefined;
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
    void refreshAvailability();
  } catch (caught) {
    if (current === lifetime) error.value = displayError(caught);
  } finally {
    if (current === lifetime) loading.value = false;
  }
}
async function perform(action: (isCurrent: () => boolean) => Promise<void>) {
  const current = lifetime;
  busy.value = true;
  error.value = "";
  message.value = "";
  try {
    await action(() => current === lifetime);
  } catch (caught) {
    if (current === lifetime) error.value = displayError(caught);
  } finally {
    if (current === lifetime) busy.value = false;
  }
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
        display_name: model.display_name,
        model_kind: model.model_kind,
        capabilities: { ...model.capabilities },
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
watch(drawerOpen, open => {
  if (!open && connectionOpener?.isConnected) connectionOpener.focus();
}, { flush: "post" });

function openConnection(connection?: ConnectionDraftV1, providerKey?: string) {
  // Opening disables the trigger before the child can remember it.
  connectionOpener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  initialProviderKey.value = providerKey;
  editing.value = connection;
  drawerOpen.value = true;
  error.value = "";
}
async function saveConnection(connection: ConnectionWriteV1, testedModels: (string | null)[] = []) {
  const current = lifetime;
  await perform(async () => {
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
    if (testedModels.length) {
      const savedConnection = connection.connection_id
        ? saved.connections.find((item) => item.connection_id === connection.connection_id)
        : saved.connections.find(
            (item) =>
              !payload.connections.some(
                (previous) => previous.connection_id === item.connection_id,
              ),
          );
      if (!savedConnection) throw new Error("连接已保存，请重新加载后核验保存版本。");
      message.value = "连接已保存，正在核验保存版本…";
      for (const model of testedModels) {
        const kind = saved.models.find(
          (item) => item.connection_id === savedConnection.connection_id && item.model_id === model,
        )?.model_kind;
        const purpose =
          kind === "rerank"
            ? "document_rerank"
            : kind === "embedding"
              ? "embedding"
              : kind === "ocr"
                ? "ocr"
                : "answer";
        const result = await modelAccessApi.test({
          connection_id: savedConnection.connection_id,
          connection_revision: savedConnection.revision,
          ...(model ? { model_id: model, purpose_id: purpose } : {}),
        });
        if (current !== lifetime) return;
        if (result.status !== "passed")
          throw new Error(`连接已保存，保存版本核验失败：${result.error_code ?? "请重新测试"}`);
      }
      message.value = "保存版本连接测试通过，尚未发布。";
    }
  });
}
async function saveBindings() {
  const current = lifetime;
  await perform(async () => {
    const saved = await modelAccessApi.save(writeDraft());
    if (current !== lifetime) return;
    acceptDraft(saved);
    message.value = "用途分配已保存为草稿，尚未发布。";
  });
}
function bindingFor(purpose: ModelPurposeId, mode: ModelNetworkMode) {
  return bindings.value.find((item) => item.purpose_id === purpose && item.network_mode === mode);
}
function setDefaultModel(mode: ModelNetworkMode, selected: string | number) {
  if (!canManage.value || busy.value) return;
  const id = String(selected);
  if (id && !modelOptions("chat", mode).some((option) => option.value === id)) return;
  const previous = bindingFor("answer", mode)?.model_entry_id;
  for (const purpose of purposes.filter((item) => item.kind === "chat")) {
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
        label: `${model.display_name} · ${model.model_id}`,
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
    const part = issue.field_path.split(".").at(-1);
    const binding = /^purpose_bindings\.\d+$/.test(issue.field_path)
      ? bindings.value[Number(part)]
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
          MODEL_CAPABILITY_MISSING: "请在连接的高级设置中补全模型能力与容量",
          MODEL_INDEX_INCOMPATIBLE: "需先完成兼容索引准备",
          MODEL_CONNECTION_DISABLED: "连接已停用，请先恢复",
          MODEL_TEST_REQUIRED: "需要重新测试",
          egress_destination_denied: "服务地址未获准",
        } as Record<string, string>
      )[issue.code] ?? "请检查配置";
    if (!grouped.has(hint)) grouped.set(hint, new Set());
    grouped.get(hint)!.add(label);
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
  await perform(async (isCurrent) => {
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
    message.value = "正在检查模型连接…";
    const tested = new Set<string>();
    for (const binding of bindings.value) {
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
      if (result.status !== "passed")
        throw new Error(
          `${purposes.find((item) => item.id === binding.purpose_id)?.label ?? "模型"}测试失败，请检查连接。`,
        );
    }
    if (search.value) {
      const connection = draft.value!.connections.find(
        (item) => item.connection_id === search.value!.connection_id,
      );
      if (!connection) throw new Error("请重新选择搜索连接。");
      const result = await modelAccessApi.test({
        connection_id: connection.connection_id,
        connection_revision: connection.revision,
      });
      if (!isCurrent()) return;
      if (result.status !== "passed") throw new Error("搜索连接测试失败，请检查连接。");
    }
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
  });
}
async function rollback(release: ModelAccessReleaseV1) {
  await perform(async (isCurrent) => {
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
  <div class="model-page">
    <header class="page-heading page-header">
      <div><h1>模型</h1><p>连接模型服务，选择你要使用的模型。</p></div>
      <button class="reload" :disabled="loading || busy || !canRead || drawerOpen" aria-label="重新加载模型配置" @click="load"><RefreshCw :size="17" /></button>
    </header>
    <p v-if="!canRead" class="empty" role="status">当前账号没有模型配置读取权限，请联系管理员。</p>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="message" class="notice" role="status">{{ message }}</p>
    <p v-if="loading" class="empty" role="status">正在加载模型配置…</p>
    <template v-if="draft && state && canRead">
      <section class="purpose-panel">
        <div><h2>默认对话模型</h2><p class="muted">新会话默认使用，专项任务可单独设置。</p></div>
        <div class="default-model-field">
          <AppSelect
            :model-value="bindingFor('answer', selectedMode)?.model_entry_id ?? ''"
            :options="modelOptions('chat', selectedMode)"
            :aria-label="`默认文字模型 ${modes.find(mode => mode.id === selectedMode)?.label}`"
            :disabled="!canManage || busy || !draft.models.length"
            @update:model-value="setDefaultModel(selectedMode, $event)"
          />
          <small>当前查看：{{ modes.find(mode => mode.id === selectedMode)?.label }}</small>
        </div>
      </section>
      <section class="service-panel">
        <header class="catalog-heading">
          <div><h2>模型服务</h2><p class="muted">选择服务商，配置连接和实际模型。</p></div>
          <label class="provider-search"><SearchIcon :size="16" /><input v-model="providerSearch" aria-label="搜索模型服务" placeholder="搜索服务商"></label>
          <button class="add-service" :disabled="!canManage || busy || drawerOpen" @click="openConnection()"><Plus :size="16" />添加模型服务</button>
        </header>
        <p class="muted" role="status">{{ configurationStatus }}</p>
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
        <h3 v-if="visibleConnections.length" class="list-heading">已配置 <small>{{ visibleConnections.length }}</small></h3>
        <div v-if="visibleConnections.length" class="connection-grid">
          <template v-for="connection in visibleConnections" :key="connection.connection_id">
            <article class="connection-row">
              <ProviderIcon :provider-key="connection.provider_key" :logo-asset-id="connection.logo_asset_id" :size="36" administration />
              <div class="connection-info">
                <h3>{{ connection.display_name }}</h3>
                <p class="connection-state">{{ statusOf(connection) }}</p>
                <p class="model-summary">{{ draft.models.filter(item => item.connection_id === connection.connection_id).map(item => item.display_name + (item.catalog_presence === 'missing' ? ' · 待核实' : '')).join('、') || '尚未添加模型' }}</p>
              </div>
              <button :disabled="!canManage || busy || drawerOpen" :aria-expanded="drawerOpen && editing?.connection_id === connection.connection_id" @click="openConnection(connection)">配置</button>
              <button v-if="active?.connections.some(item => item.connection_id === connection.connection_id)" :disabled="!canPublish || busy" @click="toggleConnection(connection)">{{ state.disabled_connection_ids.includes(connection.connection_id) ? '恢复' : '停用' }}</button>
            </article>
          </template>
        </div>
        <h3 v-if="availableProviders.length" class="list-heading">添加服务</h3>
        <div class="provider-grid" role="list" aria-label="可配置模型服务商">
          <article v-for="provider in availableProviders" :key="provider.provider_key" class="provider-row" role="listitem">
            <ProviderIcon :provider-key="provider.provider_key" :logo-asset-id="provider.logo_asset_id" :size="36" administration />
            <div class="provider-info"><h3>{{ provider.display_name }}</h3><p>{{ providerDescription(provider) }}</p></div>
            <button :disabled="!canManage || busy || drawerOpen" :aria-label="`配置 ${provider.display_name}`" @click="openConnection(undefined, provider.provider_key)">配置</button>
          </article>
        </div>
        <p v-if="!availableProviders.length && !visibleConnections.length" class="empty-inline" role="status">{{ providerSearch ? '没有匹配的服务商，请更换关键词。' : '暂未提供厂商目录，可使用上方入口添加兼容服务。' }}</p>
        <ModelConnectionDrawer
          v-if="drawerOpen && canManage" :key="editing?.connection_id ?? initialProviderKey ?? 'new'" inline
          :initial-provider-key="initialProviderKey"
          :connection="editing" :models="modelsForEdit" :providers="modelProviders" :destinations="destinations"
          :saving="busy" :error="error" @close="drawerOpen = false" @save="saveConnection"
        />
        <div class="service-options">
          <details class="runtime-availability" aria-label="当前账号问答准入">
            <summary>当前账号问答准入</summary>
            <header><button type="button" :disabled="availabilityLoading || busy" @click="refreshAvailability">刷新状态</button></header>
            <p class="muted">准入检查不调用模型；模型连通、资料许可与版本仍在实际请求时核验。</p>
            <p v-if="availabilityLoading" class="muted" role="status">正在读取当前状态…</p>
            <p v-else-if="availabilityError" class="muted" role="status">{{ availabilityError }}</p>
            <p v-else-if="availability === null" class="muted" role="status">回答方式配置尚未开放，不代表模型已可调用。</p>
            <dl v-else-if="availability">
              <div v-for="method in availability.methods" :key="method.answer_method">
                <dt>{{ { cloud: '云端问答', intranet: '内网问答', web_search: '联网搜索' }[method.answer_method] }}</dt>
                <dd>{{ method.available ? '准入检查通过' : networkReason(method.reason_code) }}</dd>
              </div>
            </dl>
          </details>
          <details class="advanced-settings">
            <summary>高级设置</summary>
            <p v-if="activeCapabilityNotice" class="muted" role="status">{{ activeCapabilityNotice }}</p>
            <p class="muted">查看场景只切换配置视图，不改变当前对话的回答方式。</p>
            <div class="mode-switch" aria-label="查看场景"><button v-for="mode in modes" :key="mode.id" :aria-pressed="selectedMode === mode.id" :class="{ selected: selectedMode === mode.id }" @click="selectedMode = mode.id">{{ mode.label }}</button></div>
            <nav class="secondary-actions" aria-label="模型配置更多设置">
              <button
                :class="{ selected: tab === 'bindings' }"
                @click="tab = tab === 'bindings' ? 'connections' : 'bindings'"
              >
                <span class="action-icon"><SlidersHorizontal :size="19" /></span><strong>高级设置</strong><span>超时、输出上限及专用任务覆盖</span><b>›</b>
              </button>
              <button
                v-if="searchConnections.length"
                :class="{ selected: tab === 'search' }"
                @click="tab = tab === 'search' ? 'connections' : 'search'"
              >
                <span class="action-icon"><SearchIcon :size="19" /></span><strong>搜索服务</strong><span>独立连接与联网检索范围</span><b>›</b>
              </button>
              <button
                :class="{ selected: tab === 'history' }"
                @click="tab = tab === 'history' ? 'connections' : 'history'"
              >
                <span class="action-icon"><History :size="19" /></span><strong>变更记录</strong><span>查看发布版本或回退配置</span><b>›</b>
              </button>
            </nav>
            <section v-if="tab === 'bindings'" class="advanced-panel">
              <header>
                <h2>高级设置</h2>
                <p class="muted">需要不同型号时再修改；向量化、文字识别和文档重排使用专用模型。</p>
              </header>
              <div class="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>用途</th>
                      <th v-for="mode in currentModes" :key="mode.id">{{ mode.label }}</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="purpose in purposes" :key="purpose.id">
                      <th>{{ purpose.label }}</th>
                      <td v-for="mode in currentModes" :key="mode.id">
                        <AppSelect
                          :model-value="bindingFor(purpose.id, mode.id)?.model_entry_id ?? ''"
                          :options="modelOptions(purpose.kind, mode.id)"
                          :aria-label="`${purpose.label} ${mode.label}`"
                          :disabled="!canManage || busy"
                          @update:model-value="assign(purpose.id, mode.id, $event)"
                        />
                        <details v-if="bindingFor(purpose.id, mode.id)">
                          <summary>调整预算</summary>
                          <label>超时（秒）<input
                            v-model.number="bindingFor(purpose.id, mode.id)!.timeout_seconds"
                            type="number"
                            min="1"
                            max="300"
                            :disabled="!canManage || busy"
                            @input="pendingBindings = true"
                          ></label><label>输出上限<input
                            v-model.number="bindingFor(purpose.id, mode.id)!.max_output_tokens"
                            type="number"
                            min="1"
                            :disabled="!canManage || busy"
                            @input="pendingBindings = true"
                          ></label>
                        </details>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </section>
            <section v-if="tab === 'search'" class="advanced-panel">
              <header>
                <h2>搜索服务</h2>
                <p class="muted">
                  使用独立连接和凭据，只发送获准的搜索关键词。未配置时，联网搜索不可用，云端问答仍可使用。
                </p>
              </header>
              <label>搜索连接<AppSelect
                :model-value="search?.connection_id ?? ''"
                :options="[
                  { value: '', label: '未配置搜索服务' },
                  ...searchConnections.map((item) => ({
                    value: item.connection_id,
                    label: item.display_name,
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
              <button :disabled="!canManage || !pendingBindings || busy" @click="saveBindings">
                保存搜索配置
              </button>
            </section>
            <section v-if="tab === 'history'" class="advanced-panel">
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
          </details>
        </div>
        <section v-if="draft.connections.length" class="publish-panel">
          <div>
            <h2>{{ state.active_release_id ? "已有发布配置" : "保存并发布" }}</h2>
            <p class="muted">
              {{ pendingBindings
                ? "有未保存的修改。"
                : !bindings.length
                  ? "尚未选择默认模型，点击后可查看需要补齐的配置。"
                  : "保存草稿不会影响当前运行中的服务。" }}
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
            <button v-if="pendingBindings" :disabled="!canManage || busy" @click="saveBindings">
              仅保存草稿
            </button><button
              class="primary"
              :disabled="!canPublish || busy || !hasPublishChanges"
              @click="publish"
            >
              {{ busy ? "处理中…" : "保存并发布" }}
            </button>
          </div>
        </section>
      </section>
    </template>
  </div>
</template>

<style scoped>
.model-page { --workspace-content-max: 1440px; width: 100%; min-width: 0; margin: 0 auto; display: grid; gap: 16px; color: var(--console-text-primary); }
h1,h2,h3,p { margin: 0; } h1 { font-size: var(--text-title); font-weight: var(--weight-semibold); } h2 { font-size: var(--text-chat); } h3 { font-size: var(--text-body); } p { line-height: 1.65; }
.page-heading { display: flex; justify-content: space-between; align-items: center; gap: 16px; } .page-heading p { margin-top: 8px; font-size: var(--text-body); color: var(--console-text-secondary); }
.page-heading.page-header { margin: 0; padding-bottom: 4px; border: 0; }
.muted,small { color: var(--console-text-secondary); font-size: var(--text-caption); } small { overflow-wrap: anywhere; }
button { display: inline-flex; align-items: center; justify-content: center; gap: 8px; min-height: 36px; border: 1px solid var(--console-border); border-radius: 7px; background: var(--console-card-bg); padding: 8px 14px; color: inherit; font: inherit; font-size: var(--text-body); cursor: pointer; }
button:hover:not(:disabled) { background: var(--console-neutral-soft); } button:disabled { opacity: .48; cursor: not-allowed; }
button:focus-visible,input:focus-visible,summary:focus-visible { outline: 2px solid var(--console-primary); outline-offset: 3px; }
button.primary { background: var(--console-primary); color: var(--console-primary-contrast, #fff); border-color: var(--console-primary); } button.primary:hover:not(:disabled) { filter: brightness(.94); }
.reload { padding: 8px; background: transparent; border-color: transparent; }
.purpose-panel,.service-panel { min-width: 0; padding: 20px; border-radius: var(--console-card-radius); background: var(--console-card-bg); }
.purpose-panel { display: flex; align-items: center; justify-content: space-between; gap: 24px; padding-block: 14px; }
.purpose-panel h2 { font-size: var(--text-body); font-weight: var(--weight-medium); }
.purpose-panel p { margin-top: 4px; } .default-model-field { display: flex; align-items: center; gap: 12px; } .default-model-field :deep(.app-select) { width: 300px; } .default-model-field small { white-space: nowrap; }
.default-model-field :deep(.app-select__trigger) { box-shadow: none; } /* taste-skill-ignore: removes the inherited control shadow */
.service-panel { overflow: hidden; }
.service-options { display: flex; flex-wrap: wrap; gap: 8px 24px; margin-top: 12px; }
.service-options > details { margin: 0; padding: 6px 0; border-radius: 8px; }
.service-options > details[open] { flex-basis: 100%; padding: 12px; background: var(--console-neutral-soft); }
.runtime-availability > summary { color: var(--console-text-secondary); font-size: var(--text-label); }
.runtime-availability header { display: flex; justify-content: flex-end; margin-top: 8px; }
.runtime-availability header button { padding: 6px 10px; font-size: var(--text-caption); }
.runtime-availability > p { margin-top: 8px; }
.runtime-availability dl { display: grid; gap: 10px; margin: 14px 0 0; font-size: var(--text-caption); }
.runtime-availability dl > div { display: grid; grid-template-columns: 80px minmax(0, 1fr); gap: 12px; }
.runtime-availability dd { margin: 0; color: var(--console-text-secondary); overflow-wrap: anywhere; }
.catalog-heading { display: flex; align-items: center; gap: 12px; margin-bottom: 16px; } .catalog-heading > div { margin-right: auto; } .catalog-heading h2 { font-size: var(--text-chat); font-weight: var(--weight-semibold); } .catalog-heading p { margin-top: 4px; }
.provider-search { display: flex; align-items: center; gap: 8px; width: 220px; padding: 0 10px; border-radius: 7px; background: var(--console-neutral-soft); color: var(--console-text-secondary); }
.provider-search input { width: 100%; min-width: 0; min-height: 34px; padding: 6px 0; border: 0; background: transparent; font-size: var(--text-label); }
.list-heading { display: flex; align-items: baseline; gap: 8px; margin: 16px 0 8px; color: var(--console-text-secondary); font-size: var(--text-label); font-weight: var(--weight-medium); }
.connection-grid,.provider-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(340px, 1fr)); gap: 4px 20px; }
.connection-row,.provider-row { display: flex; align-items: center; gap: 12px; min-width: 0; min-height: 72px; padding: 10px; border-radius: 8px; box-sizing: border-box; }
.connection-row { background: var(--console-neutral-soft); } .provider-row:hover { background: var(--console-neutral-soft); }
.connection-info,.provider-info { flex: 1; min-width: 0; } .connection-info h3,.provider-info h3 { font-size: var(--text-body); font-weight: var(--weight-medium); } .connection-state { margin-top: 3px; font-size: var(--text-caption); color: var(--console-text-secondary); line-height: 1.4; }
.provider-info p,.model-summary { margin-top: 3px; color: var(--console-text-secondary); font-size: var(--text-caption); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.connection-row > button,.provider-row > button { flex: none; min-height: 30px; padding: 4px 10px; font-size: var(--text-caption); }
.add-service { min-height: 34px; padding: 6px 12px; font-size: var(--text-label); } .empty-inline { margin-top: 12px; font-size: var(--text-caption); color: var(--console-text-secondary); }
summary { cursor: pointer; font-size: var(--text-label); } .advanced-settings > summary { color: var(--console-text-secondary); font-size: var(--text-label); } .advanced-settings > p { margin: 14px 0 10px; }
.mode-switch { display: inline-flex; gap: 4px; padding: 3px; border-radius: 8px; background: var(--console-neutral-soft); }
.mode-switch button { background: transparent; border-color: transparent; } .mode-switch button.selected { background: var(--console-card-bg); border-color: var(--console-border); }
.secondary-actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 20px; } .secondary-actions button { min-height: 36px; } .secondary-actions button.selected { color: var(--console-primary-ink); border-color: var(--console-primary); } .secondary-actions button > span:not(.action-icon),.secondary-actions b { display: none; } .action-icon { display: inline-flex; } .secondary-actions strong { font-size: var(--text-label); font-weight: var(--weight-medium); }
.advanced-panel { display: grid; gap: 16px; margin-top: 22px; } .advanced-panel header p { margin-top: 6px; }
.table-scroll { overflow: auto; scrollbar-width: thin; }
table { width: 100%; min-width: 420px; border-collapse: collapse; font-size: var(--text-label); }
th,td { border-bottom: 1px solid var(--console-border); padding: 12px 8px; text-align: left; vertical-align: top; } th { font-weight: var(--weight-semibold); } tbody th { width: 25%; } td { width: 75%; }
td details { margin-top: 8px; color: var(--console-text-secondary); } td details label { display: flex; align-items: center; gap: 8px; margin-top: 7px; } td input { width: 100px; }
label { display: grid; gap: 8px; font-size: var(--text-body); } input { min-height: 36px; box-sizing: border-box; border: 1px solid var(--console-border); border-radius: 6px; background: var(--console-card-bg); padding: 8px 10px; color: inherit; font: inherit; }
.search-fields { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.publish-panel { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 8px 16px; margin-top: 16px; padding-top: 4px; }
.publish-panel > div:first-child { grid-column: 1; grid-row: 1; } .publish-panel h2 { margin-bottom: 5px; font-size: var(--text-body); font-weight: var(--weight-medium); } .publish-panel > details { grid-column: 1; grid-row: 2; color: var(--console-text-secondary); } .publish-panel > details label { margin-top: 10px; } .actions { display: flex; gap: 9px; } .publish-panel > .actions { grid-column: 2; grid-row: 1 / 3; }
.empty { padding: 24px; color: var(--console-text-secondary); text-align: center; } .notice { border-radius: 8px; background: var(--console-neutral-soft); padding: 12px 16px; font-size: var(--text-label); } .error { border: 1px solid currentColor; border-radius: 8px; padding: 12px 16px; color: var(--c-danger); font-size: var(--text-label); }
.release-row { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 14px 0; } .release-row > div { min-width: 0; }
</style>
