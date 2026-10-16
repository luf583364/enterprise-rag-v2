<script setup lang="ts">
import AppIcon from "@/components/AppIcon.vue";
import { useSettingsStore } from "@/stores/settings";

withDefaults(defineProps<{ disabled?: boolean }>(), { disabled: false });

const settings = useSettingsStore();
</script>

<template>
  <button
    type="button"
    class="streaming-toggle"
    :class="{ active: settings.streamingOutputEnabled }"
    :disabled="disabled"
    :title="
      settings.streamingOutputEnabled
        ? '流式输出：开启（逐字显示回答）'
        : '流式输出：关闭（一次性显示回答）'
    "
    @click="settings.toggleStreamingOutput()"
  >
    <AppIcon name="activity" :size="14" />
    <span class="label">流式输出</span>
    <span class="dot" :class="{ on: settings.streamingOutputEnabled }" />
  </button>
</template>

<style scoped>
.streaming-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  flex: none;
  border: 1px solid var(--c-border);
  border-radius: 8px;
  background: var(--c-surface-soft);
  color: var(--c-text-muted);
  padding: 0 10px;
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  white-space: nowrap;
}

.streaming-toggle:hover {
  border-color: var(--c-border-strong);
  background: var(--c-surface-hover);
  color: var(--c-text);
}

.streaming-toggle:disabled {
  cursor: not-allowed;
  opacity: 0.56;
}

.streaming-toggle.active {
  border-color: var(--c-border-strong);
  background: var(--c-brand-soft);
  color: var(--c-brand-link);
}

.dot {
  width: 6px;
  height: 6px;
  border-radius: 999px;
  background: var(--c-text-muted);
}

.dot.on {
  background: var(--c-success);
  box-shadow: 0 0 0 3px var(--c-success-soft);
}

@media (max-width: 520px) {
  .streaming-toggle .label {
    display: none;
  }

  .streaming-toggle {
    width: 34px;
    justify-content: center;
    padding: 0;
  }
}
</style>
