<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { Check, ChevronRight, FileOutput, FileText, Search, ScanText } from "@lucide/vue";
import type { ExecutionTaskProgressV2 } from "@shared/events";
import type { AnswerViewModel } from "@shared/answer-view-model";

const props = defineProps<{
  progress: ExecutionTaskProgressV2; interrupted?: boolean; awaitingInput?: boolean;
  resultStatus?: AnswerViewModel["status"];
  activity?: string; compact?: boolean; fallbackElapsedMs?: number | null; sessionId?: string | null;
}>();
const emit = defineEmits<{ readingInteraction: [] }>();
const isRunning = computed(() => !props.resultStatus && props.progress.status === "running" && !props.interrupted && !props.awaitingInput);
const phases = { planning: "正在确认任务", execution: "正在处理资料", evidence: "正在核对资料与来源", analysis: "正在分析资料", delivery: "正在整理回答" };
const statuses = { pending: "待处理", running: "处理中", completed: "已完成", failed: "未完成", cancelled: "已取消", blocked: "依赖未完成" };
const icons = { read: FileText, query: Search, analyze: ScanText, verify: Check, write: FileOutput };
const operations = computed(() => props.progress.operations ?? []);
const hasRecords = computed(() => operations.value.length > 0 || props.progress.nodes.length > 0);
const heading = computed(() => {
  if (props.resultStatus) return { ready: "回答已完成", partial: "部分交付", refused: "已拒绝", failed: "交付失败" }[props.resultStatus];
  if (props.awaitingInput && !props.interrupted) return "等待补充条件";
  if (props.progress.status !== "running") return { completed: "已完成", limited: "部分完成", refused: "当前资料无法完成", failed: "处理未完成", cancelled: "已取消" }[props.progress.status];
  if (props.interrupted) return "进度已停止更新";
  return [...operations.value].reverse().find(op => op.status === "running")?.label ?? phases[props.progress.phase];
});
const choices = ref<Record<string, boolean>>({});
const storageKey = computed(() => `execution-progress-view:${props.progress.request_id}`);
watch(storageKey, key => {
  choices.value = {};
  if (typeof sessionStorage === "undefined") return;
  try {
    const saved = JSON.parse(sessionStorage.getItem(key) ?? "{}");
    if (saved && typeof saved === "object") choices.value = Object.fromEntries(Object.entries(saved).filter(([, value]) => typeof value === "boolean")) as Record<string, boolean>;
  } catch { /* Presentation preferences never block the answer. */ }
}, { immediate: true });
const expanded = computed(() => choices.value.all ?? false);
function toggle(key: string, current: boolean) {
  choices.value = { ...choices.value, [key]: !current };
  try { sessionStorage.setItem(storageKey.value, JSON.stringify(choices.value)); } catch { /* Storage can be unavailable. */ }
}
const receivedAt = ref(Date.now());
const now = ref(Date.now());
let timer: ReturnType<typeof setInterval> | undefined;
watch(() => [props.progress.elapsed_ms, isRunning.value, props.progress.request_id], () => {
  clearInterval(timer);
  receivedAt.value = now.value = Date.now();
  if (isRunning.value && props.progress.elapsed_ms != null && typeof window !== "undefined") {
    timer = setInterval(() => { now.value = Date.now(); }, 1000);
  }
}, { immediate: true });
onBeforeUnmount(() => clearInterval(timer));
const elapsed = computed(() => {
  const measured = props.progress.elapsed_ms ?? (!isRunning.value ? props.fallbackElapsedMs : null);
  return measured == null ? null : measured + (isRunning.value ? Math.max(0, now.value - receivedAt.value) : 0);
});
const seconds = (ms: number) => `${(ms / 1000).toFixed(ms < 10000 ? 1 : 0)} 秒`;
function sourceUrl(ref: string | null | undefined): string | undefined {
  if (!props.sessionId || props.sessionId.length > 256 || !ref || !/^att_[0-9a-f]{32}$/.test(ref)) return undefined;
  // The original endpoint rechecks current actor/session ownership on every click.
  return `/api/chat/attachments/${encodeURIComponent(ref)}/content?session_id=${encodeURIComponent(props.sessionId)}`;
}
</script>

<template>
  <section class="execution-progress" aria-label="任务处理进度" @click="emit('readingInteraction')">
    <button class="execution-progress__summary" type="button" :disabled="!hasRecords" :aria-expanded="hasRecords ? expanded : undefined" @click="toggle('all', expanded)">
      <span role="status" aria-live="polite">{{ heading }}</span>
      <span v-if="elapsed != null" class="execution-progress__time">{{ isRunning ? '已用时' : '用时' }} {{ seconds(elapsed) }}</span>
      <ChevronRight v-if="hasRecords" :size="14" :class="{ 'is-open': expanded }" aria-hidden="true" />
    </button>
    <ol v-if="expanded" class="execution-progress__records">
      <li v-for="op in operations" :key="op.operation_id">
        <div class="execution-progress__operation-row">
        <button type="button" class="execution-progress__operation" :aria-expanded="choices[op.operation_id] ?? op.status === 'running'" @click="toggle(op.operation_id, choices[op.operation_id] ?? op.status === 'running')">
          <component :is="icons[op.kind]" :size="14" aria-hidden="true" />
          <span>{{ op.label }}</span>
          <ChevronRight :size="12" :class="{ 'is-open': choices[op.operation_id] ?? op.status === 'running' }" aria-hidden="true" />
        </button>
        <template v-if="op.source_name">
          <span aria-hidden="true">·</span>
          <a v-if="sourceUrl(op.source_ref)" class="execution-progress__source" :href="sourceUrl(op.source_ref)" target="_blank" rel="noopener noreferrer">{{ op.source_name }}</a>
          <span v-else>{{ op.source_name }}</span>
        </template>
        <span class="execution-progress__status">{{ statuses[op.status] }}</span>
        <span v-if="op.elapsed_ms != null" class="execution-progress__time">{{ seconds(op.elapsed_ms) }}</span>
        </div>
        <div v-if="choices[op.operation_id] ?? op.status === 'running'" class="execution-progress__detail">
          <p v-if="op.detail">{{ op.detail }}</p>
          <details v-if="op.reason_code || op.source_ref"><summary>技术详情</summary><p v-if="op.reason_code">{{ op.reason_code }}</p><p v-if="op.source_ref">{{ op.source_ref }}</p></details>
        </div>
      </li>
      <template v-if="!operations.length">
        <li v-for="node in progress.nodes" :key="node.node_id" class="execution-progress__legacy"><FileText :size="14" aria-hidden="true" /><span>步骤 {{ node.ordinal }}</span><span>{{ statuses[node.status] }}</span></li>
      </template>
    </ol>
  </section>
</template>

<style scoped>
.execution-progress { margin: 0 0 16px; color: var(--c-text-sub); font-size: var(--text-caption); line-height: 1.65; }
.execution-progress button { border: 0; border-radius: 0; background: transparent; box-shadow: none; padding: 0; font: inherit; color: inherit; text-align: left; }
.execution-progress button:enabled, summary { cursor: pointer; }
.execution-progress button:focus-visible, summary:focus-visible { outline: var(--focus-outline); outline-offset: 4px; }
.execution-progress__summary, .execution-progress__operation, .execution-progress__operation-row, .execution-progress__legacy { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; min-height: 24px; }
.execution-progress__source { color: inherit; text-decoration: underline; text-decoration-color: var(--c-border); text-underline-offset: 3px; overflow-wrap: anywhere; }
.execution-progress__source:hover { color: var(--c-brand-link); }
.execution-progress__source:focus-visible { outline: var(--focus-outline); outline-offset: 4px; }
.execution-progress__time, .execution-progress__status { font-size: var(--text-caption); white-space: nowrap; }
.execution-progress__time { font-variant-numeric: tabular-nums; }
.execution-progress__records { margin: 10px 0 0; padding: 0; list-style: none; }
.execution-progress__records > li + li { margin-top: 8px; }
.execution-progress__detail { margin: 3px 0 0 22px; max-width: 66ch; overflow-wrap: anywhere; }
.execution-progress__detail p { margin: 3px 0; color: inherit; }
.execution-progress__detail details { margin-top: 4px; font-size: var(--text-caption); }
.execution-progress svg { flex: 0 0 auto; stroke-width: 1.5; }
.is-open { transform: rotate(90deg); }
</style>
