<script setup lang="ts">
import { ArrowUpRight, Check, ChevronRight, CircleAlert, CircleDashed, LoaderCircle, Minus } from "@lucide/vue";
import type { ExecutionOperationProgressV2, ExecutionTaskProgressV2, RetrievalEvent, SupervisorGoalStateProjectionV1 } from "@shared/events";
import { formatElapsedTime } from "@/utils/dateTime";
import { goalLabels, type DeliveryTraceItem } from "./dialogueActivity";

defineProps<{
  facts: DeliveryTraceItem[];
  choices: Record<string, boolean>;
  rows: {
    warning?: boolean;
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
    <TransitionGroup v-if="rows.length" name="step" tag="ol" aria-label="操作记录">
      <li
        v-for="{ op, title, branch, open, live, duration, sourceUrl, warning } in rows"
        :key="op.operation_id"
        :class="{ branch, 'is-running': live, warning: warning || op.status === 'failed' || op.status === 'blocked' }"
      >
        <div class="step-clip">
        <div class="trace-line">
          <LoaderCircle v-if="live" class="execution-progress__spinner" :size="15" aria-hidden="true" />
          <Check v-else-if="op.status === 'completed' && !warning" :size="15" aria-hidden="true" />
          <CircleAlert v-else-if="warning || op.status === 'failed' || op.status === 'blocked'" :size="15" aria-hidden="true" />
          <Minus v-else-if="op.status === 'cancelled'" :size="15" aria-hidden="true" />
          <CircleDashed v-else :size="15" aria-hidden="true" />
          <button
            type="button"
            :aria-expanded="open"
            :aria-label="title"
            @click="$emit('toggle', op.operation_id, open)"
          >
            <Transition name="update"><span :key="title" :class="{ shine: live }">{{ live && !title.startsWith('正在') ? '正在' : '' }}{{ title }}{{ live ? '…' : '' }}</span></Transition>
            <ChevronRight :class="{ open }" :size="13" aria-hidden="true" />
          </button>
          <a v-if="op.source_name && sourceUrl" :href="sourceUrl" target="_blank" rel="noopener noreferrer">{{ op.source_name }}</a>
          <span v-else-if="op.source_name">{{ op.source_name }}</span>
          <span :class="{ 'sr-only': live || op.status === 'completed' }">{{ state(op.status, running) }}</span>
          <span v-if="live && duration != null" class="execution-progress__time sr-only">{{ formatElapsedTime(duration) }}</span>
        </div>
        <Transition name="step">
          <div v-if="open" class="step-body">
            <div class="step-clip"><p class="trace-detail">{{ op.detail?.trim() || state(op.status, running) }}
              <span v-if="duration != null"> · {{ duration < 1000 ? duration + ' 毫秒' : formatElapsedTime(duration) }}</span>
            </p></div>
          </div>
        </Transition>
        </div>
      </li>
    </TransitionGroup>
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
    <TransitionGroup v-if="facts.length" name="step" tag="ol" aria-label="回答依据">
      <li v-for="item in facts" :key="item.key" :class="{ warning: item.warning }">
        <div class="step-clip">
          <div class="trace-line">
            <component :is="item.warning ? CircleAlert : Check" :size="15" aria-hidden="true" />
            <button type="button" :disabled="!item.detail" :aria-expanded="item.detail ? !!choices['view-' + item.key] : undefined"
              @click="$emit('toggle', 'view-' + item.key, !!choices['view-' + item.key])">
              {{ item.title }}<ChevronRight v-if="item.detail" :class="{ open: choices['view-' + item.key] }" :size="13" aria-hidden="true" />
            </button>
          </div>
          <Transition name="step"><div v-if="item.detail && choices['view-' + item.key]" class="step-body">
            <div class="step-clip"><p class="trace-detail">{{ item.detail }}</p></div>
          </div></Transition>
        </div>
      </li>
    </TransitionGroup>
    <button type="button" class="trace-record" @click="$emit('openRecord')">
      查看完整执行记录 <ArrowUpRight :size="14" aria-hidden="true" />
    </button>
  </div>
</template>

<style scoped>
.business-trace { margin: 6px 0 4px 2px; font-size: var(--text-label); line-height: 1.65; overflow-wrap: anywhere; }
ol { list-style: none; padding: 0; margin: 0; }
li { position: relative; }
li:has(.step-clip), .step-body { display:grid; grid-template-rows:1fr; min-width:0; }
.step-clip { min-height:0; min-width:0; }
.step-enter-active > .step-clip, .step-leave-active > .step-clip { overflow:hidden; }
.trace-line button { min-width:0; position:relative; font-size:14px; gap:10px; }
.trace-line button > span { overflow-wrap:anywhere; }
.trace-line button svg { opacity:.55; }
.trace-line button:hover svg { opacity:1; }
li.warning .trace-line button { color:var(--c-warning,var(--c-text-sub)); }
.trace-line, button { display: flex; align-items: center; gap: 6px; }
.trace-line { min-height: 36px; flex-wrap: wrap; column-gap: 10px; }
.trace-line > svg { flex: none; color: var(--c-text-muted); }
.trace-line > button { color: var(--c-text); }
li:not(.branch):has(.trace-line):not(:last-child)::before { content: ""; position: absolute; inset: 29px auto -7px 7px; border-left: 1px solid var(--c-border); }
.branch:has(+ .branch)::before { content: ""; position: absolute; left: -22px; top: 11px; bottom: 0; border-left: 1px solid var(--c-border); }
.branch { margin-left: 29px; }
.branch::after { content: ""; position: absolute; left: -22px; top: 0; height: 18px; width: 15px; border: solid var(--c-border); border-width: 0 0 1px 1px; border-bottom-left-radius: 6px; }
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
  .execution-progress__spinner { animation: trace-spin 1.1s linear infinite; }
  .step-enter-active, .step-leave-active { transition:grid-template-rows .22s cubic-bezier(.23,.77,.2,1),opacity .16s; }
  .step-enter-active { transition-duration:.26s,.22s; }
  li.step-enter-from, li.step-leave-to, .step-body.step-enter-from, .step-body.step-leave-to { grid-template-rows:0fr; opacity:0; }
  .step-enter-active .trace-line, .update-enter-active { animation:trace-arrive .185s ease-out; }
  .update-leave-active { position:absolute; opacity:0; }
}
@media (prefers-reduced-motion: reduce) { button svg { transition: none; } }
@keyframes trace-spin { to { transform: rotate(360deg); } }
@keyframes trace-arrive { from { opacity: 0; transform: translateY(4px); } }
</style>
