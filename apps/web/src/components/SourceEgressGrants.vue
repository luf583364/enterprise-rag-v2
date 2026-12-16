<script setup lang="ts">
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import { FileOutput, X } from "@lucide/vue";
import { computed, onBeforeUnmount, ref, watch } from "vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import { useAuthStore } from "@/stores/auth";
import { IdentityApiError } from "@/api/identity";
import { networkGrantsApi } from "@/api/networkGrants";
import type { EgressGrantV1, NetworkRecipientV1, SourceVersionRefV1 } from "@shared/networkPolicy";
import type { EgressSourceChoiceV1 } from "@shared/networkGrantSelection";

const props = defineProps<{ kbId?: string; kbName?: string }>();
const auth = useAuthStore();
const canManage = computed(() => auth.hasCapability("network.egress_grant.manage"));
const open = ref(false);
const drawer = ref<HTMLDialogElement>();
const sources = ref<EgressSourceChoiceV1[]>([]);
const recipients = ref<NetworkRecipientV1[]>([]);
const source = ref<SourceVersionRefV1 | null>(null);
const grants = ref<EgressGrantV1[]>([]);
const sourceId = ref("");
const recipientKey = ref("");
const purpose = ref<EgressGrantV1["purpose"] | "">("");
const reason = ref("");
const attachmentStatus = ref("uploaded");
const sourceCursor = ref<string | null>(null);
const grantCursor = ref<string | null>(null);
const loading = ref(false);
const saving = ref(false);
const error = ref("");
const notice = ref("");
const batchMode = ref(false);
const selectedIds = ref<string[]>([]);
const reviewedFiles = ref<{ name: string; source: SourceVersionRefV1 }[]>([]);
let controller = new AbortController();
let selectionRevision = 0;
const kind = computed(() => props.kbId ? "document" : "attachment");
const recipient = computed(() => recipients.value.find((item) => `${item.destination_id}:${item.destination_revision}` === recipientKey.value));
const labels: Record<string, string> = {
  answer: "回答", question_decompose: "问题拆解", query_rewrite: "问题改写", conversation_title: "会话标题",
  query_understanding: "问题理解", workspace_intent: "任务理解", attachment_analysis: "附件分析",
  knowledge_analysis: "知识分析", knowledge_base_rerank: "知识排序", knowledge_base_profile: "知识画像",
  document_topics: "文档标签生成",
  document_rerank: "文档排序", embedding: "语义检索", ocr: "文字识别", web_search: "网页搜索",
};
const canCreate = computed(() => Boolean(canManage.value && !loading.value && !saving.value
  && (batchMode.value ? reviewedFiles.value.length : source.value)
  && purpose.value && recipient.value?.purposes.includes(purpose.value) && reason.value.trim()));

function guard(): () => boolean {
  const signal = controller.signal;
  const identity = auth.identityRevision;
  const selection = selectionRevision;
  return () => !signal.aborted && identity === auth.identityRevision && selection === selectionRevision && canManage.value && open.value;
}
function reset(): void {
  controller.abort();
  controller = new AbortController();
  selectionRevision++;
  sources.value = []; recipients.value = []; source.value = null; grants.value = [];
  sourceId.value = recipientKey.value = reason.value = error.value = notice.value = "";
  purpose.value = "";
  sourceCursor.value = grantCursor.value = null;
  loading.value = saving.value = false;
  batchMode.value = false;
  selectedIds.value = [];
  reviewedFiles.value = [];
}
function message(caught: unknown): string {
  if (caught instanceof IdentityApiError) {
    if (caught.status === 403) return "当前账号没有管理此文件外发许可的权限";
    if (caught.status === 409) return "文件、接收服务或许可版本已变化，请刷新后重新核对";
    if (caught.status === 503) return "外发许可暂不可用，请检查模型配置是否已启用";
  }
  return "操作未确认，请刷新查看服务端状态";
}
async function loadSources(more = false): Promise<void> {
  if (!canManage.value || !open.value || saving.value || loading.value) return;
  const current = guard();
  loading.value = true; error.value = "";
  try {
    const query = { source_kind: kind.value, limit: "20", ...(props.kbId ? { kb_id: props.kbId } : { status: attachmentStatus.value }), ...(more && sourceCursor.value ? { cursor: sourceCursor.value } : {}) };
    const [page, destinations] = await Promise.all([
      networkGrantsApi.sources(query, controller.signal), networkGrantsApi.recipients(controller.signal),
    ]);
    if (!current()) return;
    sources.value = more ? [...sources.value, ...page.items] : page.items;
    sourceCursor.value = page.next_cursor;
    recipients.value = destinations.items;
  } catch (caught) { if (current()) error.value = message(caught); }
  finally { if (current()) loading.value = false; }
}
async function loadSelection(more = false): Promise<void> {
  if (!sourceId.value || !canManage.value || !open.value || saving.value || loading.value) return;
  const current = guard();
  loading.value = true; error.value = "";
  try {
    const [version, page] = await Promise.all([
      networkGrantsApi.source(kind.value, sourceId.value, controller.signal),
      networkGrantsApi.list(kind.value, sourceId.value, more ? grantCursor.value ?? undefined : undefined, controller.signal),
    ]);
    if (!current()) return;
    source.value = version.source;
    grants.value = more ? [...grants.value, ...page.items] : page.items;
    grantCursor.value = page.next_cursor;
  } catch (caught) { if (current()) error.value = message(caught); }
  finally { if (current()) loading.value = false; }
}
function toggleBatchMode(): void {
  batchMode.value = !batchMode.value;
  sourceId.value = "";
  selectedIds.value = [];
  reviewedFiles.value = [];
  error.value = notice.value = "";
}

async function selectAllFiles(): Promise<void> {
  const kbId = props.kbId;
  if (!kbId || !batchMode.value || loading.value || saving.value || reviewedFiles.value.length) return;
  const current = guard();
  if (!current()) return;
  const signal = controller.signal;
  loading.value = true;
  error.value = notice.value = "";
  try {
    const files = new Map<string, EgressSourceChoiceV1>();
    let cursor: string | null = null;
    do {
      const page = await networkGrantsApi.sources({ source_kind: "document", kb_id: kbId, limit: "100", ...(cursor ? { cursor } : {}) }, signal);
      if (!current()) return;
      if (cursor && page.next_cursor && page.next_cursor <= cursor) throw new Error("Invalid source cursor");
      for (const item of page.items) files.set(item.source_id, item);
      cursor = page.next_cursor;
    } while (cursor);
    sources.value = [...files.values()];
    sourceCursor.value = null;
    selectedIds.value = [...files.keys()];
  } catch (caught) {
    if (current()) error.value = `全选未完成。${message(caught)}`;
  } finally {
    if (current()) loading.value = false;
  }
}

async function reviewBatch(): Promise<void> {
  if (!batchMode.value || !selectedIds.value.length || loading.value || saving.value) return;
  const current = guard();
  if (!current()) return;
  const signal = controller.signal;
  loading.value = true;
  error.value = notice.value = "";
  try {
    const selected = new Set(selectedIds.value);
    const files = [];
    for (const item of sources.value.filter(file => selected.has(file.source_id))) {
      const { source: version } = await networkGrantsApi.source("document", item.source_id, signal);
      if (!current()) return;
      files.push({ name: item.display_name, source: version });
    }
    if (files.length !== selected.size) throw new Error("Selected files are no longer listed");
    reviewedFiles.value = files;
  } catch (caught) {
    if (current()) error.value = `未能核对所选文件版本。${message(caught)}`;
  } finally {
    if (current()) loading.value = false;
  }
}

async function grantBatch(): Promise<void> {
  const destination = recipient.value;
  const selectedPurpose = purpose.value;
  if (!canCreate.value || !batchMode.value || !destination || !selectedPurpose) return;
  const current = guard();
  if (!current()) return;
  const signal = controller.signal;
  const files = reviewedFiles.value;
  const rationale = reason.value.trim();
  saving.value = true;
  error.value = notice.value = "";
  let created = 0;
  let existing = 0;
  let fileName = "";
  try {
    for (const { name, source: version } of files) {
      fileName = name;
      const payload = {
        source_kind: "document" as const, source_id: version.source_id, source_version: version.version,
        content_hash: version.content_hash, destination_id: destination.destination_id,
        destination_revision: destination.destination_revision, purpose: selectedPurpose, reason: rationale,
      };
      let cursor: string | null = null;
      let alreadyGranted = false;
      do {
        const page = await networkGrantsApi.list("document", version.source_id, cursor ?? undefined, signal);
        if (!current()) return;
        alreadyGranted = page.items.some(item => item.status === "ACTIVE" && item.source_version === payload.source_version
          && item.content_hash === payload.content_hash && item.destination_id === payload.destination_id
          && item.destination_revision === payload.destination_revision && item.purpose === payload.purpose
          && (!item.expires_at || Date.parse(item.expires_at) > Date.now()));
        if (cursor && page.next_cursor && page.next_cursor <= cursor) throw new Error("Invalid grant cursor");
        cursor = page.next_cursor;
      } while (cursor && !alreadyGranted);
      if (alreadyGranted) {
        const { source: currentVersion } = await networkGrantsApi.source("document", version.source_id, signal);
        if (!current()) return;
        if (currentVersion.version !== version.version || currentVersion.content_hash !== version.content_hash) {
          reviewedFiles.value = [];
          error.value = `已确认 ${created + existing}/${files.length} 份许可。「${fileName}」的版本已变化，请重新核对。`;
          return;
        }
        existing++;
      } else {
        await networkGrantsApi.create(payload, signal);
        if (!current()) return;
        created++;
      }
    }
    notice.value = `已批准 ${created} 份，已有有效许可 ${existing} 份。`;
    reviewedFiles.value = [];
    selectedIds.value = [];
    reason.value = "";
  } catch (caught) {
    if (current()) {
      error.value = `已确认 ${created + existing}/${files.length} 份许可。处理「${fileName}」时中止。${message(caught)}`;
      if (caught instanceof IdentityApiError && caught.status === 409) reviewedFiles.value = [];
    }
  } finally {
    if (current()) saving.value = false;
  }
}

async function createGrant(): Promise<void> {
  if (batchMode.value) return grantBatch();
  if (!canCreate.value || !source.value || !recipient.value) return;
  const current = guard();
  saving.value = true; error.value = notice.value = "";
  try {
    const result = await networkGrantsApi.create({
      source_kind: kind.value, source_id: source.value.source_id, source_version: source.value.version, content_hash: source.value.content_hash,
      destination_id: recipient.value.destination_id, destination_revision: recipient.value.destination_revision,
      purpose: purpose.value as EgressGrantV1["purpose"], reason: reason.value.trim(),
    }, controller.signal);
    if (!current()) return;
    grants.value = [result, ...grants.value.filter((item) => item.grant_id !== result.grant_id)];
    notice.value = "外发许可已保存";
    reason.value = "";
  } catch (caught) { if (current()) error.value = message(caught); }
  finally { if (current()) saving.value = false; }
}
async function revoke(grant: EgressGrantV1): Promise<void> {
  if (!canManage.value || saving.value || loading.value || grant.status !== "ACTIVE") return;
  const current = guard();
  if (!current()) return;
  saving.value = true; error.value = notice.value = "";
  try {
    const result = await networkGrantsApi.setStatus(grant.grant_id, { expected_revision: grant.revision, status: "REVOKED" }, controller.signal);
    if (!current()) return;
    grants.value = grants.value.map((item) => item.grant_id === result.grant_id ? result : item);
    notice.value = kind.value === "attachment"
      ? "此文件许可已撤销；若企业预授权仍适用，附件仍可使用指定服务。已发送内容无法撤回。"
      : "此文件许可已撤销；其他有效许可不受影响，已发送内容无法撤回。";
  } catch (caught) { if (current()) error.value = message(caught); }
  finally { if (current()) saving.value = false; }
}
watch([() => auth.identityRevision, () => props.kbId, canManage], () => { reset(); if (drawer.value?.open) drawer.value.close(); open.value = false; }, { flush: "sync" });
watch(open, (value) => { reset(); if (value) void loadSources(); });
watch(attachmentStatus, () => { reset(); if (open.value) void loadSources(); });
watch(sourceId, () => {
  selectionRevision++; source.value = null; grants.value = []; grantCursor.value = null; error.value = notice.value = "";
  if (sourceId.value) void loadSelection();
}, { flush: "sync" });
watch(recipientKey, () => { purpose.value = ""; }, { flush: "sync" });
onBeforeUnmount(() => controller.abort());
</script>

<template>
  <section v-if="canManage" aria-label="文件外发许可">
    <button type="button" class="egress-trigger" aria-haspopup="dialog" @click="open = true; drawer?.showModal()">
      <FileOutput :size="16" />文件外发许可
    </button>
    <dialog
      ref="drawer"
      class="workspace-drawer egress-drawer"
      aria-label="文件外发许可"
      @cancel="saving && $event.preventDefault()"
      @close="open = false"
    >
      <header class="workspace-drawer-header">
        <div>
          <h3>文件外发许可</h3>
          <p>{{ kbName || kbId || '我的附件' }}</p>
        </div>
        <button type="button" class="workspace-drawer-close" aria-label="关闭文件外发许可" :disabled="saving" @click="drawer?.close()">
          <X :size="17" />
        </button>
      </header>
      <div v-if="open" class="egress-body">
        <p v-if="!kbId">这里管理单文件许可。企业附件预授权是独立依据；撤销单文件许可不等于停止全部外发。</p>
        <p v-if="error" role="alert">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
        <label v-if="!kbId">我的文件状态<AppSelect v-model="attachmentStatus" :disabled="loading || saving" :options="[{ value: 'uploaded', label: '原件已保存，待处理' }, { value: 'ready', label: '已处理就绪' }]" aria-label="我的文件状态" /></label>
        <div class="actions">
          <button v-if="kbId" type="button" :disabled="loading || saving" @click="toggleBatchMode">{{ batchMode ? '返回单文件管理' : '批量选择文件' }}</button>
          <ConsoleRefreshButton v-if="!batchMode" :disabled="loading || saving" :loading="loading" @refresh="sourceId ? loadSelection() : loadSources()" />
          <button v-if="sourceCursor && !reviewedFiles.length" type="button" :disabled="loading || saving" @click="loadSources(true)">更多文件</button>
        </div>
        <label v-if="!batchMode">文件<AppSelect v-model="sourceId" :disabled="loading || saving" :options="sources.map(item => ({ value: item.source_id, label: `${item.display_name} · ${item.scope_display_name}` }))" aria-label="授权文件" /></label>
        <div v-else-if="!reviewedFiles.length" class="batch-selection">
          <div class="actions">
            <button type="button" :disabled="loading || saving" @click="selectAllFiles">全选当前知识库文件</button>
            <button type="button" :disabled="loading || saving || !selectedIds.length" @click="selectedIds = []">清空选择</button>
          </div>
          <fieldset v-if="sources.length" :disabled="loading || saving" class="file-checklist">
            <legend>授权文件</legend>
            <label v-for="item in sources" :key="item.source_id">
              <input v-model="selectedIds" type="checkbox" :value="item.source_id">
              <span>{{ item.display_name }}<small> · {{ item.source_id.slice(0, 8) }}</small></span>
            </label>
          </fieldset>
          <div class="actions">
            <button type="button" :disabled="loading || saving || !selectedIds.length" @click="reviewBatch">核对 {{ selectedIds.length }} 份所选文件</button>
          </div>
        </div>
        <p v-if="!loading && !sources.length">暂无可管理的文件。</p>
        <template v-if="batchMode ? reviewedFiles.length : source">
          <div v-if="batchMode" class="batch-selection">
            <div class="actions"><strong>核对 {{ reviewedFiles.length }} 份文件的当前版本</strong><button type="button" :disabled="saving" @click="reviewedFiles = []">修改选择</button></div>
            <ul class="file-checklist">
              <li v-for="item in reviewedFiles" :key="item.source.source_id" class="version">
                <strong>{{ item.name }}</strong><br><span>{{ item.source.version }}</span>
              </li>
            </ul>
          </div>
          <p v-else-if="source" class="version">当前文件版本：{{ source.version }}<br>内容指纹：{{ source.content_hash }}</p>
          <form class="grant-form" @submit.prevent="createGrant">
            <label>接收服务<AppSelect v-model="recipientKey" :disabled="loading || saving" :options="recipients.map(item => ({ value: `${item.destination_id}:${item.destination_revision}`, label: `${item.display_name} · ${item.service_host} · 版本 ${item.destination_revision}` }))" aria-label="接收服务" /></label>
            <label>用途<AppSelect v-model="purpose" :disabled="loading || saving" :options="(recipient?.purposes ?? []).map(item => ({ value: item, label: labels[item] ?? item }))" aria-label="外发用途" /></label>
            <label>授权原因<input v-model="reason" required maxlength="1000" :disabled="loading || saving" aria-label="授权原因"></label>
            <p>仅限所选版本和用途，长期有效，可随时撤销。</p>
            <button type="submit" :disabled="!canCreate">{{ saving ? '正在保存…' : batchMode ? `批准 ${reviewedFiles.length} 份文件外发` : '批准外发' }}</button>
          </form>
        </template>
        <template v-if="!batchMode && source">
          <ul class="grant-list" aria-label="已有外发许可">
            <li v-for="grant in grants" :key="grant.grant_id">
              <strong>{{ recipients.find(item => item.destination_id === grant.destination_id && item.destination_revision === grant.destination_revision)?.display_name ?? grant.destination_id }} · 服务版本 {{ grant.destination_revision }} · {{ labels[grant.purpose] ?? grant.purpose }}</strong>
              <span>文件版本 {{ grant.source_version }} · {{ grant.status === 'ACTIVE' ? '已批准' : '已撤销' }}</span>
              <span>批准人 {{ grant.approved_by }} · {{ grant.approved_at }}<template v-if="grant.revoked_by"> · 撤销人 {{ grant.revoked_by }}</template></span>
              <span>{{ grant.reason }} · {{ grant.expires_at ? `有效期至 ${grant.expires_at}` : '未设期限' }}</span>
              <button v-if="grant.status === 'ACTIVE'" type="button" :disabled="loading || saving" @click="revoke(grant)">撤销许可</button>
            </li>
          </ul>
          <button v-if="grantCursor" type="button" :disabled="loading || saving" @click="loadSelection(true)">更多许可</button>
        </template>
      </div>
    </dialog>
  </section>
</template>

<style scoped>
.egress-trigger {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 34px;
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  border-radius: 8px;
}
.egress-drawer {
  width: min(580px, calc(100vw - 48px));
  height: auto;
  max-height: none;
  left: auto;
  margin: 0 0 0 auto;
  color: var(--c-text);
}
.egress-drawer:not([open]) { display: none; }
.egress-drawer::backdrop { background: var(--overlay-mask); }
.egress-drawer .workspace-drawer-close { padding: 0; }
.egress-drawer h3 { font-size: 18px; }
.egress-drawer .version {
  padding: 10px 12px;
  border-radius: var(--r-sm);
  background: var(--c-surface-soft);
}
.egress-drawer .grant-form { margin-top: 0; }
.egress-drawer .egress-body {
  min-height: 0;
  overflow: auto;
  margin: 0;
  padding: 20px;
  gap: 16px;
}
.egress-drawer .grant-form button[type="submit"] {
  justify-self: end;
  background: var(--c-brand);
  color: var(--c-on-brand);
}
header { display: flex; align-items: center; justify-content: space-between; gap: 16px; } h3,p { margin: 0; } p,span { color: var(--c-text-muted); font-size: var(--text-caption); line-height: 1.7; } h3 { font-size: 15px; margin-bottom: 5px; }
.egress-body,.grant-form,.grant-list { display: grid; gap: 12px; margin-top: 16px; } label { display: grid; gap: 6px; font-size: var(--text-label); } button { padding: 7px 12px; border: var(--border-width) solid var(--c-border); border-radius: 6px; color: var(--c-text); background: var(--c-surface); cursor: pointer; } button:disabled { opacity: .5; cursor: default; }
.actions { display: flex; gap: 8px; } .version, .grant-list { overflow-wrap: anywhere; } .grant-list { padding: 0; list-style: none; } .grant-list li { display: grid; gap: 5px; padding-top: 12px; border-top: var(--border-width) solid var(--c-border); } .grant-list strong { font-size: var(--text-label); } .grant-list button,.grant-form button { justify-self: start; } [role="alert"] { color: var(--c-danger); }
.batch-selection { display: grid; gap: 8px; } .batch-selection .actions { flex-wrap: wrap; align-items: center; }
.file-checklist { display: grid; gap: 8px; max-height: 16rem; overflow: auto; min-width: 0; margin: 0; padding: 10px; border: var(--border-width) solid var(--c-border); border-radius: 6px; }
.file-checklist label { display: flex; align-items: baseline; overflow-wrap: anywhere; }
.file-checklist li { list-style: none; } .file-checklist strong { font-size: var(--text-label); }
</style>
