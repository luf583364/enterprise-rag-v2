<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from "vue";
import { X } from "@lucide/vue";

const props = defineProps<{
  title: string;
  size?: "wide" | "drawer";
  busy?: boolean;
  closeLabel?: string;
}>();
const emit = defineEmits<{ close: [] }>();
const dialog = ref<HTMLDialogElement>();
onMounted(() => dialog.value?.showModal());
onBeforeUnmount(() => dialog.value?.close());
function containTab(event: KeyboardEvent) {
  if (event.defaultPrevented || !dialog.value) return;
  const controls = [...dialog.value.querySelectorAll<HTMLElement>(
    'button:enabled, input:enabled, select:enabled, textarea:enabled, a[href], summary, [tabindex="0"]',
  )].filter(el => el.tabIndex >= 0 && el.getClientRects().length && !el.closest("[inert]"));
  const first = controls[0], last = controls.at(-1);
  if (document.activeElement === (event.shiftKey ? first : last)) {
    event.preventDefault();
    (event.shiftKey ? last : first)?.focus();
  }
}
function close() {
  if (!props.busy) emit("close");
}
</script>

<template>
  <dialog
    ref="dialog" class="console-dialog" :class="size" :aria-label="title" aria-modal="true"
    @keydown.tab="containTab" @cancel.prevent="close" @click.self="close"
  >
    <div class="dialog-frame">
      <header>
        <h2>{{ title }}</h2>
        <button type="button" :aria-label="closeLabel || '关闭'" :disabled="busy" autofocus @click="close"><X :size="18" /></button>
      </header>
      <div class="dialog-body"><slot /></div>
      <footer v-if="$slots.footer"><slot name="footer" /></footer>
    </div>
  </dialog>
</template>

<style scoped>
.console-dialog {
  box-sizing: border-box;
  width: min(560px, 94vw);
  max-width: none;
  max-height: none;
  margin: auto;
  padding: 0;
  border: 0;
  border-radius: 16px;
  background: var(--console-card-bg);
  color: var(--console-text-primary);
  font: inherit;
  box-shadow: 0 16px 56px rgb(15 23 42 / 18%);
}
.console-dialog::backdrop { background: rgb(15 23 42 / 32%); }
.wide { width: min(840px, 94vw); }
.drawer { width: min(880px, 94vw); margin: 0 0 0 auto; border-radius: 16px 0 0 16px; }
.dialog-frame { display: flex; flex-direction: column; max-height: calc(100dvh - 48px); }
.drawer .dialog-frame { height: 100dvh; max-height: 100dvh; }
header, footer { flex: none; display: flex; align-items: center; gap: 10px; padding: 16px 22px; }
header { justify-content: space-between; border-bottom: 1px solid var(--console-border); }
h2 { margin: 0; font-size: var(--text-section); font-weight: var(--weight-semibold); overflow-wrap: anywhere; }
header button { display: grid; place-items: center; width: 32px; height: 32px; padding: 0; border: 0; background: transparent; color: inherit; border-radius: 8px; cursor: pointer; }
header button:hover { background: var(--console-neutral-soft); }
.dialog-body { min-height: 0; padding: 20px 22px; overflow: auto; overscroll-behavior: contain; overflow-wrap: anywhere; }
footer { justify-content: flex-end; border-top: 1px solid var(--console-border); }
.dialog-frame footer :slotted(button) {
  display: inline-flex; align-items: center; justify-content: center; min-height: 36px; padding: 7px 16px;
  border: 1px solid var(--console-border); border-radius: 8px; background: var(--console-card-bg);
  color: var(--console-text-primary); font: inherit; cursor: pointer;
}
.dialog-frame footer :slotted(button.primary) { background: var(--console-primary); color: var(--c-on-brand); border-color: var(--console-primary); }
.dialog-frame footer :slotted(button:disabled) { cursor: not-allowed; opacity: .5; }
.dialog-frame footer :slotted(button:hover:not(:disabled)) { filter: brightness(.96); }
</style>
