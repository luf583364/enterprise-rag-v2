<script setup lang="ts">
import { nextTick, onMounted, onBeforeUnmount, ref } from "vue";
import { X } from "@lucide/vue";
import "@/styles/floatingDrawer.css";
import { useAppDialog } from "@/composables/useAppDialog";

const props = defineProps<{ title: string; compact?: boolean; busy?: boolean; dirty?: boolean }>();
const emit = defineEmits<{ close: []; ready: [element: HTMLElement] }>();
const panel = ref<HTMLElement>();
const opener = typeof document !== "undefined" && typeof HTMLElement !== "undefined" && document.activeElement instanceof HTMLElement ? document.activeElement : null;
const locked: { element: HTMLElement; inert: boolean; overflow: string }[] = [];
onMounted(async () => {
  // Teleported controls remain interactive while the entire application is inert.
  for (const element of document.querySelectorAll<HTMLElement>("#app, .route-stage")) {
    locked.push({ element, inert: element.inert, overflow: element.style.overflow });
    element.inert = true;
    element.style.overflow = "hidden";
  }
  await nextTick();
  panel.value?.focus();
  if (panel.value) emit("ready", panel.value);
});
onBeforeUnmount(() => {
  for (const { element, inert, overflow } of locked) {
    element.inert = inert;
    element.style.overflow = overflow;
  }
  void nextTick(() => { if (opener?.isConnected) opener.focus(); });
});
const ask = useAppDialog();
function onEscape(event: KeyboardEvent) {
  if (event.defaultPrevented) return;
  // The same Escape would also cancel the newly opened native dialog.
  event.preventDefault();
  void close();
}
async function close() {
  if (props.busy) return;
  if (props.dirty && !(await ask({ title: "放弃尚未保存的修改？", danger: true, confirmLabel: "放弃修改" }))) return;
  emit("close");
}
function containTab(event: KeyboardEvent) {
  const controls = [...(panel.value?.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), textarea:not(:disabled), select:not(:disabled), summary, a[href], [tabindex="0"]') ?? [])]
    .filter(element => element.getClientRects().length && getComputedStyle(element).visibility !== "hidden" && !element.closest("[inert]"));
  const first = controls[0], last = controls.at(-1);
  if (event.shiftKey && (document.activeElement === first || document.activeElement === panel.value)) { event.preventDefault(); last?.focus(); }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
}
</script>

<template>
  <Teleport to="body">
    <div class="workspace-drawer-backdrop" @click="close" />
    <section ref="panel" class="workspace-drawer model-settings-panel ai-console" :class="{ compact }" role="dialog" aria-modal="true" aria-labelledby="model-settings-title" tabindex="-1" @keydown.esc.stop="onEscape" @keydown.tab="containTab">
      <header class="workspace-drawer-header">
        <h2 id="model-settings-title">{{ title }}</h2>
        <button class="workspace-drawer-close" type="button" :disabled="busy" aria-label="关闭面板" @click="close"><X :size="18" /></button>
      </header>
      <div class="panel-body"><slot /></div>
      <footer v-if="$slots.footer" class="panel-footer"><slot name="footer" :close="close" /></footer>
    </section>
  </Teleport>
</template>

<style scoped>
.model-settings-panel { color: var(--c-text); font-family: var(--font-sans); font-size: var(--text-body); background: var(--c-surface); width: min(580px, calc(100vw - 48px)); }
h2 { margin: 0; font-size: var(--text-chat); font-weight: var(--weight-semibold); }
.panel-body { min-height: 0; overflow: auto; overscroll-behavior: contain; padding: 20px; }
.panel-footer { flex: none; border-top: var(--border-width) solid var(--c-border); padding: 16px 20px; }
.compact { inset: auto; top: 50%; left: 50%; transform: translate(-50%, -50%); width: min(600px, calc(100vw - 32px)); max-height: calc(100dvh - 40px); }
@media (max-width: 600px) { .model-settings-panel { top: 12px; right: 12px; bottom: 12px; width: calc(100vw - 24px); } .compact { inset: auto; top: 50%; left: 50%; max-height: calc(100dvh - 24px); } .panel-body, .panel-footer { padding: 16px; } }
</style>
