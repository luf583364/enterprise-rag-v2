<script setup lang="ts">
import { ArrowUpRight, Check, ChevronRight, CircleAlert, CircleDashed, LoaderCircle, Minus } from "@lucide/vue";
import type { ExecutionOperationProgressV2, ExecutionTaskProgressV2, RetrievalEvent, SupervisorGoalStateProjectionV1 } from "@shared/events";
import { formatElapsedTime } from "@/utils/dateTime";
import { goalLabels } from "./dialogueActivity";

defineProps<{
  rows: {
    op: ExecutionOperationProgressV2; title: string; branch: boolean; open: boolean;
    live: boolean; duration?: number | null; sourceUrl?: string;
  }[];
  nodes?: ExecutionTaskProgressV2["nodes"];
  goals: SupervisorGoalStateProjectionV1[];
  omitted?: number;
  running: boolean;
  selection?: RetrievalEvent["resource_selection"];
}>();
defineEmits<{ toggle: [key: string, current: boolean]; openRecord: [] }>();

const outcomes = {
  completed: "已完成", failed: "未完成", blocked: "本步受限", cancelled: "已取消",
  pending: "待处理", ready: "已就绪", running: "处理中", empty: "未找到结果", refused: "已拒绝",
};
function state(status: keyof typeof outcomes, live: boolean) {
  if (!live && status === "running") return "最后记录为处理中";
  if (!live && (status === "pending" || status === "ready")) return "未记录执行结果";
  return outcomes[status];
}
</script>

<template>
  <div class="business-trace">
    <p v-if="omitted" class="trace-note">另有 {{ omitted }} 项较早的操作未包含在当前记录中</p>
    <p v-if="selection" class="trace-note">
      已检索 {{ new Set(selection.searched_resource_ids).size }} 个资源，命中 {{ new Set(selection.hit_resource_ids).size }} 个
      <span v-if="selection.failed_resource_ids.length" class="warning"> · {{ new Set(selection.failed_resource_ids).size }} 个检索失败</span>
    </p>
    <ol v-if="rows.length" aria-label="操作记录">
      <li
        v-for="{ op, title, branch, open, live, duration, sourceUrl } in rows"
        :key="op.operation_id"
        :class="{ branch, 'is-running': live, warning: op.status === 'failed' || op.status === 'blocked' }"
      >
        <div class="trace-line">
          <LoaderCircle v-if="live" class="execution-progress__spinner" :size="15" aria-hidden="true" />
          <Check v-else-if="op.status === 'completed'" :size="15" aria-hidden="true" />
          <CircleAlert v-else-if="op.status === 'failed' || op.status === 'blocked'" :size="15" aria-hidden="true" />
          <Minus v-else-if="op.status === 'cancelled'" :size="15" aria-hidden="true" />
          <CircleDashed v-else :size="15" aria-hidden="true" />
          <button
            type="button"
            :disabled="!op.detail?.trim()"
            :aria-expanded="op.detail?.trim() ? open : undefined"
            @click="$emit('toggle', op.operation_id, open)"
          >
            {{ title }}
            <ChevronRight v-if="op.detail?.trim()" :class="{ open }" :size="13" aria-hidden="true" />
          </button>
          <a v-if="op.source_name && sourceUrl" :href="sourceUrl" target="_blank" rel="noopener noreferrer">{{ op.source_name }}</a>
          <span v-else-if="op.source_name">{{ op.source_name }}</span>
          <span :class="{ 'sr-only': op.status === 'completed' }">{{ state(op.status, running) }}</span>
          <span v-if="duration != null && (live || duration >= 1000)" class="execution-progress__time">{{ formatElapsedTime(duration) }}</span>
        </div>
        <p v-if="open && op.detail?.trim()" class="trace-detail">{{ op.detail }}</p>
      </li>
    </ol>
    <ol v-else-if="goals.length" aria-label="任务目标">
      <li v-for="goal in goals" :key="goal.goal_id" class="trace-note">
        {{ goalLabels[goal.goal_type] ?? `目标 ${goal.ordinal}` }} · {{ state(goal.status, running) }}
      </li>
    </ol>
    <ol v-else-if="nodes?.length" aria-label="操作记录">
      <li v-for="node in nodes" :key="node.node_id" class="trace-note">
        步骤 {{ node.ordinal }} · {{ state(node.status, running) }}
      </li>
    </ol>
    <button type="button" class="trace-record" @click="$emit('openRecord')">
      查看完整执行记录 <ArrowUpRight :size="14" aria-hidden="true" />
    </button>
  </div>
</template>

<style scoped>
.business-trace { margin: 6px 0 4px 2px; font-size: var(--text-label); line-height: 1.65; overflow-wrap: anywhere; }
ol { list-style: none; padding: 0; margin: 0; }
li { position: relative; }
.trace-line, button { display: flex; align-items: center; gap: 6px; }
.trace-line { min-height: 36px; flex-wrap: wrap; column-gap: 10px; }
.trace-line > svg { flex: none; color: var(--c-text-muted); }
.trace-line > button { color: var(--c-text); }
li:not(.branch):has(.trace-line):not(:last-child)::before { content: ""; position: absolute; inset: 29px auto -7px 7px; border-left: 1px solid var(--c-border); }
.branch:has(+ .branch)::before { content: ""; position: absolute; left: -18px; top: 11px; bottom: 0; border-left: 1px solid var(--c-border); }
.branch { margin-left: 25px; }
.branch::after { content: ""; position: absolute; left: -18px; top: 0; height: 17px; width: 13px; border: solid var(--c-border); border-width: 0 0 1px 1px; border-bottom-left-radius: 6px; }
button { background: transparent; color: inherit; border: none; font: inherit; padding: 4px 0; text-align: start; }
button:enabled { cursor: pointer; }
button:enabled:hover, a:hover { color: var(--c-brand-link); text-decoration: underline; text-underline-offset: 4px; }
button:focus-visible, a:focus-visible { outline: var(--focus-outline); outline-offset: 2px; }
button svg { transition: transform .16s ease; flex: none; }
.open { transform: rotate(90deg); }
.trace-detail, .trace-note, .trace-record { margin: 0 0 0 25px; padding-block: 4px; max-width: 65ch; }
.trace-record, .trace-line > span { font-size: var(--text-caption); }
a, .is-running .trace-line > svg, .is-running button { color: var(--c-brand-link); }
.warning, .warning .trace-line > svg { color: var(--c-warning, var(--c-text-sub)); }
.execution-progress__time { font-variant-numeric: tabular-nums; }
@media (prefers-reduced-motion: no-preference) {
  .execution-progress__spinner { animation: trace-spin 1s linear infinite; }
  .business-trace, li, .trace-detail { animation: trace-arrive .18s ease-out; }
}
@media (prefers-reduced-motion: reduce) { button svg { transition: none; } }
@keyframes trace-spin { to { transform: rotate(360deg); } }
@keyframes trace-arrive { from { opacity: 0; transform: translateY(3px); } }
</style>
