<script setup lang="ts">
import { computed } from "vue";
import type { QueryLogRecord } from "@/types/observability";

const props = defineProps<{ record: QueryLogRecord }>();

const rows = computed(() => [
  {
    label: "Query",
    allocated: props.record.context_query_allocated_tokens ?? 0,
    used: props.record.context_query_used_tokens ?? 0,
    dropped: 0,
    reasons: [],
  },
  {
    label: "Memory",
    allocated: props.record.context_memory_allocated_tokens ?? 0,
    used: props.record.context_memory_used_tokens ?? 0,
    dropped: props.record.context_memory_dropped_blocks ?? 0,
    reasons: props.record.context_memory_drop_reason_codes ?? [],
  },
  {
    label: "Evidence",
    allocated: props.record.context_evidence_allocated_tokens ?? 0,
    used: props.record.context_evidence_used_tokens ?? 0,
    dropped: props.record.context_evidence_dropped_blocks ?? 0,
    reasons: props.record.context_evidence_drop_reason_codes ?? [],
  },
  {
    label: "Output",
    allocated: props.record.context_output_allocated_tokens ?? 0,
    used: props.record.context_output_used_tokens ?? 0,
    dropped: 0,
    reasons: [],
  },
]);
</script>

<template>
  <section class="budget-trace" aria-labelledby="context-budget-title">
    <div class="heading">
      <div>
        <h3 id="context-budget-title">上下文预算与切换</h3>
        <p>安全计数与 reason code，不展示原始上下文</p>
      </div>
      <span class="path">{{ record.context_selected_assembly || "legacy" }}</span>
    </div>

    <dl class="rollout">
      <div>
        <dt>模式</dt>
        <dd>{{ record.context_rollout_mode || "未启用" }}</dd>
      </div>
      <div>
        <dt>Canary bucket</dt>
        <dd>{{ record.context_rollout_bucket ?? 0 }}</dd>
      </div>
      <div>
        <dt>质量门禁</dt>
        <dd>{{ record.context_quality_gate_passed ? "已通过" : "未通过" }}</dd>
      </div>
      <div>
        <dt>运行回退</dt>
        <dd>{{ record.context_rollout_fallback ? "已回退 Legacy" : "否" }}</dd>
      </div>
    </dl>

    <div class="budget-table">
      <table>
        <caption class="sr-only">Query、Memory、Evidence 与 Output 的预算使用情况</caption>
        <thead>
          <tr>
            <th scope="col">区域</th>
            <th scope="col">分配</th>
            <th scope="col">实际</th>
            <th scope="col">淘汰块</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in rows" :key="row.label">
            <th scope="row">{{ row.label }}</th>
            <td>{{ row.allocated }}</td>
            <td>{{ row.used }}</td>
            <td>{{ row.dropped }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <dl class="reasons">
      <div>
        <dt>切换原因</dt>
        <dd>{{ record.context_rollout_reason_codes?.join(", ") || "-" }}</dd>
      </div>
      <div>
        <dt>Memory 淘汰</dt>
        <dd>{{ record.context_memory_drop_reason_codes?.join(", ") || "-" }}</dd>
      </div>
      <div>
        <dt>Evidence 淘汰</dt>
        <dd>{{ record.context_evidence_drop_reason_codes?.join(", ") || "-" }}</dd>
      </div>
    </dl>
  </section>
</template>

<style scoped>
.budget-trace {
  display: grid;
  gap: 12px;
  margin-top: 16px;
  padding-top: 16px;
  border-top: 1px solid var(--console-border);
}

.heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

h3,
p {
  margin: 0;
}

h3 {
  color: var(--console-text-primary);
  font-size: var(--text-body);
}

p {
  margin-top: 4px;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}

.path {
  padding: 4px 8px;
  color: var(--console-primary-ink);
  background: var(--console-primary-soft);
  border-radius: 999px;
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.rollout {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  margin: 0;
}

.rollout div,
.reasons div {
  display: grid;
  gap: 3px;
  padding: 8px 10px;
  background: #fbfaf5;
  border: 1px solid var(--console-border);
  border-radius: 8px;
}

dt {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}

dd {
  margin: 0;
  overflow-wrap: anywhere;
  color: var(--console-text-primary);
  font-size: var(--text-caption);
}

.budget-table {
  overflow-x: auto;
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--text-caption);
}

th,
td {
  padding: 7px 6px;
  text-align: right;
  border-bottom: 1px solid var(--console-border);
}

th:first-child {
  text-align: left;
}

.reasons {
  display: grid;
  gap: 6px;
  margin: 0;
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}

@media (max-width: 560px) {
  .rollout {
    grid-template-columns: 1fr;
  }
}
</style>
