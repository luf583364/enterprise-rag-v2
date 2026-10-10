<script setup lang="ts">
import { computed } from "vue";
import type { ExecutionTaskProgressV2 } from "@shared/events";

const props = defineProps<{ progress: ExecutionTaskProgressV2; interrupted?: boolean }>();
const phases = {
  planning: "正在准备执行计划", execution: "正在处理资料", evidence: "正在核对资料与来源",
  analysis: "正在分析并核验结论", delivery: "正在整理回答",
};
const statuses = {
  pending: "待处理", running: "处理中", completed: "处理完成",
  failed: "处理失败", cancelled: "已取消", blocked: "依赖未完成",
};
const heading = computed(() => {
  if (props.interrupted) return "进度已停止更新";
  if (props.progress.status === "running") return phases[props.progress.phase];
  return { completed: "回答已核验", limited: "回答包含资料局限", refused: "当前资料无法完成回答",
    failed: "本次处理未完成", cancelled: "本次处理已取消" }[props.progress.status];
});
</script>

<template>
  <section class="execution-progress" aria-label="任务处理进度">
    <p role="status" aria-live="polite">{{ heading }}</p>
    <details v-if="progress.nodes.length">
      <summary>查看 {{ progress.nodes.length }} 个处理步骤<span v-if="progress.plan_revision > 1">（计划已修订）</span></summary>
      <ol>
        <li v-for="node in progress.nodes" :key="node.node_id">
          <span>步骤 {{ node.ordinal }}</span><span>{{ statuses[node.status] }}</span>
        </li>
      </ol>
      <small v-if="progress.status === 'running'">步骤完成后，还需核验资料和答案。</small>
    </details>
  </section>
</template>

<style scoped>
.execution-progress { margin: 0 0 1rem; padding: 10px 12px; border: 1px solid var(--c-border); color: var(--c-text-sub); background: var(--c-surface-2); border-radius: 10px; font-size: 13px; }
p { margin: 0; color: var(--c-text); }
summary { cursor: pointer; margin-top: .4rem; }
ol { padding: 0; list-style: none; }
li { display: flex; justify-content: space-between; gap: 1rem; margin-top: .35rem; }
small { color: var(--c-text-sub); }
</style>
