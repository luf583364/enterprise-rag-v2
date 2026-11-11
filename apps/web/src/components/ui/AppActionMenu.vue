<script setup lang="ts">
import { MoreHorizontal } from "@lucide/vue";
import { nextTick, onBeforeUnmount, onMounted, ref } from "vue";

export interface ActionMenuItem {
  id: string;
  label: string;
  disabled?: boolean;
  reason?: string | null;
  danger?: boolean;
}

const props = defineProps<{ items: readonly ActionMenuItem[]; label?: string; iconOnly?: boolean; align?: "start" | "end" }>();
const emit = defineEmits<{ select: [id: string] }>();
const root = ref<HTMLElement | null>(null);
const trigger = ref<HTMLButtonElement | null>(null);
const panel = ref<HTMLElement | null>(null);
const panelPosition = ref({ top: "0px", left: "0px" });
const open = ref(false);

function close(restoreFocus = false): void {
  open.value = false;
  if (restoreFocus) trigger.value?.focus();
}

async function openMenu(last = false): Promise<void> {
  open.value = true;
  await nextTick();
  if (!open.value || !trigger.value || !panel.value) return;
  const anchor = trigger.value.getBoundingClientRect();
  const menu = panel.value.getBoundingClientRect();
  const top = anchor.bottom + menu.height + 6 > window.innerHeight - 12
    ? anchor.top - menu.height - 6 : anchor.bottom + 6;
  const left = props.align === "start" ? anchor.left : anchor.right - menu.width;
  panelPosition.value = {
    top: `${Math.max(12, Math.min(top, window.innerHeight - menu.height - 12))}px`,
    left: `${Math.max(12, Math.min(left, window.innerWidth - menu.width - 12))}px`,
  };
  const items = panel.value.querySelectorAll<HTMLButtonElement>('button:not(:disabled)');
  items[last ? items.length - 1 : 0]?.focus();
}

function onMenuKeydown(event: KeyboardEvent): void {
  if (event.key === "Escape") { event.preventDefault(); close(true); return; }
  if (event.key === "Tab") { close(true); return; }
  if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
  event.preventDefault();
  const items = Array.from(panel.value?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)') ?? []);
  if (!items.length) return;
  const current = items.findIndex(item => item === document.activeElement);
  const next = event.key === "Home" ? 0 : event.key === "End" ? items.length - 1
    : (current + (event.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
  items[next]?.focus();
}

function choose(item: ActionMenuItem): void {
  if (item.disabled) return;
  close(true);
  emit("select", item.id);
}

function closeOutside(event: PointerEvent): void {
  if (!root.value?.contains(event.target as Node) && !panel.value?.contains(event.target as Node)) close();
}

function closeOnViewportChange(event: Event): void {
  if (!(event.target instanceof Node && panel.value?.contains(event.target))) close();
}
onMounted(() => {
  document.addEventListener("pointerdown", closeOutside);
  window.addEventListener("resize", closeOnViewportChange);
  document.addEventListener("scroll", closeOnViewportChange, true);
});
onBeforeUnmount(() => {
  document.removeEventListener("pointerdown", closeOutside);
  window.removeEventListener("resize", closeOnViewportChange);
  document.removeEventListener("scroll", closeOnViewportChange, true);
});
</script>

<template>
  <div ref="root" class="action-menu">
    <button
      ref="trigger"
      class="action-menu__trigger"
      type="button"
      aria-haspopup="menu"
      :aria-expanded="open"
      :aria-label="label ?? '更多操作'"
      @click="open ? close(true) : openMenu()"
      @keydown.down.prevent="openMenu()"
      @keydown.up.prevent="openMenu(true)"
      @keydown.esc="close(true)"
    >
      <MoreHorizontal :size="15" aria-hidden="true" /><span v-if="!iconOnly">{{ label ?? "更多" }}</span>
    </button>
    <Teleport to="body">
      <div v-if="open" ref="panel" class="action-menu__panel" :style="panelPosition" role="menu" :aria-label="label ?? '更多操作'" @keydown="onMenuKeydown">
        <button
          v-for="item in items"
          :key="item.id"
          type="button"
          role="menuitem"
          :class="{ danger: item.danger }"
          :disabled="item.disabled"
          :title="item.disabled ? item.reason ?? undefined : undefined"
          @click="choose(item)"
        >
          <strong>{{ item.label }}</strong>
          <small v-if="item.disabled && item.reason">{{ item.reason }}</small>
        </button>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.action-menu { position: relative; display: inline-block; text-align: left; }
.action-menu__trigger { display: inline-flex; min-height: 32px; align-items: center; gap: 5px; padding: 0 9px; border: var(--border-width) solid var(--c-border); border-radius: var(--r-md); background: var(--c-surface); color: var(--c-text-sub); font-size: var(--text-label); font-weight: var(--weight-semibold); }
@media (hover: hover) { .action-menu__trigger:hover { border-color: var(--c-brand); color: var(--c-brand-link); } }
.action-menu__trigger:focus-visible { outline: var(--focus-outline); outline-offset: 2px; }
.action-menu__panel { position: fixed; z-index: 60; display: grid; width: min(210px, calc(100vw - 24px)); max-height: calc(100dvh - 24px); overflow-y: auto; gap: 3px; padding: 4px; border: 0; border-radius: var(--r-lg); background: var(--c-surface); box-shadow: var(--elevation-panel); }
.action-menu__panel button { display: grid; gap: 2px; width: 100%; padding: 8px 9px; border: 0; border-radius: var(--r-md); background: transparent; color: var(--c-text); text-align: left; }
@media (hover: hover) { .action-menu__panel button:hover:not(:disabled) { background: var(--c-brand-soft); } }
.action-menu__panel button:focus-visible { background: var(--c-brand-soft); outline: var(--focus-outline); outline-offset: -2px; }
.action-menu__panel button.danger { color: var(--c-danger); }
.action-menu__panel button:disabled { cursor: not-allowed; color: var(--c-text-muted); opacity: .72; }
.action-menu__panel strong { font-size: var(--text-label); font-weight: var(--weight-semibold); }
.action-menu__panel small { font-size: var(--text-caption); line-height: 1.5; }
</style>
