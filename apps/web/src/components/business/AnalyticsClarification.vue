<script setup lang="ts">
import { CircleHelp } from "@lucide/vue";
import type { AnalyticsClarificationOption } from "@shared/analytics";

defineProps<{
  message: string;
  options: AnalyticsClarificationOption[];
}>();

const emit = defineEmits<{ select: [message: string] }>();
</script>

<template>
  <section class="clarification" aria-label="需要补充分析条件">
    <div class="clarification__copy">
      <CircleHelp :size="19" aria-hidden="true" />
      <div>
        <strong>需要补充分析条件</strong>
        <p>{{ message }}</p>
      </div>
    </div>
    <div class="clarification__options">
      <button
        v-for="option in options"
        :key="option.option_id"
        type="button"
        @click="emit('select', option.message)"
      >
        {{ option.label }}
      </button>
    </div>
  </section>
</template>

<style scoped>
.clarification {
  display: grid;
  gap: 14px;
  border: var(--border-width) solid var(--c-border);
  border-radius: 14px;
  background: var(--c-surface);
  padding: 16px;
}

.clarification__copy {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  color: var(--c-brand-link);
}

.clarification__copy p {
  margin: 4px 0 0;
  color: var(--c-text-sub);
  line-height: 1.55;
}

.clarification__options {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.clarification__options button {
  border: 1px solid color-mix(in srgb, var(--c-brand) 35%, var(--c-border));
  border-radius: 999px;
  background: var(--c-brand-soft);
  color: var(--c-brand-link);
  padding: 8px 12px;
  font-weight: var(--weight-semibold);
}

.clarification__options button:hover {
  border-color: var(--c-brand);
}
</style>
