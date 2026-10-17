<script setup lang="ts">
import { computed, ref, watch } from "vue";
import {
  Globe,
  History,
  Plus,
  RefreshCw,
  Search as SearchIcon,
  Server,
  Settings,
  SlidersHorizontal,
} from "@lucide/vue";
import glmLogo from "@/assets/providers/glm.svg";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import ModelConnectionDrawer from "@/modules/console/components/ModelConnectionDrawer.vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import { useAuthStore } from "@/stores/auth";
import { IdentityApiError } from "@/api/identity";
import { modelAccessApi, type ModelDestination } from "@/api/modelAccess";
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
const tab = ref("connections"),
  reason = ref("");
const selectedMode = ref<ModelNetworkMode>("connected");
const bindings = ref<PurposeBindingWriteV1[]>([]);
const search = ref<SearchServiceWriteV1 | null>(null),
  pendingBindings = ref(false);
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
    pendingBindings.value = false;
    reason.value = "";
    error.value = "";
    message.value = "";
    busy.value = false;
    loading.value = false;
    selectedMode.value = "connected";
    tab.value = "connections";
    if (canRead.value) void load();
  },
  { immediate: true, flush: "sync" },
);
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
function openConnection(connection?: ConnectionDraftV1) {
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
  if (!canPublish.value || !draft.value || !state.value || busy.value) return;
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
    <ConsolePageHeader title="模型配置" subtitle="连接和管理大模型服务，配置不同场景下的模型策略。">
      <template #actions>
        <button :disabled="loading || busy || !canRead" @click="load">
          <RefreshCw :size="16" />重新加载
        </button>
        <button
          class="primary"
          :disabled="!canManage || !draft || loading || busy"
          @click="openConnection()"
        >
          <Plus :size="17" />添加模型服务
        </button>
      </template>
    </ConsolePageHeader>
    <p v-if="!canRead" class="empty" role="status">当前账号没有模型配置读取权限，请联系管理员。</p>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="message" class="notice" role="status">{{ message }}</p>
    <p v-if="loading" class="empty" role="status">正在加载模型配置…</p>
    <template v-if="draft && state && canRead">
      <section class="service-panel">
        <header class="section-heading">
          <div>
            <h2>模型服务</h2>
            <p v-if="environment?.enabled">自动识别 {{ environment.models.length }} 个环境服务；已保存 {{ modelConnections.length }} 个管理连接。</p>
            <p v-else>已保存 {{ modelConnections.length }} 个管理连接。</p>
          </div>
          <span class="draft-state">{{ configurationStatus }}</span>
        </header>
        <p v-if="activeCapabilityNotice" class="capability-notice" role="status">
          {{ activeCapabilityNotice }}
        </p>
        <p v-if="environmentError" class="error" role="alert">{{ environmentError }}请重新加载。</p>
        <p v-if="environmentNotice" class="capability-notice" role="status">{{ environmentNotice }}</p>
        <div class="connection-grid">
          <article
            v-for="model in environment?.models ?? []"
            :key="`environment-${model.provider_key}`"
            class="connection-card environment-card"
          >
            <header>
              <img v-if="model.provider_key === 'glm'" :src="glmLogo" alt="" class="provider-logo" />
              <span v-else class="provider-logo"><Server :size="25" /></span>
              <div><h3>{{ model.provider_key === 'glm' ? '智谱 GLM' : 'Ollama' }}</h3><p>来自环境配置 · 自动同步</p></div>
            </header>
            <div class="connection-state">
              {{ model.role === 'primary' ? '对话主模型' : '对话备用模型' }}
              <small>{{ model.credential_configured ? '凭据已配置 · 未验证连通性' : '本地服务 · 未验证连通性' }}</small>
            </div>
            <div class="model-chips"><span>{{ model.model_id }}</span></div>
            <p class="connection-time">由部署环境维护；无需重复添加。</p>
          </article>
          <article
            v-for="connection in modelConnections"
            :key="connection.connection_id"
            class="connection-card"
          >
            <header>
              <img
                v-if="connection.logo_asset_id"
                :src="modelAccessApi.logoUrl(connection.logo_asset_id)"
                alt=""
                class="provider-logo"
              />
              <img
                v-else-if="connection.provider_key === 'glm'"
                :src="glmLogo"
                alt="智谱 GLM"
                class="provider-logo"
              />
              <span v-else class="provider-logo"
                ><component
                  :is="
                    destinations.find((item) => item.destination_id === connection.destination_id)
                      ?.network_mode === 'intranet'
                      ? Server
                      : Globe
                  "
                  :size="25"
              /></span>
              <div>
                <h3>{{ connection.display_name }}</h3>
                <p>
                  {{
                    providers.find((item) => item.provider_key === connection.provider_key)
                      ?.display_name ?? connection.provider_key
                  }}
                </p>
              </div>
            </header>
            <div class="connection-state">
              {{ statusOf(connection)
              }}<small
                >{{ connection.credential_configured ? "凭据已配置" : "未配置凭据" }} ·
                {{
                  connection.service_kind === "search" ? "独立搜索服务" : connection.adapter_id
                }}</small
              >
            </div>
            <div class="model-chips">
              <span
                v-for="model in draft.models.filter(
                  (item) => item.connection_id === connection.connection_id,
                )"
                :key="model.model_entry_id"
                >{{ model.display_name
                }}{{ model.catalog_presence === "missing" ? " · 待核实" : "" }}</span
              >
            </div>
            <p class="connection-time">
              最近保存 {{ new Date(connection.updated_at).toLocaleString() }}
            </p>
            <footer>
              <button :disabled="!canManage || busy" @click="openConnection(connection)">
                <Settings :size="15" />管理连接</button
              ><button
                v-if="
                  active?.connections.some(
                    (item) => item.connection_id === connection.connection_id,
                  )
                "
                :disabled="!canPublish || busy"
                @click="toggleConnection(connection)"
              >
                {{
                  state.disabled_connection_ids.includes(connection.connection_id) ? "恢复" : "停用"
                }}
              </button>
            </footer>
          </article>
          <button class="add-card" :disabled="!canManage || busy" @click="openConnection()">
            <Plus :size="27" /><strong>添加模型服务</strong
            ><span>选择服务、填写凭据并确认模型</span>
          </button>
        </div>
        <p v-if="!modelConnections.length && !environment?.models.length" class="empty-inline">
          添加第一个模型连接，保存时会自动测试保存版本。
        </p>
      </section>
      <section v-if="draft.models.length" class="purpose-panel">
        <header class="section-heading task-heading">
          <div>
            <h2>默认模型</h2>
            <p>新会话默认使用这个文字模型；专项任务可在高级设置中覆盖。</p>
          </div>
          <div class="mode-switch" aria-label="配置回答方式">
            <button
              v-for="mode in modes"
              :key="mode.id"
              :aria-pressed="selectedMode === mode.id"
              :class="{ selected: selectedMode === mode.id }"
              @click="selectedMode = mode.id"
            >
              {{ mode.label }}
            </button>
          </div>
        </header>
        <label class="default-model-field">默认文字模型
          <AppSelect
            :model-value="bindingFor('answer', selectedMode)?.model_entry_id ?? ''"
            :options="modelOptions('chat', selectedMode)"
            :aria-label="`默认文字模型 ${modes.find((mode) => mode.id === selectedMode)?.label}`"
            :disabled="!canManage || busy"
            @update:model-value="setDefaultModel(selectedMode, $event)"
          />
        </label>
      </section>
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
                    <label
                      >超时（秒）<input
                        v-model.number="bindingFor(purpose.id, mode.id)!.timeout_seconds"
                        type="number"
                        min="1"
                        max="300"
                        :disabled="!canManage || busy"
                        @input="pendingBindings = true" /></label
                    ><label
                      >输出上限<input
                        v-model.number="bindingFor(purpose.id, mode.id)!.max_output_tokens"
                        type="number"
                        min="1"
                        :disabled="!canManage || busy"
                        @input="pendingBindings = true"
                    /></label>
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
        <label
          >搜索连接<AppSelect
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
          /></label>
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
            <small
              >{{ release.release_id
              }}{{ release.release_id === state.active_release_id ? " · 当前发布版本" : "" }}</small
            >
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
          <label
            >变更说明<input
              v-model="reason"
              aria-label="变更说明"
              maxlength="500"
              placeholder="更新模型配置"
              :disabled="!canPublish || busy"
          /></label>
        </details>
        <div class="actions">
          <button :disabled="!canManage || busy || !pendingBindings" @click="saveBindings">
            仅保存</button
          ><button
            class="primary"
            :disabled="!canPublish || busy"
            @click="publish"
          >
            {{ busy ? "处理中…" : "保存并发布" }}
          </button>
        </div>
      </section>
    </template>
    <ModelConnectionDrawer
      v-if="drawerOpen && canManage"
      :connection="editing"
      :models="modelsForEdit"
      :providers="modelProviders"
      :destinations="destinations"
      :saving="busy"
      :error="error"
      @close="drawerOpen = false"
      @save="saveConnection"
    />
  </div>
</template>

<style scoped>
.model-page {
  display: grid;
  gap: 20px;
  color: var(--console-text-primary);
}
h2,
h3,
p {
  margin: 0;
}
h2 {
  font-size: 18px;
}
h3 {
  font-size: 15px;
}
p {
  line-height: 1.55;
}
.muted,
small {
  color: var(--console-text-muted);
  font-size: 12px;
}
small {
  overflow-wrap: anywhere;
}
button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-height: 36px;
  border: 1px solid var(--console-border);
  border-radius: 7px;
  background: var(--console-card-bg);
  padding: 8px 14px;
  color: var(--console-text-primary);
  font: inherit;
  font-size: 13px;
  cursor: pointer;
}
button:disabled {
  opacity: 0.48;
  cursor: not-allowed;
}
button:focus-visible,
input:focus-visible {
  outline: 2px solid var(--console-primary);
  outline-offset: 3px;
}
.primary {
  border-color: var(--console-primary);
  background: var(--console-primary);
  color: var(--console-primary-contrast, #fff);
}
.service-panel,
.purpose-panel,
.advanced-panel,
.publish-panel {
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  background: var(--console-card-bg);
  box-shadow: var(--console-card-shadow-soft);
}
.service-panel,
.purpose-panel {
  padding: 18px;
}
.section-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  padding: 0 0 15px;
  border-bottom: 1px solid var(--console-border);
}
.section-heading p {
  margin-top: 5px;
  color: var(--console-text-secondary);
  font-size: 13px;
}
.capability-notice {
  margin-top: 12px;
  padding: 10px 12px;
  border: 1px solid var(--console-border);
  border-radius: 10px;
  color: var(--console-text-secondary);
  background: var(--console-neutral-soft);
}
.draft-state {
  border: 1px solid var(--console-border);
  border-radius: 999px;
  background: var(--console-neutral-soft);
  padding: 5px 9px;
  color: var(--console-text-secondary);
  font-size: 12px;
  font-weight: 700;
  white-space: nowrap;
}
.connection-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
  padding-top: 16px;
}
.connection-card {
  display: flex;
  min-height: 210px;
  flex-direction: column;
  gap: 12px;
  border: 1px solid var(--console-border);
  border-radius: 10px;
  padding: 15px;
  background: var(--console-card-bg);
}
.connection-card header {
  display: flex;
  align-items: center;
  gap: 11px;
}
.connection-card header p {
  margin-top: 3px;
  color: var(--console-text-secondary);
  font-size: 12px;
}
.provider-logo {
  display: grid;
  width: 42px;
  height: 42px;
  flex-shrink: 0;
  place-items: center;
  border-radius: 50%;
  background: var(--console-neutral-soft);
  object-fit: contain;
}
.connection-state {
  border-radius: 7px;
  background: var(--console-neutral-soft);
  padding: 8px 9px;
  font-size: 12px;
  font-weight: 700;
}
.connection-state small {
  display: block;
  margin-top: 3px;
  font-weight: 400;
}
.model-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.model-chips span {
  border: 1px solid var(--console-border);
  border-radius: 5px;
  padding: 4px 7px;
  font-size: 11px;
  overflow-wrap: anywhere;
}
.connection-time {
  color: var(--console-text-muted);
  font-size: 11px;
}
.connection-card footer {
  display: flex;
  gap: 8px;
  margin-top: auto;
}
.connection-card footer button:first-child {
  flex: 1;
}
.add-card {
  min-height: 210px;
  flex-direction: column;
  border-style: dashed;
  color: var(--console-primary-ink);
}
.add-card span {
  color: var(--console-text-muted);
  font-size: 12px;
  font-weight: 400;
}
.empty-inline {
  padding-top: 16px;
  color: var(--console-text-muted);
  font-size: 13px;
}
.task-heading {
  align-items: flex-start;
}
.mode-switch {
  display: inline-flex;
  flex-shrink: 0;
  gap: 4px;
  border-radius: 7px;
  background: var(--console-neutral-soft);
  padding: 3px;
}
.mode-switch button {
  min-height: 30px;
  border: 0;
  background: transparent;
  padding: 4px 9px;
  font-size: 12px;
}
.mode-switch button.selected {
  background: var(--console-card-bg);
  color: var(--console-primary-ink);
  box-shadow: 0 1px 2px rgba(20, 37, 32, 0.08);
}
.default-model-field {
  display: grid;
  grid-template-columns: minmax(120px, 180px) minmax(280px, 1fr);
  align-items: center;
  gap: 14px;
  max-width: 760px;
  padding-top: 18px;
  font-weight: 700;
}
.secondary-actions {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 12px;
}
.secondary-actions button {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  justify-content: start;
  min-height: 72px;
  text-align: left;
}
.action-icon {
  display: grid;
  grid-row: span 2;
  width: 34px;
  height: 34px;
  margin-right: 9px;
  place-items: center;
  border-radius: 8px;
  background: var(--console-neutral-soft);
  color: var(--console-primary-ink);
}
.secondary-actions strong {
  grid-column: 2;
  font-size: 14px;
}
.secondary-actions span {
  grid-column: 2;
  color: var(--console-text-muted);
  font-size: 11px;
}
.secondary-actions b {
  grid-row: span 2;
  grid-column: 3;
  color: var(--console-primary-ink);
  font-size: 21px;
  font-weight: 400;
}
.secondary-actions button.selected {
  border-color: var(--console-primary);
  background: var(--console-neutral-soft);
}
.advanced-panel {
  display: grid;
  gap: 16px;
  padding: 20px;
}
.advanced-panel header p {
  margin-top: 6px;
}
.table-scroll {
  overflow: auto;
}
table {
  width: 100%;
  min-width: 420px;
  border-collapse: collapse;
  font-size: 13px;
}
th,
td {
  border: 1px solid var(--console-border);
  padding: 12px;
  text-align: left;
  vertical-align: top;
}
th {
  background: var(--console-neutral-soft);
  font-weight: 600;
}
tbody th {
  width: 25%;
}
td {
  width: 75%;
}
details {
  margin-top: 8px;
  color: var(--console-text-muted);
}
summary {
  cursor: pointer;
  font-size: 11px;
}
details label {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 7px;
}
details input {
  width: 100px;
}
label {
  display: grid;
  gap: 8px;
  font-size: 12px;
}
input {
  min-height: 36px;
  box-sizing: border-box;
  border: 1px solid var(--console-border);
  border-radius: 6px;
  background: var(--console-card-bg);
  padding: 8px 10px;
  color: var(--console-text-primary);
  font: inherit;
}
.search-fields {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 16px;
}
.publish-panel {
  display: grid;
  grid-template-columns: 1fr minmax(220px, 0.7fr) auto;
  align-items: center;
  gap: 20px;
  padding: 18px 20px;
}
.publish-panel h2 {
  margin-bottom: 5px;
}
.actions {
  display: flex;
  gap: 9px;
}
.empty {
  padding: 36px;
  border-radius: 10px;
  background: var(--console-card-bg);
  color: var(--console-text-muted);
  text-align: center;
}
.notice {
  border: 1px solid var(--console-border);
  border-radius: 8px;
  background: var(--console-neutral-soft);
  padding: 12px 16px;
  font-size: 13px;
}
.error {
  border: 1px solid currentColor;
  border-radius: 8px;
  background: var(--console-card-bg);
  padding: 12px 16px;
  color: var(--c-danger, #b34034);
  font-size: 13px;
}
.release-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  border-bottom: 1px solid var(--console-border);
  padding: 14px 0;
}
@media (max-width: 1000px) {
  .publish-panel {
    grid-template-columns: 1fr;
  }
  .search-fields {
    grid-template-columns: 1fr 1fr;
  }
  .secondary-actions {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 1240px) {
  .connection-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
@media (max-width: 900px) {
  .connection-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 640px) {
  .service-panel,
  .purpose-panel,
  .advanced-panel {
    padding: 14px;
  }
  .section-heading {
    align-items: flex-start;
    flex-direction: column;
  }
  .search-fields {
    grid-template-columns: 1fr;
  }
  .connection-grid {
    grid-template-columns: 1fr;
  }
  .default-model-field {
    grid-template-columns: 1fr;
  }
}
</style>
