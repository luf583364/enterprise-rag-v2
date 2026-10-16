<script setup lang="ts">
import { computed, nextTick, onScopeDispose, onMounted, ref, watch } from "vue";
import { Plus, X, Server, Globe, RefreshCw } from "@lucide/vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import { modelAccessApi, type ConnectionProbe, type ModelDestination } from "@/api/modelAccess";
import type { CatalogSnapshotV1, ConnectionDraftV1, ModelEntryV1, ModelAccessDraftWriteV1, ProviderDescriptorV1 } from "@shared/modelAccess";
import "@/styles/floatingDrawer.css";

type ConnectionWrite = ModelAccessDraftWriteV1["connections"][number];
type ModelWrite = ConnectionWrite["models"][number];
const props = defineProps<{
  inline?: boolean;
  initialProviderKey?: string;
  connection?: ConnectionDraftV1;
  models: ModelEntryV1[];
  providers: ProviderDescriptorV1[];
  destinations: ModelDestination[];
  saving: boolean;
  error: string;
}>();
const emit = defineEmits<{ close: []; save: [value: ConnectionWrite, testedModels: (string | null)[]] }>();
const drawer = ref<HTMLElement>();
const returnFocus = typeof document !== "undefined" && document.activeElement instanceof HTMLElement ? document.activeElement : null;
const initialProvider = props.providers.find(item => item.provider_key === props.initialProviderKey);
const value = ref<ConnectionWrite>({
  ...(props.connection ? { connection_id: props.connection.connection_id } : {}),
  input: {
    display_name: props.connection?.display_name ?? "",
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
    model_kind: model.model_kind, capabilities: { ...model.capabilities },
    metadata_provenance: { source: "admin_confirmed", source_ref: model.metadata_provenance.source_ref ?? null },
  })),
});
const key = ref("");
const credentialAction = ref<"retain" | "replace" | "remove">(props.connection ? "retain" : "replace");
const catalog = ref<CatalogSnapshotV1>();
const filter = ref("");
const busy = ref(false);
const localError = ref("");
const message = ref("");
let catalogRequest = 0;
let disposed = false;
const provider = computed(() => props.providers.find(item => item.provider_key === value.value.input.provider_key));
const destination = computed(() => props.destinations.find(item => item.destination_id === value.value.input.destination_id));
const candidates = computed(() => (catalog.value?.entries ?? []).filter(item => `${item.display_name} ${item.model_id}`.toLowerCase().includes(filter.value.toLowerCase())));
const kindOptions = [{ value: "chat", label: "对话" }, { value: "embedding", label: "向量化" }, { value: "rerank", label: "重排" }, { value: "ocr", label: "文字识别" }];
const triOptions = [{ value: "unknown", label: "未知" }, { value: "yes", label: "支持" }, { value: "no", label: "不支持" }];
const capabilities = [{ key: "streaming", label: "流式输出" }, { key: "structured_output", label: "结构化输出" }, { key: "vision", label: "图片理解" }, { key: "tool_calls", label: "工具调用" }] as const;
const readOnlyCredential = computed(() => props.connection?.credential_source === "env_compat");
watch(() => [value.value.input.destination_id, value.value.input.destination_revision, value.value.input.base_url], () => {
  const saved = props.connection;
  if (saved && (saved.destination_id !== value.value.input.destination_id || saved.destination_revision !== value.value.input.destination_revision || saved.base_url !== value.value.input.base_url)) { credentialAction.value = readOnlyCredential.value ? "retain" : "replace"; key.value = ""; }
});
watch(() => props.destinations, items => {
  if (!props.connection && !value.value.input.destination_id && items.length === 1) chooseDestination(items[0].destination_id);
}, { immediate: true });
watch(() => value.value.input.adapter_id, adapter => {
  value.value.input.service_kind = isSearchAdapter(adapter) ? "search" : "model";
  if (value.value.input.service_kind === "model" && !value.value.models.length) addModel();
  for (const model of value.value.models) if (!model.model_id && !model.model_entry_id) model.model_kind = adapter === "jina_rerank" ? "rerank" : "chat";
}, { immediate: true, flush: "sync" });

onMounted(async () => {
  await nextTick();
  drawer.value?.focus();
  if (value.value.input.provider_key) await loadCatalog();
});
onScopeDispose(() => { disposed = true; catalogRequest += 1; key.value = ""; returnFocus?.focus(); });

function close() {
  key.value = "";
  emit("close");
}

function containTab(event: KeyboardEvent) {
  if (props.inline) return;
  // AppSelect teleports its menu and owns its option keyboard handling.
  const controls = [...(drawer.value?.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), textarea:not(:disabled), select:not(:disabled), summary, a[href], [tabindex="0"]') ?? [])].filter(element => element.getClientRects().length > 0 && getComputedStyle(element).visibility !== "hidden" && !element.closest("[inert]"));
  const first = controls[0];
  const last = controls.at(-1);
  if (event.shiftKey && (document.activeElement === first || document.activeElement === drawer.value)) { event.preventDefault(); last?.focus(); }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
}
function chooseDestination(id: string | number) {
  const item = props.destinations.find(entry => entry.destination_id === id);
  if (!item) return;
  Object.assign(value.value.input, { destination_id: item.destination_id, destination_revision: item.destination_revision, base_url: item.base_url });
  message.value = "";
}
async function chooseProvider(id: string | number) {
  value.value.input.provider_key = String(id);
  const adapters = provider.value?.adapter_ids ?? [];
  value.value.input.adapter_id = adapters.length === 1 ? adapters[0] : "";
  value.value.input.service_kind = isSearchAdapter(value.value.input.adapter_id) ? "search" : "model";
  catalog.value = undefined;
  localError.value = "";
  message.value = "";
  await loadCatalog();
}

function isSearchAdapter(adapter: string): boolean {
  return adapter === "brave_search" || adapter === "bing_browser" || adapter === "so_browser";
}
async function loadCatalog() {
  const request = ++catalogRequest;
  const providerKey = value.value.input.provider_key;
  const connectionId = props.connection?.provider_key === providerKey ? props.connection.connection_id : undefined;
  try {
    const result = await modelAccessApi.catalog(providerKey, connectionId);
    if (!disposed && request === catalogRequest && providerKey === value.value.input.provider_key) catalog.value = result;
  } catch {
    if (!disposed && request === catalogRequest) localError.value = "型号目录读取失败，仍可手动输入型号。";
  }
}
function credential(): ConnectionWrite["credential"] {
  if (readOnlyCredential.value && credentialAction.value !== "retain") throw new Error("环境凭据只读，请由部署管理员修改。");
  if (credentialAction.value === "retain" && props.connection && (props.connection.destination_id !== value.value.input.destination_id || props.connection.destination_revision !== value.value.input.destination_revision || props.connection.base_url !== value.value.input.base_url)) throw new Error("接收方或地址已改变，不能沿用原密钥。");
  if (credentialAction.value === "replace") {
    if (!key.value.trim()) throw new Error("请填写新密钥；不需要密钥的服务请选择无需密钥。");
    return { action: "replace", value: key.value };
  }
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
      const result = await modelAccessApi.refreshCatalog(probe());
      if (!disposed && request === catalogRequest && providerKey === value.value.input.provider_key) catalog.value = result;
    } catch (error) { if (!disposed && request === catalogRequest) throw error; }
  });
}
function addModel(modelId = "", displayName = "") {
  if (modelId && value.value.models.some(model => model.model_id === modelId)) return;
  const model: ModelWrite = { model_id: modelId, display_name: displayName, model_kind: value.value.input.adapter_id === "jina_rerank" ? "rerank" : "chat", capabilities: {}, metadata_provenance: { source: "admin_confirmed" } };
  const empty = modelId ? value.value.models.findIndex(item => !item.model_id && !item.model_entry_id) : -1;
  if (empty >= 0) value.value.models.splice(empty, 1, model);
  else value.value.models.push(model);
}
function positive(event: Event): number | null { const number = Number((event.target as HTMLInputElement).value); return number > 0 ? number : null; }
function save() {
  localError.value = "";
  try {
    if (!value.value.input.provider_key || !value.value.input.destination_id) throw new Error("请选择供应商和获准接收方。");
    if (!value.value.input.adapter_id) throw new Error("请在高级设置中选择接入协议。");
    const models = value.value.input.service_kind === "search" ? [] : value.value.models.map(model => ({ ...model, model_id: model.model_id.trim(), display_name: model.display_name.trim() || model.model_id.trim(), capabilities: { ...model.capabilities }, metadata_provenance: { ...model.metadata_provenance } }));
    if (value.value.input.service_kind === "model" && (!models.length || models.some(model => !model.model_id))) throw new Error("请填写模型 ID。");
    const payload = { ...value.value, input: { ...value.value.input, display_name: value.value.input.display_name.trim() || provider.value?.display_name || value.value.input.provider_key }, models, credential: credential() };
    emit("save", payload, payload.input.service_kind === "search" ? [null] : models.map(model => model.model_id));
    key.value = "";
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
</script>

<template>
  <Teleport to="body" :disabled="inline">
    <div v-if="!inline" class="workspace-drawer-backdrop" @click="!saving && !busy && close()" />
    <section ref="drawer" class="model-drawer" :class="inline ? 'inline-editor' : 'workspace-drawer'" :role="inline ? 'region' : 'dialog'" :aria-modal="inline ? undefined : true" aria-labelledby="model-drawer-title" tabindex="-1" @keydown.esc.stop="!saving && !busy && close()" @keydown.tab="containTab">
      <header class="workspace-drawer-header">
        <div><h2 id="model-drawer-title">{{ connection ? '管理连接' : '添加模型连接' }}</h2><p>选择服务并填写型号，保存后测试；发布需另行确认。</p></div>
        <button class="workspace-drawer-close" aria-label="关闭连接配置" :disabled="saving || busy" @click="close"><X :size="18" /></button>
      </header>
      <form id="model-connection-form" class="drawer-content" @submit.prevent="save" @input="message = ''">
        <div class="service-summary">
          <component :is="destination?.network_mode === 'intranet' ? Server : Globe" :size="24" />
          <div><strong>{{ destination?.display_name ?? '选择获准服务' }}</strong><p>{{ value.input.base_url || '接收方由部署配置提供' }}</p><small v-if="destination">{{ destination.network_mode === 'intranet' ? '内网服务' : '外部服务，仅发送获准内容' }}</small></div>
        </div>
        <div class="fields">
          <label>供应商<AppSelect :model-value="value.input.provider_key" :options="providers.map(item => ({ value: item.provider_key, label: item.display_name }))" aria-label="供应商" @update:model-value="chooseProvider" /></label>
          <label v-if="destinations.length !== 1">获准接收方<AppSelect :model-value="value.input.destination_id" :options="destinations.map(item => ({ value: item.destination_id, label: item.display_name }))" aria-label="获准接收方" @update:model-value="chooseDestination" /></label>
          <label class="wide">API Key
            <input v-if="credentialAction === 'replace'" v-model="key" aria-label="API Key" type="password" autocomplete="new-password" spellcheck="false">
            <input v-else aria-label="API Key" :value="credentialAction === 'retain' && connection?.credential_configured ? '********' : ''" :placeholder="credentialAction === 'remove' ? '无需密钥' : '尚未配置密钥'" readonly autocomplete="off">
            <small>{{ readOnlyCredential ? '环境凭据只读，请由部署管理员修改。' : credentialAction === 'retain' ? '保留已保存的密钥，无需重新输入。' : '密钥仅用于本次提交，提交后清空。' }}</small>
          </label>
          <div v-if="!readOnlyCredential" class="credential-actions wide">
            <button v-if="credentialAction !== 'replace'" type="button" @click="credentialAction = 'replace'">更换 Key</button>
            <button v-if="connection && credentialAction !== 'retain'" type="button" @click="credentialAction = 'retain'; key = ''">保留原密钥</button>
            <button v-if="credentialAction !== 'remove'" type="button" @click="credentialAction = 'remove'; key = ''">无需密钥</button>
          </div>
        </div>
        <template v-if="value.input.service_kind === 'model'">
          <details v-if="catalog?.entries.length" class="catalog">
            <summary>从目录选择型号</summary>
            <input v-model="filter" aria-label="筛选型号" placeholder="筛选名称或 ID">
            <p v-if="!candidates.length" class="muted">暂无匹配型号，可手动填写 ID。</p>
            <div class="catalog-list"><button v-for="item in candidates" :key="item.model_id" type="button" :disabled="value.models.some(model => model.model_id === item.model_id)" @click="addModel(item.model_id, item.display_name)"><strong>{{ item.display_name }}</strong><span>{{ item.model_id }}</span><Plus :size="16" /></button></div>
          </details>
          <section v-for="(model, index) in value.models" :key="index" class="model-entry">
            <div class="section-heading"><h3>型号 {{ index + 1 }}</h3><button v-if="value.models.length > 1" type="button" @click="value.models.splice(index, 1)">移除</button></div>
            <label>实际模型 ID<input v-model="model.model_id" :aria-label="`模型 ID ${index + 1}`" required maxlength="256" placeholder="选择目录型号，或手动填写 ID"></label>
            <details>
              <summary>型号高级设置</summary>
              <div class="fields">
                <label>显示名称<input v-model="model.display_name" :aria-label="`型号显示名称 ${index + 1}`" maxlength="120" placeholder="默认使用模型 ID"></label>
                <label>型号类型<AppSelect v-model="model.model_kind" :options="kindOptions" :aria-label="`型号类型 ${index + 1}`" /></label>
                <label class="wide">能力依据<input v-model="model.metadata_provenance.source_ref" :aria-label="`能力依据 ${index + 1}`" placeholder="官方文档引用或确认依据"></label>
              </div>
              <p class="muted">能力与预算按可追溯资料填写，未知值留空；连接测试不证明模型容量。</p>
              <div class="fields">
                <label>上下文容量<input :value="model.capabilities.context_tokens" type="number" min="1" step="1" :aria-label="`上下文容量 ${index + 1}`" @input="model.capabilities.context_tokens = positive($event)"></label>
                <label>最大输出<input :value="model.capabilities.max_output_tokens" type="number" min="1" step="1" :aria-label="`最大输出 ${index + 1}`" @input="model.capabilities.max_output_tokens = positive($event)"></label>
                <label v-for="cap in capabilities" :key="cap.key">{{ cap.label }}<AppSelect :model-value="model.capabilities[cap.key] == null ? 'unknown' : model.capabilities[cap.key] ? 'yes' : 'no'" :options="triOptions" :aria-label="`${cap.label} ${index + 1}`" @update:model-value="model.capabilities[cap.key] = $event === 'unknown' ? null : $event === 'yes'" /></label>
                <template v-if="model.model_kind === 'embedding'"><label>向量维度<input :value="model.capabilities.embedding_dimensions" type="number" min="1" @input="model.capabilities.embedding_dimensions = positive($event)"></label><label>嵌入空间 ID<input v-model="model.capabilities.embedding_space_id"></label></template>
              </div>
            </details>
          </section>
          <button type="button" class="add-model" @click="addModel()"><Plus :size="16" />添加其他型号</button>
        </template>
        <p v-else class="notice">搜索服务使用独立凭据，保存后在“搜索服务”中分配。</p>
        <details class="connection-advanced">
          <summary>高级设置</summary>
          <div class="fields">
            <label>连接名称<input v-model="value.input.display_name" aria-label="连接名称" maxlength="80" placeholder="默认使用供应商名称"></label>
            <label>接入协议<AppSelect v-model="value.input.adapter_id" :options="(provider?.adapter_ids ?? []).map(id => ({ value: id, label: id }))" aria-label="接入协议" /></label>
            <label v-if="destinations.length === 1">获准接收方<AppSelect :model-value="value.input.destination_id" :options="destinations.map(item => ({ value: item.destination_id, label: item.display_name }))" aria-label="获准接收方" @update:model-value="chooseDestination" /></label>
            <label class="wide">服务地址<input v-model="value.input.base_url" aria-label="服务地址" required maxlength="2048" type="url"><small>地址须匹配所选接收方的部署配置。</small></label>
            <label class="wide">连接图标<input type="file" accept="image/png,image/jpeg,image/webp" aria-label="连接图标" :disabled="busy || saving" @change="uploadLogo"><small>PNG / JPEG / WebP，最大 256 KiB、1024 像素。</small></label>
          </div>
          <div v-if="value.input.service_kind === 'model'" class="catalog-tools">
            <button type="button" :disabled="busy || saving || !provider || provider.catalog_discovery === 'unsupported'" @click="refreshCatalog"><RefreshCw :size="14" />刷新目录</button>
            <p class="muted">目录：{{ catalog?.refresh_state ?? '未读取' }} · {{ catalog?.updated_at ?? '暂无更新时间' }}。目录列出不代表账户可用，仍可手工填写型号。</p>
            <p v-if="catalog?.error_code" class="notice">刷新失败，保留最后成功目录：{{ catalog.error_code }}</p>
          </div>
        </details>
        <p v-if="provider && !value.input.adapter_id" class="notice">该供应商有多个协议，请在高级设置中选择。</p>
        <p v-if="localError || error" role="alert" class="error">{{ localError || error }}</p><p v-if="message" role="status" class="notice">{{ message }}</p>
      </form>
      <footer><button :disabled="busy || saving" @click="close">取消</button><button class="primary" type="submit" form="model-connection-form" :disabled="busy || saving || !value.input.provider_key || !value.input.destination_id || !value.input.adapter_id">{{ saving ? '保存并测试中…' : '保存并测试' }}</button></footer>
    </section>
  </Teleport>
</template>

<style scoped>
.inline-editor { position: static; width: 100%; margin-top: 16px; border: 1px solid var(--c-border); border-radius: 12px; box-shadow: none; }
.inline-editor h2 { font-size: var(--text-chat); }
.inline-editor .workspace-drawer-header { border-radius: 12px 12px 0 0; background: transparent; padding: 18px 20px; }
.inline-editor .service-summary { display: none; }
.inline-editor .drawer-content { overflow: visible; padding: 20px; }
.inline-editor .catalog { border: 0; padding: 0; }
.inline-editor footer { padding: 16px 20px; }

.model-drawer { width: min(790px, calc(100vw - 48px)); background: var(--c-surface); color: var(--c-text); }
h2,h3,p { margin: 0; } h2 { font-size: 25px; } h3 { font-size: 15px; } p,small { line-height: 1.6; } header p,.muted,small { color: var(--c-text-muted); font-size: var(--text-caption); }
.drawer-content { overflow: auto; padding: 24px; display: grid; gap: 20px; }
.model-drawer .workspace-drawer-close { padding: 0; }
.workspace-drawer-close svg { flex-shrink: 0; }
.fields { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; } label { display: grid; gap: 8px; font-size: var(--text-body); font-weight: var(--weight-semibold); } .wide { grid-column: 1 / -1; }
input { box-sizing: border-box; width: 100%; min-height: 38px; padding: 8px 10px; border: 1px solid var(--c-border); border-radius: 7px; background: var(--c-surface); color: var(--c-text); font: inherit; } input:focus-visible,button:focus-visible { outline: 2px solid var(--c-brand); outline-offset: 2px; }
.service-summary { display: flex; gap: 16px; align-items: center; padding: 18px; border: 1px solid var(--c-brand); border-radius: 10px; background: var(--c-surface-soft); } .service-summary svg { color: var(--c-brand); }
.service-summary div { min-width: 0; } .service-summary p { overflow-wrap: anywhere; } .credential-actions { display: flex; gap: 8px; flex-wrap: wrap; } .connection-advanced .fields,.model-entry details .fields { margin-top: 14px; } .catalog-tools { margin-top: 16px; display: grid; gap: 10px; }
.notice { padding: 12px; border-radius: 8px; color: var(--c-text); background: var(--c-surface-soft); font-size: var(--text-caption); } .error { color: var(--c-danger, #b34034); font-size: var(--text-label); }
.catalog,.model-entry { border: 1px solid var(--c-border); border-radius: 10px; padding: 16px; display: grid; gap: 14px; } .section-heading { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
.catalog-list { display: grid; max-height: 200px; overflow: auto; gap: 5px; } .catalog-list button { display: grid; grid-template-columns: 1fr auto; text-align: left; } .catalog-list span { font-size: var(--text-caption); color: var(--c-text-muted); grid-row: 2; overflow-wrap: anywhere; } .catalog-list svg { grid-column: 2; grid-row: 1 / 3; }
button { display: inline-flex; justify-content: center; align-items: center; gap: 7px; min-height: 36px; padding: 8px 14px; border: 1px solid var(--c-border); border-radius: 7px; color: var(--c-text); background: var(--c-surface); cursor: pointer; font: inherit; font-size: var(--text-body); } button:disabled { opacity: .5; cursor: not-allowed; } .primary { background: var(--c-brand); color: #fff; border-color: var(--c-brand); } footer { display: flex; justify-content: flex-end; gap: 12px; padding: 18px 24px; border-top: 1px solid var(--c-border); } footer button:first-child { margin-right: auto; }
details summary { cursor: pointer; font-size: var(--text-label); } details[open] { display: grid; gap: 14px; } details p { margin: 12px 0; } .add-model { border-style: dashed; }
@media(max-width: 600px) { .fields { grid-template-columns: 1fr; } .model-drawer { width: calc(100vw - 24px); } .drawer-content { padding: 16px; } }
.inline-editor { width: 100%; }
</style>
