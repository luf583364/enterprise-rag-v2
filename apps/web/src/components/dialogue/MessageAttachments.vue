<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { ChevronRight, Download, X } from "@lucide/vue";
import { ChatAttachmentApiError, fetchChatAttachment, fetchChatAttachmentPreview } from "@/api/chatAttachments";
import { useAuthStore } from "@/stores/auth";
import type { ChatAttachmentItem } from "@/types/chatAttachments";

import AttachmentThumbnail from "./AttachmentThumbnail.vue";
import { attachmentFormat, saveAttachmentBlob } from "@/utils/attachmentPresentation";

const props = defineProps<{ sessionId: string; refs: string[]; items: ChatAttachmentItem[] }>();
const auth = useAuthStore();
const root = ref<HTMLElement>();
const visible = ref(false);
const urls = ref<Record<string, string>>({});
const errors = ref<Record<string, boolean>>({});
const excerpts = ref<Record<string, string>>({});
const selected = ref<{ url?: string; text?: string; name: string } | null>(null);
const dialog = ref<HTMLDialogElement>();
const downloading = ref<Record<string, boolean>>({});
const unavailable = ref<Record<string, boolean>>({});
const downloadError = ref("");
const entries = computed(() => props.refs.map(ref => {
  const item = props.items.find(item => item.attachment_ref === ref);
  const format = attachmentFormat(item?.file_name ?? "", item?.content_type, item?.source_type);
  const action = cardAction(ref, format.kind);
  const label = action === "预览" ? (format.kind === "image" ? "预览图片" : "预览文档") : action;
  return { ref, item, format, action, label };
}));
let observer: IntersectionObserver | undefined;
let controller: AbortController | undefined;
function clear(): void {
  controller?.abort();
  dialog.value?.close();
  selected.value = null;
  Object.values(urls.value).forEach(url => URL.revokeObjectURL(url));
  urls.value = {};
  excerpts.value = {};
  errors.value = {};
  downloading.value = {};
  unavailable.value = {};
  downloadError.value = "";
}
watch([visible, () => props.sessionId, () => props.refs, () => props.items, () => auth.identityRevision], () => {
  clear();
  if (!visible.value || !props.sessionId) return;
  const request = new AbortController();
  controller = request;
  for (const { ref, item, format } of entries.value) {
    if (!item || format.kind === "archive" || format.kind === "other") continue;
    if (item.source_type !== "image") {
      void fetchChatAttachmentPreview(props.sessionId, ref, auth.normalizedApiKey, request.signal).then(text => {
        if (!request.signal.aborted) excerpts.value[ref] = text;
      }).catch(error => {
        if (!request.signal.aborted) markError(ref, error);
      });
      continue;
    }
    void fetchChatAttachment(props.sessionId, ref, auth.normalizedApiKey, request.signal).then(blob => {
      if (request.signal.aborted) return;
      if (!["image/png", "image/jpeg"].includes(blob.type)) throw new Error("Unsupported image");
      urls.value = { ...urls.value, [ref]: URL.createObjectURL(blob) };
    }).catch(error => {
      if (!request.signal.aborted) markError(ref, error);
    });
  }
}, { immediate: true, flush: "sync" });
onMounted(() => {
  observer = new IntersectionObserver(entries => {
    if (entries.some(entry => entry.isIntersecting)) { visible.value = true; observer?.disconnect(); }
  }, { rootMargin: "200px" });
  if (root.value) observer.observe(root.value);
});
onBeforeUnmount(() => { observer?.disconnect(); clear(); });
function markError(ref: string, error: unknown): void {
  errors.value[ref] = true;
  if (error instanceof ChatAttachmentApiError && [401, 403, 404, 410].includes(error.status)) unavailable.value[ref] = true;
}
function cardAction(ref: string, kind: string): string {
  if (unavailable.value[ref]) return "不可用";
  if (downloading.value[ref]) return "下载中…";
  if (!errors.value[ref] && (urls.value[ref] || excerpts.value[ref])) return "预览";
  if (kind === "archive" || kind === "other" || errors.value[ref] || ref in excerpts.value) return "下载";
  return "读取中…";
}
async function activate(item: ChatAttachmentItem, action: string): Promise<void> {
  const ref = item.attachment_ref;
  if (action === "预览") return preview(ref, item.file_name);
  const signal = controller?.signal;
  if (action !== "下载" || !signal || signal.aborted) return;
  downloading.value[ref] = true;
  downloadError.value = "";
  try {
    const blob = await fetchChatAttachment(props.sessionId, ref, auth.normalizedApiKey, signal);
    if (!signal.aborted) saveAttachmentBlob(blob, item.file_name);
  } catch (error) {
    if (!signal.aborted) {
      markError(ref, error);
      downloadError.value = item.file_name + " 下载失败。";
    }
  } finally {
    if (!signal.aborted) downloading.value[ref] = false;
  }
}
function preview(ref: string, name: string): void {
  if (!urls.value[ref] && !excerpts.value[ref]) return;
  selected.value = { url: urls.value[ref], text: excerpts.value[ref], name };
  dialog.value?.showModal();
}
</script>

<template>
  <div ref="root" class="message-attachments" aria-label="这条提问的附件">
    <template v-for="entry in entries" :key="entry.ref">
      <button v-if="entry.item" type="button" class="message-file"
        :title="entry.item.file_name" :aria-label="entry.label + ' ' + entry.item.file_name"
        :disabled="!['预览', '下载'].includes(entry.action)"
        @click="activate(entry.item, entry.action)">
        <AttachmentThumbnail :format="entry.format" :src="errors[entry.ref] ? undefined : urls[entry.ref]"
          @image-error="errors[entry.ref] = true" />
        <span class="file-copy">
          <strong>{{ entry.item.file_name }}</strong>
          <span v-if="excerpts[entry.ref]" class="file-excerpt">{{ excerpts[entry.ref].slice(0, 220) }}</span>
          <span class="file-bottom">
            <span>{{ entry.format.label }}</span>
            <span class="file-action">{{ entry.action }}
              <ChevronRight v-if="entry.action === '预览'" :size="14" />
              <Download v-else-if="entry.action === '下载'" :size="13" />
            </span>
          </span>
        </span>
      </button>
      <span v-else>附件已移除或不可访问</span>
    </template>
    <span v-if="downloadError" role="alert">{{ downloadError }}</span>
    <Teleport to="body">
      <dialog ref="dialog" class="message-image-preview" :aria-label="selected?.url ? '图片预览' : '文档预览'" @click.self="dialog?.close()" @close="selected = null">
        <header><strong>{{ selected?.name }}</strong><button type="button" aria-label="关闭预览" @click="dialog?.close()"><X :size="20" /></button></header>
        <img v-if="selected?.url" :src="selected.url" :alt="selected.name">
        <div v-else-if="selected" class="document-reading">{{ selected.text }}</div>
      </dialog>
    </Teleport>
  </div>
</template>

<style scoped>
.message-attachments { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 10px; margin-bottom: 12px; }
.message-file { box-sizing: border-box; display: grid; grid-template-columns: 56px minmax(0, 1fr); align-items: center; gap: 14px; width: 360px; max-width: 100%; min-width: 0; min-height: 110px; padding: 16px; border: var(--border-width) solid var(--c-border); border-radius: 12px; background: var(--c-surface, #fffdfa); color: var(--c-text); text-align: start; cursor: pointer; }
.message-file:enabled:hover { border-color: var(--c-text-sub); }
.message-file:disabled { cursor: default; }
.message-file:focus-visible, .message-image-preview button:focus-visible { outline: var(--focus-outline); outline-offset: 3px; }
.file-copy { align-self: stretch; display: grid; grid-template-rows: auto 1fr auto; align-items: start; gap: 4px; min-width: 0; }
.file-copy strong, .file-excerpt { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.file-copy strong { font-size: 14px; font-weight: 500; line-height: 1.4; }
.file-excerpt, .file-bottom { font-size: 12px; line-height: 1.5; color: var(--c-text-sub); }
.file-bottom { grid-row: 3; display: flex; gap: 6px; justify-content: space-between; align-items: end; }
.file-action { display: inline-flex; align-items: center; gap: 3px; white-space: nowrap; color: var(--c-text); }
.document-reading { white-space: pre-wrap; overflow-wrap: anywhere; max-height: 70vh; overflow: auto; line-height: 1.75; padding: 12px; }
.message-image-preview { width: min(1100px, 90vw); max-height: 90vh; border: var(--border-width) solid var(--c-border); border-radius: var(--r-lg); padding: 20px; background: var(--c-surface); color: var(--c-text); }
.message-image-preview::backdrop { background: rgb(20 24 22 / 48%); }
.message-image-preview header { display: flex; align-items: center; justify-content: space-between; gap: 20px; margin-bottom: 16px; }
.message-image-preview strong { overflow-wrap: anywhere; }
.message-image-preview button { display: grid; place-items: center; flex: none; width: 36px; height: 36px; border: 0; border-radius: var(--r-sm); background: transparent; color: inherit; cursor: pointer; }
.message-image-preview > img { display: block; max-width: 100%; max-height: 72vh; margin: auto; object-fit: contain; }
</style>
