<script setup lang="ts">
import type { ComparisonVerdict } from "@shared/execution-evidence-comparison";

defineProps<{
  verdict: ComparisonVerdict | "";
  capabilityId: string;
  pageSize: number;
  busy?: boolean;
}>();
const emit = defineEmits<{
  "update:verdict": [value: ComparisonVerdict | ""];
  "update:capabilityId": [value: string];
  "update:pageSize": [value: number];
  apply: [];
}>();
</script>

<template>
  <form class="comparison-filters" aria-label="能力对比筛选" @submit.prevent="emit('apply')">
    <label>结论
      <AppSelect
        :model-value="verdict"
        :options="[
          { value: '', label: '全部结论' },
          { value: 'match', label: '一致' },
          { value: 'expected_governance_delta', label: '预期治理差异' },
          { value: 'mismatch', label: '真实不一致' },
          { value: 'incomplete', label: '不完整/不可比' },
          { value: 'comparison_error', label: '对比错误' },
        ]"
        :disabled="busy"
        size="small"
        aria-label="对比结论"
        @update:model-value="emit('update:verdict', $event as ComparisonVerdict | '')"
      />
    </label>
    <label>能力 ID
      <input
        :value="capabilityId"
        :disabled="busy"
        maxlength="128"
        placeholder="例如 business.lookup"
        @input="emit('update:capabilityId', ($event.target as HTMLInputElement).value)"
      >
    </label>
    <label>每页
      <AppSelect
        :model-value="pageSize"
        :options="[
          { value: 10, label: '10' },
          { value: 20, label: '20' },
          { value: 50, label: '50' },
        ]"
        :disabled="busy"
        size="small"
        aria-label="每页条数"
        @update:model-value="emit('update:pageSize', Number($event))"
      />
    </label>
    <button type="submit" class="primary" :disabled="busy">
      {{ busy ? "加载中" : "应用筛选" }}
    </button>
  </form>
</template>

<style scoped>
.comparison-filters {
  display: grid;
  grid-template-columns: 180px minmax(240px, 1fr) 110px auto;
  gap: 12px;
  align-items: end;
  padding: 14px 16px;
  margin-bottom: var(--console-section-gap);
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
}
label {
  display: grid;
  gap: 6px;
  color: var(--console-text-secondary);
  font-size: 12px;
}
input {
  height: 36px;
  padding: 0 10px;
  color: var(--console-text-primary);
  background: #fff;
  border: 1px solid var(--console-border-strong);
  border-radius: 8px;
}
.primary {
  height: 36px;
  padding: 0 16px;
  color: #fff;
  background: var(--console-primary);
  border: 0;
}
@media (max-width: 1280px) {
  .comparison-filters {
    grid-template-columns: 1fr 1fr;
  }
}
</style>
