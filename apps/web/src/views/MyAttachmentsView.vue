<script setup lang="ts">
import { nextTick, onBeforeUnmount, reactive, ref, watch } from "vue";
import AppDatePicker from "@/components/ui/AppDatePicker.vue";
import SourceEgressGrants from "@/components/SourceEgressGrants.vue";
import { RouterLink } from "vue-router";
import type { ChatAttachmentAssetV1 } from "@/types/chatAttachments";
import { useAuthStore } from "@/stores/auth";
import { sessionsApi } from "@/api/sessions";
import type { SessionDTO } from "@/types/sessions";
import {
  deleteAttachmentAsset,
  fetchAttachmentAsset,
  getAttachmentCatalogCapability,
  listAttachmentAssets,
} from "@/api/attachmentAssets";
import {
  canPreviewAttachment,
  formatAttachmentSize,
  formatAttachmentTime,
} from "@/utils/attachmentPresentation";

const auth = useAuthStore();
const filters = reactive({ q: "", session_id: "", created_from: "", created_to: "", status: "" });
const items = ref<ChatAttachmentAssetV1[]>([]);
const sessionOptions = ref<SessionDTO[]>([]);
const enabled = ref<boolean | null>(null);
const loading = ref(false);
const error = ref("");
const notice = ref("");
const nextCursor = ref<string | null>(null);
const pages = ref<string[]>([""]);
const busyRef = ref("");
const preview = ref<{ item: ChatAttachmentAssetV1; url: string } | null>(null);
const dialog = ref<HTMLDialogElement | null>(null);
let lifetime = 0;
let requestRevision = 0;
let listController: AbortController | undefined;
let actionController: AbortController | undefined;
let returnFocus: HTMLElement | null = null;
let pdfWindow: Window | null = null;

function closePreview(): void {
  pdfWindow?.close();
  pdfWindow = null;
  dialog.value?.close();
  if (preview.value) URL.revokeObjectURL(preview.value.url);
  preview.value = null;
  returnFocus?.focus();
}

function invalidate(): void {
  lifetime++;
  requestRevision++;
  listController?.abort();
  actionController?.abort();
  closePreview();
  items.value = [];
  sessionOptions.value = [];
  enabled.value = null;
  error.value = notice.value = busyRef.value = "";
  loading.value = false;
  pages.value = [""];
  nextCursor.value = null;
}

async function load(reset = false): Promise<void> {
  if (reset) pages.value = [""];
  listController?.abort();
  const controller = new AbortController();
  listController = controller;
  const revision = ++requestRevision;
  const current = () => revision === requestRevision && !controller.signal.aborted;
  loading.value = true;
  error.value = "";
  try {
    const available = await getAttachmentCatalogCapability(controller.signal);
    if (!current()) return;
    enabled.value = available;
    if (!available) {
      items.value = [];
      nextCursor.value = null;
      closePreview();
      return;
    }
    const ownedSessions = await sessionsApi.list(undefined, undefined, controller.signal);
    if (!current()) return;
    sessionOptions.value = ownedSessions;
    const query: Record<string, string> = {
      ...filters,
      cursor: pages.value.at(-1) || "",
      limit: "20",
    };
    if (filters.created_from)
      query.created_from = new Date(`${filters.created_from}T00:00:00`).toISOString();
    if (filters.created_to) {
      const end = new Date(`${filters.created_to}T00:00:00`);
      end.setDate(end.getDate() + 1);
      query.created_to = end.toISOString();
    }
    const page = await listAttachmentAssets(query, controller.signal);
    if (!current()) return;
    items.value = page.items;
    nextCursor.value = page.next_cursor;
    if (!items.value.length && pages.value.length > 1) {
      pages.value.pop();
      await load();
    }
  } catch (caught) {
    if (current()) {
      items.value = [];
      error.value = caught instanceof Error ? caught.message : "附件加载失败";
    }
  } finally {
    if (current()) loading.value = false;
  }
}

async function act(
  item: ChatAttachmentAssetV1,
  kind: "preview" | "download" | "delete",
): Promise<void> {
  if (busyRef.value) return;
  if (
    kind === "delete" &&
    !window.confirm(`确定删除“${item.file_name}”吗？原会话将无法继续使用此附件。`)
  )
    return;
  const generation = lifetime;
  const controller = new AbortController();
  actionController = controller;
  const popup =
    kind === "preview" && item.content_type === "application/pdf"
      ? window.open("about:blank", "_blank")
      : null;
  if (popup) popup.opener = null;
  controller.signal.addEventListener("abort", () => popup?.close(), { once: true });
  const current = () => generation === lifetime && !controller.signal.aborted;
  busyRef.value = item.attachment_ref;
  error.value = notice.value = "";
  returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  try {
    if (kind === "delete") {
      const complete = await deleteAttachmentAsset(item.attachment_ref, controller.signal);
      if (!current()) return;
      if (preview.value?.item.attachment_ref === item.attachment_ref) closePreview();
      notice.value = complete ? "附件已删除" : "已移除，文件清理待完成";
      await load();
    } else {
      const blob = await fetchAttachmentAsset(
        item.attachment_ref,
        controller.signal,
        kind === "preview",
      );
      if (!current()) return;
      const url = URL.createObjectURL(blob);
      if (kind === "preview") {
        closePreview();
        preview.value = { item, url };
        if (popup) {
          pdfWindow = popup;
          popup.location.replace(url);
        } else {
          await nextTick();
          if (current()) dialog.value?.showModal();
        }
      } else {
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = item.file_name;
        anchor.click();
        URL.revokeObjectURL(url);
      }
    }
  } catch (caught) {
    popup?.close();
    if (current()) {
      closePreview();
      error.value = caught instanceof Error ? caught.message : "附件操作失败";
    }
  } finally {
    if (current()) busyRef.value = "";
  }
}

function turnPage(forward: boolean): void {
  if (loading.value) return;
  if (forward && nextCursor.value) pages.value.push(nextCursor.value);
  else if (!forward && pages.value.length > 1) pages.value.pop();
  else return;
  void load();
}

watch(
  () => auth.identityRevision,
  () => {
    invalidate();
    Object.assign(filters, { q: "", session_id: "", created_from: "", created_to: "", status: "" });
    if (auth.isAuthenticated) void load(true);
  },
  { immediate: true, flush: "sync" },
);
onBeforeUnmount(invalidate);
</script>

<template>
  <main class="attachments-page">
    <header class="page-heading">
      <div>
        <p class="eyebrow">个人工作区</p>
        <h1>我的附件</h1>
        <p>仅显示现存会话的附件，删除会话会同时删除附件。</p>
      </div>
      <RouterLink to="/dialogue">返回对话</RouterLink>
    </header>
    <SourceEgressGrants />
    <form v-if="enabled !== false" class="filters" @submit.prevent="load(true)">
      <label class="filename">文件名<input
        v-model="filters.q"
        maxlength="200"
        placeholder="查找上传的文件"
        type="search"
      ></label>
      <label>来源会话<AppSelect
        v-model="filters.session_id"
        :options="[
          { value: '', label: '全部会话' },
          ...sessionOptions.map((session) => ({
            value: session.session_id,
            label: session.title || '未命名会话',
          })),
        ]"
        aria-label="来源会话"
      /></label>
      <label>开始日期<AppDatePicker v-model="filters.created_from" aria-label="开始日期" /></label>
      <label>结束日期<AppDatePicker v-model="filters.created_to" aria-label="结束日期" /></label>
      <label>状态<AppSelect
        v-model="filters.status"
        :options="[
          { value: '', label: '全部' },
          { value: 'ready', label: '可用' },
          { value: 'unavailable', label: '文件不可用' },
        ]"
        aria-label="附件状态"
      /></label>
      <button type="submit" :disabled="loading">查找</button>
    </form>
    <p v-if="notice" role="status" class="notice">{{ notice }}</p>
    <div v-if="error" role="alert" class="state error">
      {{ error }} <button @click="load()">重试</button>
    </div>
    <p v-if="enabled === false" class="state">附件中心尚未启用，可返回对话管理当前会话的附件。</p>
    <p v-else-if="loading" role="status" class="state">正在加载附件…</p>
    <p v-else-if="!error && !items.length" class="state">
      {{
        Object.values(filters).some(Boolean)
          ? "没有找到匹配的附件"
          : "还没有附件，在对话中上传后可在这里查找"
      }}
    </p>
    <div v-else-if="items.length" class="table-wrap">
      <table>
        <caption class="sr-only">
          现存会话中的个人附件
        </caption>
        <thead>
          <tr>
            <th scope="col">文件</th>
            <th scope="col">来源会话</th>
            <th scope="col">上传时间</th>
            <th scope="col">状态</th>
            <th scope="col">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in items" :key="item.attachment_ref">
            <td>
              <strong>{{ item.file_name }}</strong><small>{{ formatAttachmentSize(item.size_bytes) }} ·
                {{ item.file_name.split(".").pop()?.toUpperCase() || "文件" }}</small>
            </td>
            <td>
              <button
                class="session-filter"
                @click="
                  filters.session_id = item.source_session_id;
                  load(true);
                "
              >
                {{ item.source_session_title }}
              </button>
            </td>
            <td>{{ formatAttachmentTime(item.created_at) }}</td>
            <td>
              <span :class="['badge', { unavailable: item.status !== 'ready' }]">{{
                item.status === "ready" ? "可用" : "文件不可用"
              }}</span>
            </td>
            <td class="actions">
              <button
                v-if="canPreviewAttachment(item)"
                :disabled="!!busyRef || item.status !== 'ready'"
                @click="act(item, 'preview')"
              >
                预览
              </button>
              <button
                :disabled="!!busyRef || item.status !== 'ready'"
                @click="act(item, 'download')"
              >
                下载
              </button>
              <button class="danger" :disabled="!!busyRef" @click="act(item, 'delete')">
                删除
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <nav
      v-if="enabled && (items.length || pages.length > 1)"
      class="pagination"
      aria-label="附件分页"
    >
      <button :disabled="loading || pages.length < 2" @click="turnPage(false)">上一页</button><span>第 {{ pages.length }} 页</span>
      <button :disabled="loading || !nextCursor" @click="turnPage(true)">下一页</button>
    </nav>
    <dialog
      ref="dialog"
      class="preview"
      aria-labelledby="preview-title"
      @cancel.prevent="closePreview"
    >
      <template v-if="preview">
        <header>
          <h2 id="preview-title">{{ preview.item.file_name }}</h2>
          <button @click="closePreview">关闭预览</button>
        </header>
        <img
          v-if="preview.item.source_type === 'image'"
          :src="preview.url"
          :alt="preview.item.file_name"
        >
        <iframe
          v-if="
            preview.item.source_type !== 'image' && preview.item.content_type !== 'application/pdf'
          "
          :src="preview.url"
          :title="preview.item.file_name"
          sandbox=""
          referrerpolicy="no-referrer"
        />
        <p v-if="preview.item.content_type === 'application/pdf'">
          <a :href="preview.url" target="_blank" rel="noopener noreferrer">在新窗口打开 PDF</a>
        </p>
      </template>
    </dialog>
  </main>
</template>

<style scoped>
.attachments-page {
  width: 100%;
  max-width: var(--workspace-content-max);
  margin: 0 auto;
  padding: var(--workspace-pad-y) var(--workspace-pad-x);
  color: var(--c-text);
}
.page-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  margin-bottom: 28px;
}
.page-heading > a {
  white-space: nowrap;
}
.eyebrow {
  color: var(--c-brand-link);
  font-size: var(--text-caption);
  letter-spacing: 0.12em;
  margin: 0 0 8px;
}
h1 {
  font-size: 28px;
  margin: 0 0 10px;
}
.page-heading p:last-child {
  color: var(--c-text-sub);
  margin: 0;
}
a {
  color: var(--c-brand-link);
}
.filters {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: 12px;
  padding: 18px;
  background: var(--c-surface-2);
  border-radius: 12px;
}
.filters input,
.filters > button,
.filters :deep(.app-select__trigger),
.filters :deep(.date-picker__trigger) {
  height: 40px;
  min-height: 40px;
  padding-block: 0;
}
label {
  display: grid;
  gap: 7px;
  font-size: var(--text-caption);
}
.filename {
  flex: 1;
  min-width: 180px;
}
input,
button {
  font: inherit;
  border: 1px solid var(--c-border-strong);
  border-radius: 6px;
  padding: 9px 12px;
  background: var(--c-surface);
  color: inherit;
}
button {
  cursor: pointer;
}
button:disabled {
  opacity: 0.45;
  cursor: default;
}
button:focus-visible,
input:focus-visible,
a:focus-visible {
  outline: var(--focus-outline);
  outline-offset: 3px;
}
.filters button {
  background: var(--c-brand);
  color: var(--c-on-brand);
}
.table-wrap {
  overflow-x: auto;
  margin-top: 24px;
}
table {
  border-collapse: collapse;
  width: 100%;
  text-align: left;
  font-size: var(--text-label);
}
th {
  color: var(--c-text-sub);
  font-size: var(--text-caption);
  font-weight: var(--weight-medium);
}
th,
td {
  padding: 17px 12px;
  border-bottom: 1px solid var(--c-border);
}
td strong {
  display: block;
  overflow-wrap: anywhere;
}
small {
  display: block;
  color: var(--c-text-muted);
  font-size: var(--text-caption);
  margin-top: 6px;
}
.actions {
  white-space: nowrap;
}
.actions button {
  padding: 6px 8px;
  margin-right: 5px;
}
.danger {
  color: var(--c-danger);
}
.session-filter {
  border: 0;
  padding: 0;
  color: var(--c-brand-link);
  background: transparent;
  text-align: left;
}
.badge {
  display: inline-block;
  color: var(--c-success);
  background: var(--c-success-soft);
  padding: 4px 8px;
  border-radius: 5px;
  white-space: nowrap;
}
.badge.unavailable {
  color: var(--c-warning);
  background: var(--c-warning-soft);
}
.state {
  padding: 40px 16px;
  text-align: center;
  color: var(--c-text-sub);
}
.error {
  color: var(--c-danger);
}
.notice {
  padding: 12px;
  background: var(--c-success-soft);
}
.pagination {
  display: flex;
  justify-content: end;
  align-items: center;
  gap: 16px;
  margin-top: 20px;
  font-size: var(--text-caption);
}
.preview {
  width: min(1000px, 90vw);
  border: 1px solid var(--c-border-strong);
  background: var(--c-surface);
  color: var(--c-text);
  border-radius: 12px;
  padding: 20px;
}
.preview::backdrop {
  background: rgb(20 24 28 / 80%);
}
.preview header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 12px;
}
.preview h2 {
  font-size: 17px;
  overflow-wrap: anywhere;
}
.preview img {
  display: block;
  max-width: 100%;
  max-height: 72vh;
  margin: auto;
}
.preview iframe {
  width: 100%;
  height: 70vh;
  border: 0;
}
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
}
@media (max-width: 760px) {
  .attachments-page {
    padding: 20px 14px;
  }
  .page-heading {
    align-items: start;
  }
  .filters label {
    flex: 1;
    min-width: 130px;
  }
  thead {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }
  table,
  tbody,
  tr,
  td {
    display: block;
  }
  tr {
    padding: 16px 10px;
    border-bottom: 1px solid var(--c-border);
  }
  td {
    padding: 6px 0;
    border: 0;
  }
  td:nth-child(2)::before {
    content: "来源会话：";
    color: var(--c-text-sub);
  }
  td:nth-child(3)::before {
    content: "上传时间：";
    color: var(--c-text-sub);
  }
  .actions {
    display: flex;
    gap: 8px;
  }
}
</style>
