<script setup lang="ts">
import { computed } from "vue";
import type { ExecutionEvidenceComparisonRecord } from "@shared/execution-evidence-comparison";
const props = defineProps<{ record: ExecutionEvidenceComparisonRecord }>();
const steps = computed(() => {
  const g = props.record.v1.governance;
  return [
    ["接收", g.accepted_count, `${g.rejected_count} 拒收`],
    ["去重", g.deduplicated_count, `${g.conflict_count} 冲突`],
    ["覆盖", g.covered_requirement_count, `${g.limited_requirement_count} 受限`],
    ["充分性", g.sufficiency_outcome, `${g.delta_attempts} 次 Delta`],
  ] as const;
});
</script>
<template>
  <div class="pipeline">
    <ol>
      <li v-for="step in steps" :key="step[0]">
        <span>{{ step[0] }}</span><strong>{{ step[1] }}</strong><small>{{ step[2] }}</small>
      </li>
    </ol>
    <p v-if="record.v1.result_status === 'partial'" role="status">
      部分结果：Evidence 已保留限制，不把缺失内容当成完整证据。
    </p>
  </div>
</template>
<style scoped>
ol {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  padding: 0;
  margin: 0;
  list-style: none;
}
li {
  position: relative;
  padding: 12px;
  background: #fbfaf5;
  border: 1px solid var(--console-border);
  border-radius: 8px;
}
li:not(:last-child)::after {
  position: absolute;
  top: 50%;
  right: -9px;
  content: "→";
  color: var(--console-text-muted);
}
span,
strong,
small {
  display: block;
}
span,
small {
  color: var(--console-text-secondary);
  font-size: 11px;
}
strong {
  margin: 5px 0;
  font-size: 16px;
}
p {
  padding: 9px;
  color: var(--console-warning);
  background: var(--console-warning-soft);
  border-radius: 8px;
  font-size: 12px;
}
</style>
