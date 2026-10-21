<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from "vue";
import { RouterLink } from "vue-router";
import "@/styles/floatingDrawer.css";
import { useAuthStore } from "@/stores/auth";
import { getAttachmentCatalogCapability } from "@/api/attachmentAssets";
import { canPreviewAttachment as canPreview, formatAttachmentSize as formatSize, formatAttachmentTime as formatUploadedAt } from "@/utils/attachmentPresentation";
import {
  Download,
  ExternalLink,
  FileSpreadsheet,
  FileText,
  Image,
  Paperclip,
  RefreshCw,
  Trash2,
  X,
} from "@lucide/vue";

import type { ChatAttachmentItem } from "@/types/chatAttachments";

const props = defineProps<{
  open: boolean;
  items: ChatAttachmentItem[];
  loading: boolean;
  error: string;
  deletingRef: string | null;
}>();

const emit = defineEmits<{
  close: [];
  retry: [];
  preview: [item: ChatAttachmentItem];
  download: [item: ChatAttachmentItem];
  remove: [item: ChatAttachmentItem];
}>();

const drawerRef = ref<HTMLElement | null>(null);
let returnFocus: HTMLElement | null = null;

watch(
  () => props.open,
  async (open) => {
    if (!open) {
      returnFocus?.focus();
      return;
    }
    returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    await nextTick();
    drawerRef.value?.focus();
  },
  { immediate: true },
);

function containTab(event: KeyboardEvent): void {
  const controls = [...(drawerRef.value?.querySelectorAll<HTMLElement>('button:not(:disabled), a[href]') ?? [])]
    .filter(element => element.getClientRects().length);
  const first = controls[0];
  const last = controls.at(-1);
  if (event.shiftKey && (document.activeElement === first || document.activeElement === drawerRef.value)) {
    event.preventDefault();
    last?.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first?.focus();
  }
}

function requestDelete(item: ChatAttachmentItem): void {
  const confirmed = window.confirm(
    `确定删除附件“${item.file_name}”吗？删除后将无法在本会话中再次使用。`,
  );
  if (confirmed) emit("remove", item);
}

function fileIcon(item: ChatAttachmentItem) {
  if (item.source_type === "image") return Image;
  if (item.file_name.toLowerCase().endsWith(".xlsx")) return FileSpreadsheet;
  return FileText;
}

const auth = useAuthStore();
const catalogEnabled = ref(false);
let catalogController: AbortController | undefined;
watch([() => props.open, () => auth.identityRevision], async ([open]) => {
  catalogController?.abort();
  catalogEnabled.value = false;
  if (!open) return;
  const controller = new AbortController();
  catalogController = controller;
  try {
    const enabled = await getAttachmentCatalogCapability(controller.signal);
    if (!controller.signal.aborted) catalogEnabled.value = enabled;
  } catch { /* The current-session drawer remains available without the catalog. */ }
}, { immediate: true, flush: "sync" });
onBeforeUnmount(() => catalogController?.abort());
</script>

<template>
  <Teleport to="body">
    <div
      v-if="open"
      class="attachment-drawer-layer workspace-drawer-backdrop"
      role="presentation"
      @click.self="emit('close')"
    >
      <aside
        ref="drawerRef"
        class="attachment-drawer workspace-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="session-attachment-title"
        tabindex="-1"
        @keydown.esc="emit('close')"
        @keydown.tab="containTab"
      >
        <header class="drawer-header workspace-drawer-header">
          <div class="drawer-title">
            <span class="title-icon" aria-hidden="true">
              <Paperclip :size="18" :stroke-width="1.8" />
            </span>
            <div>
              <h2 id="session-attachment-title">会话附件</h2>
              <p>仅显示当前账号在本会话上传的文件</p>
            </div>
          </div>
          <button type="button" class="workspace-drawer-close" aria-label="关闭会话附件" title="关闭会话附件" @click="emit('close')">
            <X :size="18" />
          </button>
        </header>

        <RouterLink v-if="catalogEnabled" to="/attachments" class="catalog-link" @click="emit('close')">我的附件</RouterLink>
        <div class="drawer-summary">
          <span>{{ items.length }} 个文件</span>
          <span>随会话保留</span>
        </div>

        <div class="drawer-content">
          <div v-if="loading" class="drawer-state" role="status">
            <RefreshCw class="spinning" :size="20" />
            <strong>正在加载附件</strong>
            <span>正在读取本会话的文件记录…</span>
          </div>

          <div v-else-if="error" class="drawer-state error-state" role="alert">
            <strong>附件暂时无法加载</strong>
            <span>{{ error }}</span>
            <button type="button" class="secondary-button" @click="emit('retry')">
              <RefreshCw :size="15" />
              重新加载
            </button>
          </div>

          <div v-else-if="!items.length" class="drawer-state">
            <span class="empty-icon" aria-hidden="true">
              <Paperclip :size="22" />
            </span>
            <strong>本会话还没有附件</strong>
            <span>从输入框左下角上传图片、PDF、Word 或 Excel 文件。</span>
          </div>

          <ul v-else class="attachment-list">
            <li v-for="item in items" :key="item.attachment_ref" class="attachment-item">
              <span class="file-icon" aria-hidden="true">
                <component :is="fileIcon(item)" :size="19" :stroke-width="1.75" />
              </span>
              <div class="file-copy">
                <strong :title="item.file_name">{{ item.file_name }}</strong>
                <span>
                  {{ formatSize(item.size_bytes) }}
                  <i aria-hidden="true">·</i>
                  {{ formatUploadedAt(item.created_at) }}
                </span>
                <small v-if="item.content_truncated">分析文本较长，已按安全上限截取</small>
              </div>
              <div class="file-actions">
                <button
                  v-if="canPreview(item)"
                  type="button"
                  class="icon-button"
                  :aria-label="`查看 ${item.file_name}`"
                  title="查看"
                  @click="emit('preview', item)"
                >
                  <ExternalLink :size="16" />
                </button>
                <button
                  type="button"
                  class="icon-button"
                  :aria-label="`下载 ${item.file_name}`"
                  title="下载"
                  @click="emit('download', item)"
                >
                  <Download :size="16" />
                </button>
                <button
                  type="button"
                  class="icon-button danger"
                  :disabled="deletingRef === item.attachment_ref"
                  :aria-label="`删除 ${item.file_name}`"
                  :title="deletingRef === item.attachment_ref ? '正在删除' : '删除'"
                  @click="requestDelete(item)"
                >
                  <RefreshCw
                    v-if="deletingRef === item.attachment_ref"
                    class="spinning"
                    :size="16"
                  />
                  <Trash2 v-else :size="16" />
                </button>
              </div>
            </li>
          </ul>
        </div>
      </aside>
    </div>
  </Teleport>
</template>

<style scoped>
.attachment-drawer-layer {
  animation: drawer-backdrop-in var(--motion-standard) ease both;
}

.attachment-drawer {
  outline: 0;
  animation: drawer-panel-in 200ms ease both;
}

.catalog-link { flex: none; padding: 10px 20px; font-size: var(--text-label); color: var(--c-brand); }

.drawer-title {
  display: flex;
  align-items: flex-start;
  gap: 11px;
}

.title-icon,
.empty-icon {
  display: grid;
  place-items: center;
  flex: none;
  width: 34px;
  height: 34px;
  border-radius: var(--r-lg);
  background: var(--c-brand-soft);
  color: var(--c-brand);
}

.drawer-title h2,
.drawer-title p {
  margin: 0;
}

.drawer-title h2 {
  color: var(--c-text);
  font-size: 17px;
  line-height: 1.35;
}

.drawer-title p {
  margin-top: 3px;
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}

.drawer-summary {
  display: flex;
  flex: none;
  justify-content: space-between;
  gap: var(--sp-3);
  border-bottom: 1px solid var(--c-border);
  background: rgba(255, 254, 250, 0.78);
  color: var(--c-text-muted);
  padding: 9px 18px;
  font-size: var(--text-caption);
}

.drawer-content {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
  padding: var(--drawer-content-padding);
}

.drawer-state {
  min-height: 240px;
  display: grid;
  place-content: center;
  justify-items: center;
  gap: 8px;
  color: var(--c-text-sub);
  padding: var(--sp-6);
  text-align: center;
}

.drawer-state strong {
  color: var(--c-text);
  font-size: var(--text-body);
}

.drawer-state span {
  max-width: 280px;
  font-size: var(--text-caption);
  line-height: 1.65;
}

.error-state {
  color: var(--c-danger);
}

.attachment-list {
  display: grid;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.attachment-item {
  display: grid;
  grid-template-columns: 38px minmax(0, 1fr) auto;
  align-items: center;
  gap: 10px;
  border: 1px solid var(--c-border);
  border-radius: var(--r-lg);
  background: var(--c-surface-soft);
  padding: 11px;
}

.attachment-item:hover {
  border-color: rgba(47, 109, 85, 0.22);
  background: var(--c-surface);
  box-shadow: var(--panel-shadow-soft);
}

.file-icon {
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  border-radius: var(--r-lg);
  background: var(--c-brand-soft);
  color: var(--c-brand);
}

.file-copy {
  min-width: 0;
  display: grid;
  gap: 2px;
}

.file-copy strong {
  overflow: hidden;
  color: var(--c-text);
  font-size: var(--text-label);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file-copy span,
.file-copy small {
  color: var(--c-text-muted);
  font-size: var(--text-caption);
  font-style: normal;
}

.file-copy i {
  margin: 0 3px;
  font-style: normal;
}

.file-copy small {
  color: var(--c-warning);
}

.file-actions {
  display: flex;
  align-items: center;
  gap: 4px;
}

.icon-button,
.secondary-button {
  border: 1px solid var(--c-border);
  background: var(--c-surface-soft);
  color: var(--c-brand);
}

.icon-button {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border-radius: 8px;
}

.icon-button:hover:not(:disabled),
.secondary-button:hover:not(:disabled) {
  border-color: rgba(47, 109, 85, 0.24);
  background: var(--c-brand-soft);
}

.icon-button.danger {
  color: var(--c-danger);
}

.icon-button.danger:hover:not(:disabled) {
  border-color: rgba(159, 63, 50, 0.22);
  background: var(--c-danger-soft);
}

.secondary-button {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  margin-top: 7px;
  border-radius: var(--r-lg);
  padding: 7px 11px;
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.spinning {
  animation: spin 900ms linear infinite;
}

@keyframes drawer-backdrop-in {
  from {
    opacity: 0;
  }
}

@keyframes drawer-panel-in {
  from {
    opacity: 0;
    transform: translateX(18px);
  }
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 560px) {
  .attachment-item {
    grid-template-columns: 36px minmax(0, 1fr);
  }

  .file-actions {
    grid-column: 2;
    justify-content: flex-end;
  }
}

@media (prefers-reduced-motion: reduce) {
  .attachment-drawer-layer,
  .attachment-drawer,
  .spinning {
    animation: none;
  }
}
</style>
