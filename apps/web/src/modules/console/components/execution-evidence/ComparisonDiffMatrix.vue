<script setup lang="ts">
import type { ExecutionEvidenceComparisonRecord } from "@shared/execution-evidence-comparison";
defineProps<{ record: ExecutionEvidenceComparisonRecord }>();
const names = {
  lineage: "血缘与运行版本",
  data_access_count: "数据访问次数",
  memory_read_count: "记忆读取次数",
  pipeline_status: "执行状态",
  db_projection: "数据库投影",
  analytics_projection: "分析指标投影",
  rag_source_order: "RAG 来源顺序",
  citation_order: "引用顺序",
  result: "结果投影",
  evidence_governance: "Evidence 治理",
} as const;
const outcomes = {
  match: "一致",
  expected_governance_delta: "预期治理差异",
  mismatch: "不一致",
  incomplete: "不完整",
  not_comparable: "不可比",
} as const;
</script>
<template>
  <div class="matrix-wrap">
    <table aria-label="Legacy 与 v1 差异矩阵">
      <thead>
        <tr>
          <th>维度</th>
          <th>结论</th>
          <th>原因代码</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="item in record.dimensions" :key="item.dimension">
          <th scope="row">{{ names[item.dimension] }}</th>
          <td>
            <span :class="`o-${item.outcome}`">{{ outcomes[item.outcome] }}</span>
          </td>
          <td class="mono">{{ item.reason_codes.join(" · ") }}</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
<style scoped>
.matrix-wrap {
  overflow: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
th,
td {
  padding: 10px;
  text-align: left;
  border-bottom: 1px solid var(--console-border);
}
thead th {
  position: sticky;
  top: 0;
  background: #fbfaf5;
  color: var(--console-text-secondary);
}
tbody th {
  font-weight: 650;
}
.mono {
  font-family: var(--font-mono);
  color: var(--console-text-secondary);
}
[class^="o-"] {
  font-weight: 700;
}
.o-match {
  color: var(--console-success);
}
.o-expected_governance_delta,
.o-incomplete,
.o-not_comparable {
  color: var(--console-warning);
}
.o-mismatch {
  color: var(--console-danger);
}
</style>
