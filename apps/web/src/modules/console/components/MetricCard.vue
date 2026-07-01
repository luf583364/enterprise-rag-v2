<script setup lang="ts">
import { computed } from "vue";

import ConsoleIcon from "@/modules/console/components/ConsoleIcon.vue";

type Tone = "blue" | "success" | "warning" | "danger" | "purple";

const props = withDefaults(
  defineProps<{
    icon: string;
    label: string;
    value: string | number;
    delta?: string;
    deltaUp?: boolean;
    tone?: Tone;
  }>(),
  { tone: "blue", delta: "", deltaUp: true },
);

const deltaClass = computed(() => (props.deltaUp ? "up" : "down"));
</script>

<template>
  <article class="metric" :class="`tone-${tone}`">
    <span class="ic"><ConsoleIcon :name="icon" :size="20" /></span>
    <div class="body">
      <div class="label">{{ label }}</div>
      <div class="value">{{ value }}</div>
      <div v-if="delta" class="delta" :class="deltaClass">
        <span>{{ deltaUp ? "↑" : "↓" }}</span> {{ delta }}
      </div>
    </div>
  </article>
</template>

<style scoped>
.metric {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  min-height: 120px;
  padding: 16px 18px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
}
.ic {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: 10px;
  flex: none;
}
.tone-blue .ic {
  background: var(--console-primary-soft);
  color: var(--console-primary);
}
.tone-success .ic {
  background: var(--console-success-soft);
  color: var(--console-success);
}
.tone-warning .ic {
  background: var(--console-warning-soft);
  color: var(--console-warning);
}
.tone-danger .ic {
  background: var(--console-danger-soft);
  color: var(--console-danger);
}
.tone-purple .ic {
  background: var(--console-purple-soft);
  color: var(--console-purple);
}
.body {
  min-width: 0;
}
.label {
  color: var(--console-text-secondary);
  font-size: 13px;
}
.value {
  margin-top: 4px;
  color: var(--console-text-primary);
  font-size: 26px;
  font-weight: 600;
}
.delta {
  margin-top: 6px;
  font-size: 12px;
}
.delta.up {
  color: var(--console-success);
}
.delta.down {
  color: var(--console-danger);
}
</style>
