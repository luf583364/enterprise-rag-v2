<script setup lang="ts">
import { RefreshCw } from "@lucide/vue";

withDefaults(
  defineProps<{
    loading?: boolean;
    disabled?: boolean;
    label?: string;
    loadingLabel?: string;
  }>(),
  {
    loading: false,
    disabled: false,
    label: "刷新",
    loadingLabel: "刷新中",
  },
);

defineEmits<{
  refresh: [];
}>();
</script>

<template>
  <button
    type="button"
    class="console-refresh-button"
    :disabled="disabled || loading"
    :aria-busy="loading"
    :aria-label="loading ? loadingLabel : label"
    @click="$emit('refresh')"
  >
    <RefreshCw class="refresh-icon" :class="{ spinning: loading }" :size="15" aria-hidden="true" />
    <span>{{ loading ? loadingLabel : label }}</span>
  </button>
</template>

<style scoped>
.console-refresh-button {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  gap: 7px;
  min-width: 88px;
  min-height: 36px;
  padding: 0 14px;
  color: var(--console-text-secondary);
  background: #fff;
  border: 1px solid var(--console-border-strong);
  border-radius: 8px;
  font: inherit;
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
  line-height: 1;
  white-space: nowrap;
  cursor: pointer;
  transition:
    color 140ms ease,
    background-color 140ms ease,
    border-color 140ms ease,
    box-shadow 140ms ease;
}

.console-refresh-button:hover:not(:disabled) {
  color: var(--console-primary-ink);
  background: var(--console-primary-soft);
  border-color: color-mix(in srgb, var(--console-primary) 42%, var(--console-border-strong));
}

.console-refresh-button:focus-visible {
  outline: 2px solid var(--console-primary);
  outline-offset: 2px;
}

.console-refresh-button:active:not(:disabled) {
  color: var(--console-primary-active);
  background: color-mix(in srgb, var(--console-primary-soft) 76%, #fff);
}

.console-refresh-button:disabled {
  color: var(--console-text-muted);
  cursor: not-allowed;
  opacity: 0.68;
}

.refresh-icon {
  flex: 0 0 auto;
}

.refresh-icon.spinning {
  animation: console-refresh-spin 800ms linear infinite;
}

@keyframes console-refresh-spin {
  to {
    transform: rotate(360deg);
  }
}

@media (prefers-reduced-motion: reduce) {
  .console-refresh-button {
    transition: none;
  }

  .refresh-icon.spinning {
    animation: none;
  }
}
</style>
