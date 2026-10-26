<script setup lang="ts">
import { CircleAlert, LockKeyhole } from "@lucide/vue";

import type { AnalyticsErrorKind } from "@/stores/analytics";

const props = defineProps<{
  kind: AnalyticsErrorKind;
  message: string;
}>();

const emit = defineEmits<{ retry: [] }>();
</script>

<template>
  <section class="error-state" role="alert">
    <span class="error-state__icon">
      <LockKeyhole v-if="props.kind === 'capability_not_ready'" :size="22" />
      <CircleAlert v-else :size="22" />
    </span>
    <div>
      <p class="error-state__eyebrow">
        {{ props.kind === "capability_not_ready" ? "能力未开放" : "查询未完成" }}
      </p>
      <h2>
        {{ props.kind === "capability_not_ready" ? "该分析能力即将开放" : "暂时无法完成本次分析" }}
      </h2>
      <p>{{ props.message }}</p>
      <button v-if="props.kind === 'query_error'" type="button" @click="emit('retry')">
        重新查询
      </button>
    </div>
  </section>
</template>

<style scoped>
.error-state {
  display: flex;
  gap: 16px;
  align-items: flex-start;
  border: 1px solid rgba(159, 63, 50, 0.2);
  border-radius: 16px;
  background: var(--c-danger-soft);
  padding: 22px;
}

.error-state__icon {
  display: grid;
  flex: none;
  place-items: center;
  width: 42px;
  height: 42px;
  border-radius: 12px;
  background: var(--c-surface);
  color: var(--c-danger);
}

.error-state__eyebrow,
.error-state h2,
.error-state p {
  margin: 0;
}

.error-state__eyebrow {
  color: var(--c-danger);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.08em;
}

.error-state h2 {
  margin-top: 3px;
  color: var(--c-text);
  font-size: var(--text-section);
}

.error-state p:last-of-type {
  margin-top: 5px;
  color: var(--c-text-sub);
}

.error-state button {
  margin-top: 14px;
  border: 1px solid rgba(159, 63, 50, 0.28);
  border-radius: 8px;
  background: var(--c-surface);
  color: var(--c-danger);
  padding: 7px 13px;
  font-weight: var(--weight-semibold);
}
</style>
