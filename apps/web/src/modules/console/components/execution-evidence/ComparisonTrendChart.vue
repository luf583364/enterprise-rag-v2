<script setup lang="ts">
import { computed } from "vue";
import type { ExecutionEvidenceComparisonRecord } from "@shared/execution-evidence-comparison";
const props = defineProps<{ items: ExecutionEvidenceComparisonRecord[] }>();
const order = [
  "match",
  "expected_governance_delta",
  "mismatch",
  "incomplete",
  "comparison_error",
] as const;
const names = {
  match: "一致",
  expected_governance_delta: "治理差异",
  mismatch: "不一致",
  incomplete: "不完整",
  comparison_error: "错误",
} as const;
const rows = computed(() =>
  order.map((id) => ({
    id,
    name: names[id],
    count: props.items.filter((x) => x.verdict === id).length,
  })),
);
const max = computed(() => Math.max(1, ...rows.value.map((x) => x.count)));
</script>
<template>
  <div>
    <p class="note">当前服务端页 · 单位：请求数，不代表历史趋势</p>
    <div class="bars" aria-hidden="true">
      <div v-for="row in rows" :key="row.id">
        <span>{{ row.name }}</span><i><b :style="{ width: `${(row.count / max) * 100}%` }" /></i><strong>{{ row.count }}</strong>
      </div>
    </div>
    <table aria-label="当前页结论分布">
      <tbody>
        <tr v-for="row in rows" :key="row.id">
          <th scope="row">{{ row.name }}</th>
          <td>{{ row.count }} 个请求</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
<style scoped>
.note {
  color: var(--console-text-muted);
  font-size: 11px;
}
.bars {
  display: grid;
  gap: 8px;
}
.bars div {
  display: grid;
  grid-template-columns: 74px 1fr 24px;
  gap: 8px;
  align-items: center;
  font-size: 11px;
}
i {
  height: 8px;
  overflow: hidden;
  background: var(--console-neutral-soft);
  border-radius: 999px;
}
i b {
  display: block;
  height: 100%;
  background: var(--console-primary);
}
table {
  margin-top: 12px;
  font-size: 11px;
}
th,
td {
  padding: 3px 12px 3px 0;
  text-align: left;
}
@media (prefers-reduced-motion: reduce) {
  i b {
    transition: none;
  }
}
</style>
