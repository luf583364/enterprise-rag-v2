<script setup lang="ts">
import type { OrchestrationGraphView } from "@shared/execution-evidence-comparison";
defineProps<{
  graph: OrchestrationGraphView | null;
  state?: "ready" | "loading" | "missing" | "error";
}>();
const kindNames: Record<string, string> = {
  plan_validation: "计划校验",
  capability_execution: "能力执行",
  batch_sealing: "批次封装",
  evidence_validation: "证据校验",
  normalization: "归一化",
  deduplication: "去重",
  conflict_detection: "冲突检测",
  coverage: "覆盖率",
  sufficiency: "充分性",
  delta_planning: "增量计划",
  analysis_handoff: "分析交接",
};
</script>
<template>
  <div class="dag" :aria-busy="state === 'loading'">
    <p v-if="state === 'loading'" role="status">正在加载真实执行图…</p>
    <p v-else-if="state === 'missing'">该记录没有可用 Graph 快照。</p>
    <p v-else-if="state === 'error'">执行图加载失败，未使用估算节点。</p>
    <template v-else-if="graph">
      <div class="dag-summary">
        <span>运行时 {{ graph.orchestration_runtime }}</span><span>关键路径 {{ graph.critical_path_ms }} ms</span><span>{{ graph.nodes.length }} 节点 / {{ graph.edges.length }} 边</span>
      </div>
      <ol class="node-flow" aria-hidden="true">
        <li v-for="node in graph.nodes" :key="node.node_id" :class="`s-${node.status}`">
          <b>{{ kindNames[node.kind] ?? node.kind }}</b><span>{{ node.duration_ms }} ms · {{ node.status }}</span>
        </li>
      </ol>
      <div class="table-wrap">
        <table>
          <caption>
            执行 DAG 的可访问表格替代
          </caption>
          <thead>
            <tr>
              <th>节点</th>
              <th>类型</th>
              <th>父节点</th>
              <th>状态</th>
              <th>耗时</th>
              <th>调用预算</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="node in graph.nodes" :key="node.node_id">
              <td class="mono">{{ node.node_id }}</td>
              <td>{{ kindNames[node.kind] ?? node.kind }}</td>
              <td class="mono">{{ node.parent_node_ids.join(", ") || "根" }}</td>
              <td>{{ node.status }}</td>
              <td>{{ node.duration_ms }} ms</td>
              <td>{{ node.used_calls }}/{{ node.max_calls }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </div>
</template>
<style scoped>
.dag > p {
  padding: 30px;
  color: var(--console-text-muted);
  text-align: center;
}
.dag-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
  color: var(--console-text-secondary);
  font-size: 12px;
}
.node-flow {
  display: flex;
  gap: 8px;
  padding: 12px 0;
  margin: 0;
  overflow: auto;
  list-style: none;
}
.node-flow li {
  flex: 0 0 130px;
  padding: 10px;
  border: 1px solid var(--console-border);
  border-top: 3px solid var(--console-success);
  border-radius: 8px;
}
.node-flow li::after {
  content: "→";
  float: right;
  color: var(--console-text-muted);
}
.node-flow li:last-child::after {
  content: "";
}
.node-flow b,
.node-flow span {
  display: block;
}
.node-flow span {
  margin-top: 5px;
  color: var(--console-text-muted);
  font-size: 11px;
}
.table-wrap {
  max-height: 320px;
  overflow: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
caption {
  padding: 8px 0;
  text-align: left;
  font-weight: 700;
}
th,
td {
  padding: 8px;
  border-bottom: 1px solid var(--console-border);
  text-align: left;
}
.mono {
  max-width: 180px;
  overflow: hidden;
  font-family: var(--font-mono);
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
