<script setup lang="ts">
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import { computed, onBeforeUnmount, ref, watch } from "vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import { useAuthStore } from "@/stores/auth";
import { IdentityApiError } from "@/api/identity";
import { networkGrantsApi } from "@/api/networkGrants";
import type { EgressGrantV1, NetworkRecipientV1, SourceVersionRefV1 } from "@shared/networkPolicy";
import type { EgressSourceChoiceV1 } from "@shared/networkGrantSelection";

const props = defineProps<{ kbId?: string }>();
const auth = useAuthStore();
const canManage = computed(() => auth.hasCapability("network.egress_grant.manage"));
const open = ref(false);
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
let controller = new AbortController();
let selectionRevision = 0;
const kind = computed(() => props.kbId ? "document" : "attachment");
const recipient = computed(() => recipients.value.find((item) => `${item.destination_id}:${item.destination_revision}` === recipientKey.value));
const labels: Record<string, string> = {
  answer: "回答", question_decompose: "问题拆解", query_rewrite: "问题改写", conversation_title: "会话标题",
  query_understanding: "问题理解", workspace_intent: "任务理解", attachment_analysis: "附件分析",
  knowledge_analysis: "知识分析", knowledge_base_rerank: "知识排序", knowledge_base_profile: "知识画像",
  document_rerank: "文档排序", embedding: "语义检索", ocr: "文字识别", web_search: "网页搜索",
};
const canCreate = computed(() => Boolean(canManage.value && !loading.value && !saving.value && source.value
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
async function createGrant(): Promise<void> {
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
watch([() => auth.identityRevision, () => props.kbId, canManage], () => { reset(); open.value = false; }, { flush: "sync" });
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
  <section v-if="canManage" class="egress-panel" aria-label="文件外发许可">
    <header><div><h3>文件外发许可</h3><p>按具体文件版本、接收服务和用途授权，后续版本需重新设置。</p></div><button type="button" :aria-expanded="open" @click="open = !open">{{ open ? '收起' : '管理许可' }}</button></header>
    <div v-if="open" class="egress-body">
      <p v-if="!kbId">这里管理单文件许可。企业附件预授权是独立依据；撤销单文件许可不等于停止全部外发。</p>
      <p v-if="error" role="alert">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
      <label v-if="!kbId">我的文件状态<AppSelect v-model="attachmentStatus" :disabled="loading || saving" :options="[{ value: 'uploaded', label: '原件已保存，待处理' }, { value: 'ready', label: '已处理就绪' }]" aria-label="我的文件状态" /></label>
      <label>文件<AppSelect v-model="sourceId" :disabled="loading || saving" :options="sources.map(item => ({ value: item.source_id, label: `${item.display_name} · ${item.scope_display_name}` }))" aria-label="授权文件" /></label>
      <div class="actions"><ConsoleRefreshButton :disabled="loading || saving" :loading="loading" @refresh="sourceId ? loadSelection() : loadSources()" /><button v-if="sourceCursor" type="button" :disabled="loading || saving" @click="loadSources(true)">更多文件</button></div>
      <p v-if="!loading && !sources.length">暂无可管理的文件。</p>
      <template v-if="source">
        <p class="version">当前文件版本：{{ source.version }}<br>内容指纹：{{ source.content_hash }}</p>
        <form class="grant-form" @submit.prevent="createGrant">
          <label>接收服务<AppSelect v-model="recipientKey" :disabled="loading || saving" :options="recipients.map(item => ({ value: `${item.destination_id}:${item.destination_revision}`, label: `${item.display_name} · ${item.service_host} · 版本 ${item.destination_revision}` }))" aria-label="接收服务" /></label>
          <label>用途<AppSelect v-model="purpose" :disabled="loading || saving" :options="(recipient?.purposes ?? []).map(item => ({ value: item, label: labels[item] ?? item }))" aria-label="外发用途" /></label>
          <label>授权原因<input v-model="reason" required maxlength="1000" :disabled="loading || saving" aria-label="授权原因"></label>
          <p>仅批准上述文件版本用于该用途。未设置期限，可随时撤销。</p>
          <button type="submit" :disabled="!canCreate">{{ saving ? '正在保存…' : '批准外发' }}</button>
        </form>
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
  </section>
</template>

<style scoped>
.egress-panel { margin-top: 20px; padding: 18px; border: 1px solid var(--c-border); border-radius: 12px; background: var(--c-surface); }
header { display: flex; align-items: center; justify-content: space-between; gap: 16px; } h3,p { margin: 0; } p,span { color: var(--c-text-muted); font-size: var(--text-caption); line-height: 1.7; } h3 { font-size: 15px; margin-bottom: 5px; }
.egress-body,.grant-form,.grant-list { display: grid; gap: 12px; margin-top: 16px; } label { display: grid; gap: 6px; font-size: var(--text-label); } input { padding: 9px; border: 1px solid var(--c-border); border-radius: 6px; color: var(--c-text); background: var(--c-surface); } button { padding: 7px 12px; border: 1px solid var(--c-border); border-radius: 6px; color: var(--c-text); background: var(--c-surface); cursor: pointer; } button:disabled { opacity: .5; cursor: default; }
.actions { display: flex; gap: 8px; } .version, .grant-list { overflow-wrap: anywhere; } .grant-list { padding: 0; list-style: none; } .grant-list li { display: grid; gap: 5px; padding-top: 12px; border-top: 1px solid var(--c-border); } .grant-list strong { font-size: var(--text-label); } .grant-list button,.grant-form button { justify-self: start; } [role="alert"] { color: var(--c-danger); }
</style>
