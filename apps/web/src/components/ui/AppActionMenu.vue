<script setup lang="ts">
import { MoreHorizontal } from "@lucide/vue";
import { onBeforeUnmount, onMounted, ref } from "vue";

export interface ActionMenuItem {
  id: string;
  label: string;
  disabled?: boolean;
  reason?: string | null;
  danger?: boolean;
}

defineProps<{ items: readonly ActionMenuItem[]; label?: string }>();
const emit = defineEmits<{ select: [id: string] }>();
const root = ref<HTMLElement | null>(null);
const open = ref(false);

function choose(item: ActionMenuItem): void {
  if (item.disabled) return;
  open.value = false;
  emit("select", item.id);
}

function closeOutside(event: PointerEvent): void {
  if (!root.value?.contains(event.target as Node)) open.value = false;
}

onMounted(() => document.addEventListener("pointerdown", closeOutside));
onBeforeUnmount(() => document.removeEventListener("pointerdown", closeOutside));
</script>

<template>
  <div ref="root" class="action-menu">
    <button
      class="action-menu__trigger"
      type="button"
      aria-haspopup="menu"
      :aria-expanded="open"
      @click="open = !open"
      @keydown.esc="open = false"
    >
      <MoreHorizontal :size="15" />{{ label ?? "更多" }}
    </button>
    <div v-if="open" class="action-menu__panel" role="menu">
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
  </div>
</template>

<style scoped>
.action-menu { position: relative; display: inline-block; text-align: left; }
.action-menu__trigger { display: inline-flex; min-height: 30px; align-items: center; gap: 5px; padding: 0 9px; border: 1px solid var(--c-border); border-radius: 7px; background: var(--c-surface); color: var(--c-text-sub); font-size: 11px; font-weight: 700; }
.action-menu__trigger:hover,.action-menu__trigger:focus-visible { border-color: var(--c-brand); color: var(--c-brand-link); outline: 0; }
.action-menu__panel { position: absolute; z-index: 30; top: calc(100% + 5px); right: 0; display: grid; width: 210px; gap: 3px; padding: 6px; border: 1px solid var(--c-border); border-radius: 10px; background: var(--c-surface); box-shadow: 0 14px 34px rgba(23,24,22,.16); }
.action-menu__panel button { display: grid; gap: 2px; width: 100%; padding: 8px 9px; border: 0; border-radius: 7px; background: transparent; color: var(--c-text); text-align: left; }
.action-menu__panel button:hover:not(:disabled),.action-menu__panel button:focus-visible { background: var(--c-brand-soft); outline: 0; }
.action-menu__panel button.danger { color: var(--c-danger); }
.action-menu__panel button:disabled { cursor: not-allowed; color: var(--c-text-muted); opacity: .72; }
.action-menu__panel strong { font-size: 11px; }
.action-menu__panel small { font-size: 9px; line-height: 1.4; }
</style>
