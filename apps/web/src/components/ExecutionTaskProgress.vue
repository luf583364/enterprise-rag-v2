<script setup lang="ts">
import { computed } from "vue";
import type { ExecutionTaskProgressV2 } from "@shared/events";
import type { OrbState } from "thinking-orbs/engine";
import ThinkingOrb from "@/components/ThinkingOrb.vue";

const props = defineProps<{ progress: ExecutionTaskProgressV2; interrupted?: boolean; awaitingInput?: boolean; activity?: OrbState; compact?: boolean }>();
const isRunning = computed(() => props.progress.status === "running" && !props.interrupted && !props.awaitingInput);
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
  if (props.awaitingInput) return "等待补充条件";
  if (props.progress.status === "running") return phases[props.progress.phase];
  return { completed: "回答已核验", limited: "回答包含资料局限", refused: "当前资料无法完成回答",
    failed: "本次处理未完成", cancelled: "本次处理已取消" }[props.progress.status];
});
</script>

<template>
  <section class="execution-progress" aria-label="任务处理进度">
    <details v-if="progress.nodes.length" :open="isRunning && !compact">
      <summary><span class="execution-progress__state"><ThinkingOrb v-if="isRunning && activity" :state="activity" :size="20" /><span role="status" aria-live="polite">{{ heading }}</span></span><span class="execution-progress__count">查看 {{ progress.nodes.length }} 个处理步骤<span v-if="progress.plan_revision > 1">（计划已修订）</span></span></summary>
      <ol>
        <li v-for="node in progress.nodes" :key="node.node_id">
          <span>步骤 {{ node.ordinal }}</span><span>{{ statuses[node.status] }}</span>
        </li>
      </ol>
      <small v-if="isRunning">步骤完成后，还需核验资料和答案。</small>
    </details>
    <p v-else class="execution-progress__state" role="status" aria-live="polite"><ThinkingOrb v-if="isRunning && activity" :state="activity" :size="20" />{{ heading }}</p>
  </section>
</template>

<style scoped>
.execution-progress { margin: 0 0 16px; color: var(--c-text-sub); font-size: var(--text-caption); }
p { margin: 0; color: var(--c-text); }
summary { cursor: pointer; width: fit-content; border-radius: 4px; }
summary:focus-visible { outline: var(--focus-outline); outline-offset: 4px; }
.execution-progress__count { margin-left: 12px; color: var(--c-text-sub); }
.execution-progress__state { display: inline-flex; align-items: center; min-height: 20px; gap: 8px; vertical-align: middle; }
ol { padding: 0; list-style: none; }
li { display: flex; align-items: baseline; gap: 12px; margin-top: .35rem; }
li > span:first-child { min-width: 4em; }
small { color: var(--c-text-sub); }
@media (pointer: coarse) { summary { min-height: 44px; padding-block: 10px; } }
</style>
