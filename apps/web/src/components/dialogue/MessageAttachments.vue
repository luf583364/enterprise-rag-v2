<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { Image, Paperclip, X } from "@lucide/vue";
import { fetchChatAttachment } from "@/api/chatAttachments";
import { useAuthStore } from "@/stores/auth";
import type { ChatAttachmentItem } from "@/types/chatAttachments";

const props = defineProps<{ sessionId: string; refs: string[]; items: ChatAttachmentItem[] }>();
const auth = useAuthStore();
const root = ref<HTMLElement>();
const visible = ref(false);
const urls = ref<Record<string, string>>({});
const errors = ref<Record<string, boolean>>({});
const selected = ref<{ url: string; name: string } | null>(null);
const dialog = ref<HTMLDialogElement>();
const entries = computed(() => props.refs.map(ref => ({ ref, item: props.items.find(item => item.attachment_ref === ref) })));
let observer: IntersectionObserver | undefined;
let controller: AbortController | undefined;
function clear(): void {
  controller?.abort();
  dialog.value?.close();
  selected.value = null;
  Object.values(urls.value).forEach(url => URL.revokeObjectURL(url));
  urls.value = {};
  errors.value = {};
}
watch([visible, () => props.sessionId, () => props.refs, () => props.items, () => auth.identityRevision], () => {
  clear();
  if (!visible.value || !props.sessionId) return;
  const request = new AbortController();
  controller = request;
  for (const { ref, item } of entries.value) {
    if (item?.source_type !== "image") continue;
    void fetchChatAttachment(props.sessionId, ref, auth.normalizedApiKey, request.signal).then(blob => {
      if (request.signal.aborted) return;
      if (!["image/png", "image/jpeg"].includes(blob.type)) throw new Error("Unsupported image");
      urls.value = { ...urls.value, [ref]: URL.createObjectURL(blob) };
    }).catch(() => {
      if (!request.signal.aborted) errors.value = { ...errors.value, [ref]: true };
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
function preview(ref: string, name: string): void {
  if (!urls.value[ref]) return;
  selected.value = { url: urls.value[ref], name };
  dialog.value?.showModal();
}
</script>

<template>
  <div ref="root" class="message-attachments" aria-label="这条提问的附件">
    <template v-for="entry in entries" :key="entry.ref">
      <button
        v-if="entry.item?.source_type === 'image'" class="message-image" type="button"
        :disabled="!urls[entry.ref] || errors[entry.ref]" :aria-label="`预览图片 ${entry.item.file_name}`"
        @click="preview(entry.ref, entry.item.file_name)"
      >
        <img
          v-if="urls[entry.ref] && !errors[entry.ref]" :src="urls[entry.ref]" :alt="entry.item.file_name"
          @error="errors = { ...errors, [entry.ref]: true }"
        >
        <span v-else><Image :size="22" />{{ errors[entry.ref] ? '图片不可用' : '正在读取图片' }}</span>
      </button>
      <span v-else class="message-file"><Paperclip :size="16" />{{ entry.item?.file_name || '附件已移除或不可访问' }}</span>
    </template>
    <Teleport to="body">
      <dialog ref="dialog" class="message-image-preview" aria-label="图片预览" @click.self="dialog?.close()" @close="selected = null">
        <header><strong>{{ selected?.name }}</strong><button type="button" aria-label="关闭图片预览" @click="dialog?.close()"><X :size="20" /></button></header>
        <img v-if="selected" :src="selected.url" :alt="selected.name">
      </dialog>
    </Teleport>
  </div>
</template>

<style scoped>
.message-attachments { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 10px; margin-bottom: 12px; }
.message-image { display: grid; place-items: center; flex: none; width: 120px; height: 96px; overflow: hidden; border: 1px solid var(--c-border); border-radius: var(--r-md); padding: 3px; background: var(--c-surface-soft); color: var(--c-text-sub); cursor: pointer; }
.message-image img { width: 100%; height: 100%; object-fit: contain; }
.message-image span { display: grid; justify-items: center; gap: 8px; font-size: var(--text-caption); }
.message-image:disabled { cursor: default; }
.message-image:focus-visible, .message-image-preview button:focus-visible { outline: 2px solid var(--c-brand); outline-offset: 3px; }
.message-file { display: inline-flex; align-items: center; gap: 6px; color: var(--c-text-sub); font-size: var(--text-caption); }
.message-image-preview { width: min(1100px, 90vw); max-height: 90vh; border: 1px solid var(--c-border); border-radius: var(--r-lg); padding: 20px; background: var(--c-surface); color: var(--c-text); }
.message-image-preview::backdrop { background: rgb(20 24 22 / 48%); }
.message-image-preview header { display: flex; align-items: center; justify-content: space-between; gap: 20px; margin-bottom: 16px; }
.message-image-preview strong { overflow-wrap: anywhere; }
.message-image-preview button { display: grid; place-items: center; flex: none; width: 36px; height: 36px; border: 0; border-radius: var(--r-sm); background: transparent; color: inherit; cursor: pointer; }
.message-image-preview > img { display: block; max-width: 100%; max-height: 72vh; margin: auto; object-fit: contain; }
</style>
