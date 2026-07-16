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
  border: 1px solid #e3e0d8;
  border-radius: 8px;
  background: #fffefa;
  color: #8b897f;
  padding: 0 10px;
  font-size: 12px;
  font-weight: 700;
  white-space: nowrap;
}

.streaming-toggle:hover {
  border-color: #b9cfc2;
  background: #f2f7f4;
  color: #242621;
}

.streaming-toggle:disabled {
  cursor: not-allowed;
  opacity: 0.56;
}

.streaming-toggle.active {
  border-color: #c8ddd1;
  background: #edf6f1;
  color: #2f6d55;
}

.dot {
  width: 6px;
  height: 6px;
  border-radius: 999px;
  background: #cfd4cf;
}

.dot.on {
  background: #2f9f73;
  box-shadow: 0 0 0 3px rgba(47, 159, 115, 0.14);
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
