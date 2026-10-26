<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from "vue";
import { X } from "@lucide/vue";
import "@/styles/floatingDrawer.css";

defineProps<{ title: string; subtitle: string }>();
const emit = defineEmits<{ close: [] }>();
const dialog = ref<HTMLDialogElement | null>(null);
onMounted(() => dialog.value?.showModal());
onBeforeUnmount(() => dialog.value?.close());

function containTab(event: KeyboardEvent): void {
  const controls = dialog.value?.querySelectorAll<HTMLElement>('button, [tabindex="0"]');
  const first = controls?.[0];
  const last = controls?.[controls.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault(); last?.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault(); first?.focus();
  }
}
</script>

<template>
  <dialog ref="dialog" class="workspace-drawer hub-drawer" aria-labelledby="hub-detail-title"
    aria-describedby="hub-detail-notice" @cancel.prevent="emit('close')" @click.self="emit('close')"
    @keydown.tab="containTab">
    <header class="workspace-drawer-header">
      <div><h2 id="hub-detail-title">{{ title }}</h2><p>{{ subtitle }}</p></div>
      <button class="workspace-drawer-close" type="button" aria-label="关闭详情" autofocus @click="emit('close')"><X :size="18" /></button>
    </header>
    <div class="detail-content" role="region" aria-label="详情内容" tabindex="0">
      <p id="hub-detail-notice" class="detail-notice">演示数据 · 待连接真实服务</p>
      <slot />
    </div>
  </dialog>
</template>

<style scoped>
.hub-drawer { margin: 0 0 0 auto; left: auto; height: auto; max-height: none; color: var(--console-text-primary); background: var(--console-card-bg); border: 0; }
.hub-drawer::backdrop { background: rgb(20 20 17 / 18%); }
h2 { margin: 0; font-size: var(--text-section); }
header p { margin: 5px 0 0; color: var(--console-text-secondary); font-size: var(--text-label); }
.detail-content { min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 20px; }
.detail-content:focus-visible { outline: 2px solid var(--console-primary); outline-offset: -3px; }
.detail-notice { margin: 0 0 24px; padding: 12px; color: var(--console-text-primary); background: var(--c-info-soft); border-radius: var(--r-md); }
@media (max-width: 720px) {
  .hub-drawer { top: 12px; right: 12px; bottom: 12px; width: calc(100vw - 24px); }
}
</style>
