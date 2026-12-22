<script setup lang="ts">
import { computed, ref, watch } from "vue";
import type { OrbState } from "thinking-orbs/engine";
import ThinkingOrb from "./ThinkingOrb.vue";
import { businessTrace, deliveryTrace, goalLabels, observationTitle, retrievalHitSummary } from "./dialogue/dialogueActivity";
import BusinessTrace from "./dialogue/BusinessTrace.vue";
import OperationSteps from "@/modules/console/components/operations/OperationSteps.vue";
import { formatElapsedTime } from "@/utils/dateTime";
import { CircleAlert, GitBranch, Check, ChevronRight, FileOutput, FileText, LoaderCircle, Search, ScanText, ShieldCheck } from "@lucide/vue";
import type {
  ExecutionTaskProgressV2,
  RetrievalEvent,
  SupervisorTaskPlanProjectionV1,
  SupervisorTaskStateProjectionV1,
} from "@shared/events";
import type { AnswerViewModel } from "@shared/answer-view-model";
import { answerStatusLabel } from "./delivery/answerStatus";

const props = defineProps<{
  progress?: ExecutionTaskProgressV2 | null;
  requestId?: string;
  auditScope?: string;
  retrieval?: RetrievalEvent | null;
  streaming?: boolean;
  supervisorPlan?: SupervisorTaskPlanProjectionV1 | null;
  supervisorState?: SupervisorTaskStateProjectionV1 | null;
  interrupted?: boolean; awaitingInput?: boolean;
  answerView?: AnswerViewModel | null;
  resultStatus?: AnswerViewModel["status"];
  resultReasons?: string[];
  recordOnly?: boolean;
  activity?: OrbState; compact?: boolean; fallbackElapsedMs?: number | null; sessionId?: string | null;
}>();
const emit = defineEmits<{ readingInteraction: []; openRecord: []; recordTab: [index: number] }>();
const phases = { planning: "正在确认任务", execution: "正在处理资料", evidence: "正在核对资料与来源", analysis: "正在分析资料", delivery: "正在整理回答" };
const statuses = { pending: "待处理", running: "处理中", completed: "已完成", failed: "未完成", cancelled: "已取消", blocked: "暂不可执行" };
const supervisorStatuses = { pending: "待处理", running: "处理中", completed: "已完成", limited: "部分完成", refused: "已拒绝", failed: "处理失败", cancelled: "已取消" };
const goalStatuses = { ...statuses, ready: "已就绪", empty: "无结果", refused: "已拒绝" };
const icons = { read: FileText, query: Search, analyze: ScanText, verify: ShieldCheck, write: FileOutput };
const operations = computed(() => props.progress?.operations ?? []);
const trace = computed(() => props.compact || props.recordOnly ? businessTrace(operations.value) : []);
const operationsById = computed(() => new Map(operations.value.map(op => [op.operation_id, op])));
const actorLabels = { supervisor: "主助手", sales: "销售子助手", logistics: "物流子助手", rag: "知识子助手" };
const supervisorGoals = computed(() => props.supervisorPlan?.goals ?? props.progress?.supervisor_plan?.goals ?? []);
const supervisorState = computed(() => props.supervisorState ?? props.progress?.supervisor_state ?? null);
const isRunning = computed(() => !props.resultStatus && !props.interrupted && !props.awaitingInput
  && (props.progress ? props.progress.status === "running"
    : props.streaming && ["pending", "running"].includes(supervisorState.value?.delivery_status ?? "pending")));
const supervisorGoalStates = computed(() => supervisorState.value?.goals ?? []);
const directReply = computed(() => {
  const goals = supervisorGoals.value.length ? supervisorGoals.value : supervisorGoalStates.value;
  return props.compact && goals.length === 1 && goals[0]?.goal_type === "conversation.social_reply"
    && !trace.value.length && !props.retrieval && !props.interrupted && !props.awaitingInput
    && (!props.resultStatus || props.resultStatus === "ready")
    && ["running", "completed"].includes(props.progress?.status ?? supervisorState.value?.delivery_status ?? "");
});
const goalNames = computed(() => [...new Set((supervisorGoals.value.length ? supervisorGoals.value : supervisorGoalStates.value)
  .map(goal => goalLabels[goal.goal_type]).filter(Boolean))]);
const selection = computed(() => props.retrieval?.resource_selection);
const hits = computed(() => props.retrieval ? retrievalHitSummary(props.retrieval) : "");
const facts = computed(() => {
  const request = props.requestId ?? props.progress?.request_id;
  if (!request || props.answerView?.request_id !== request || props.interrupted
    || props.progress && props.progress.request_id !== request
    || ["failed", "refused", "cancelled"].includes(props.progress?.status ?? "")) return [];
  return deliveryTrace(props.answerView);
});
const tab = ref(0);
const tabs = ["执行概览", "调用记录", "技术详情"];
watch(tab, index => emit("recordTab", index));
const hasRecords = computed(() => facts.value.length > 0 || supervisorGoals.value.length > 0 || supervisorState.value !== null || operations.value.length > 0
  || (props.progress?.nodes.length ?? 0) > 0 || !!(props.progress?.omitted_operation_count ||
    selection.value || hits.value || (props.auditScope && props.requestId)));
const warning = computed(() => props.interrupted || props.awaitingInput ||
  (props.resultStatus ? props.resultStatus !== "ready" : ["failed", "refused", "cancelled", "limited"].includes(props.progress?.status ?? ""))
  || trace.value.some(row => row.warning) || facts.value.some(row => row.warning));
const task = computed(() => {
  const types = new Set((supervisorGoals.value.length ? supervisorGoals.value : supervisorGoalStates.value).map(g => g.goal_type));
  const tools = new Set(operations.value.map(op => op.tool_name));
  if ((types.has("business.customer_orders") || tools.has("lf_customer_order_detail_v1")) &&
      (types.has("business.order_shipments") || tools.has("lf_order_shipment_detail_v1"))) return "核对订单交付情况";
  if (types.has("knowledge.question_answer") || tools.has("search_enterprise_knowledge")) return "查阅资料并核对回答";
  if (tools.has("fixed_monthly_query")) return "查询月度指标";
  if (goalNames.value.length) return goalNames.value.join("、");
  return "";
});
const heading = computed(() => {
  if (props.compact && !props.interrupted && !props.awaitingInput) {
    const matches = trace.value.flatMap(row => row.op.observation?.kind === "matches" ? [row.op.observation] : []);
    if (isRunning.value && props.progress?.phase === "delivery" && matches.length === 1)
      return `已核对 ${matches[0]!.count + matches[0]!.unmatched} 笔订单`;
    if (isRunning.value && expanded.value && task.value) return task.value;
    if (isRunning.value && !expanded.value) {
      const active = trace.value.filter(row => row.op.status === "running");
      if (active.length === 2 && active.some(r => r.op.tool_name === "lf_customer_order_detail_v1")
          && active.some(r => r.op.tool_name === "lf_order_shipment_detail_v1")) return "正在同时查询销售和物流";
    }
    if (!isRunning.value && (!props.resultStatus || ["ready", "partial"].includes(props.resultStatus))
        && ["completed", "limited"].includes(props.progress?.status ?? "")) {
      const partial = props.resultStatus === "partial" || props.progress?.status === "limited";
      if (matches.length === 1) {
        const m = matches[0]!;
        return `已核对 ${m.count + m.unmatched} 笔订单` + (partial && !m.unmatched ? " · 部分交付" : "");
      }
      if (!partial && facts.value.some(f => f.key === "sources")) return "已按文档作答";
      if (!partial && facts.value.some(f => f.key.startsWith("metrics-"))) return "已汇总分析指标";
      if (partial && facts.value.some(f => f.warning) && props.answerView?.citations.length)
        return `已引用 ${props.answerView.citations.length} 项依据 · 部分交付`;
    }
  }
  if (props.resultStatus) return answerStatusLabel(props.resultStatus, props.resultReasons);
  if (props.awaitingInput && !props.interrupted) return "等待补充条件";
  if (!props.progress) {
    if (supervisorState.value?.delivery_status === "completed") return "已完成";
    if (supervisorState.value?.delivery_status === "limited") return "部分完成";
    if (supervisorState.value?.delivery_status === "refused") return "当前请求已拒绝";
    if (supervisorState.value?.delivery_status === "failed") return "交付失败";
    if (props.interrupted) return "进度已停止更新";
    if (isRunning.value) return "正在处理回答";
    return "处理记录";
  }
  if (props.progress.status !== "running") return { completed: "已完成", limited: "部分完成", refused: "当前资料无法完成", failed: "处理未完成", cancelled: "已取消" }[props.progress.status];
  if (props.interrupted) return "进度已停止更新";
  if (props.compact) {
    const active = trace.value.filter(row => row.op.status === "running");
    if (active.length > 1) return `正在处理 ${active.length} 项操作`;
    const current = active[0];
    if (!current) return phases[props.progress.phase];
    return current.op.tool_name || current.op.actor ? `正在${current.title}` : current.title;
  }
  return [...operations.value].reverse().find(op => op.status === "running")?.label ?? phases[props.progress.phase];
});
const choices = ref<Record<string, boolean>>({});
const storageKey = computed(() => `execution-progress-view:${props.requestId ?? props.progress?.request_id ?? supervisorState.value?.request_id ?? props.supervisorPlan?.plan_hash ?? "history"}`);
watch(storageKey, key => {
  tab.value = 0;
  choices.value = {};
  if (typeof sessionStorage === "undefined") return;
  try {
    const saved = JSON.parse(sessionStorage.getItem(key) ?? "{}");
    if (saved && typeof saved === "object") choices.value = Object.fromEntries(Object.entries(saved).filter(([, value]) => typeof value === "boolean")) as Record<string, boolean>;
  } catch { /* Presentation preferences never block the answer. */ }
}, { immediate: true });
// Only explicit disclosure choices persist. A live trace may open as real work arrives.
const expanded = computed(() => props.recordOnly || (choices.value.all ??
  Boolean(props.compact && (trace.value.length || facts.value.length || supervisorGoalStates.value.length))));
const showRecord = computed(() => !props.compact && expanded.value);
function toggle(key: string, current: boolean) {
  choices.value = { ...choices.value, ...(props.compact ? { all: true } : {}), [key]: !current };
  try { sessionStorage.setItem(storageKey.value, JSON.stringify(choices.value)); } catch { /* Storage can be unavailable. */ }
}
const elapsed = computed(() => isRunning.value && props.fallbackElapsedMs != null
  ? Math.max(props.progress?.elapsed_ms ?? 0, props.fallbackElapsedMs)
  : props.progress?.elapsed_ms ?? props.fallbackElapsedMs);
function sourceUrl(ref: string | null | undefined): string | undefined {
  if (!props.sessionId || props.sessionId.length > 256 || !ref || !/^att_[0-9a-f]{32}$/.test(ref)) return undefined;
  // The original endpoint rechecks current actor/session ownership on every click.
  return `/api/chat/attachments/${encodeURIComponent(ref)}/content?session_id=${encodeURIComponent(props.sessionId)}`;
}
function operationTiming(op: NonNullable<ExecutionTaskProgressV2["operations"]>[number]) {
  const live = isRunning.value && op.status === "running";
  let duration = op.elapsed_ms;
  const total = elapsed.value;
  if (total != null && total > 0 && props.progress?.started_at && op.started_at) {
    const offset = Date.parse(op.started_at) - Date.parse(props.progress.started_at);
    if (offset >= 0 && offset <= total) {
      if (live) duration = Math.max(duration ?? 0, total - offset);
      else if (duration == null && op.finished_at) {
        const recorded = Date.parse(op.finished_at) - Date.parse(op.started_at);
        if (recorded >= 0) duration = recorded;
      }
      // Draw only comparable timestamps from the same recorded request window.
      if (props.recordOnly && duration && duration > 0 && offset + duration <= total) {
        const bar = { marginInlineStart: `${100 * offset / total}%`, width: `${100 * duration / total}%` };
        return { live, duration, bar };
      }
    }
  }
  return { live, duration };
}
const traceRows = computed(() => trace.value.map(row => ({
  ...row, ...operationTiming(row.op), sourceUrl: sourceUrl(row.op.source_ref),
  open: choices.value[row.op.operation_id] ?? false,
})));
const operationRows = computed(() => operations.value.map(op => {
  const parent = op.parent_operation_id && op.parent_operation_id !== op.operation_id
    ? operationsById.value.get(op.parent_operation_id) : undefined;
  const detail = op.detail?.trim();
  const hasDetails = Boolean(parent || detail || op.tool_name || op.reason_code || op.source_ref);
  const open = hasDetails && (choices.value[op.operation_id] ?? false);
  return { op, parent, open, hasDetails, detail, ...operationTiming(op) };
}));
function statusLabel(status: keyof typeof statuses) {
  if (status === "running") return isRunning.value ? "运行中" : "最后记录为处理中";
  return statuses[status];
}
</script>

<template>
  <section v-if="!directReply" class="execution-progress" aria-label="任务处理进度" @click="emit('readingInteraction')">
    <button v-if="!recordOnly" class="execution-progress__summary" type="button" :aria-label="heading" :disabled="!hasRecords" :aria-expanded="hasRecords ? expanded : undefined" @click="toggle('all', expanded)">
      <GitBranch v-if="compact && isRunning && expanded && trace.length" class="trace-branch" :size="16" aria-hidden="true" />
      <LoaderCircle v-else-if="compact && isRunning && trace.length" class="execution-progress__spinner" :size="16" aria-hidden="true" />
      <CircleAlert v-else-if="compact && warning" class="trace-warning" :size="16" aria-hidden="true" />
      <ThinkingOrb v-else-if="isRunning" :state="activity" :size="20" />
      <Check v-else-if="compact && (resultStatus ? resultStatus === 'ready' : progress?.status === 'completed') && !interrupted && !awaitingInput" :size="15" aria-hidden="true" />
      <span role="status" aria-live="polite" class="trace-phase">
        <Transition name="phase"><span :key="heading" :class="{ shine: compact && isRunning && !expanded }">{{ heading }}</span></Transition>
      </span>
      <span v-if="elapsed != null" class="execution-progress__time">{{ compact && trace.some(row => row.op.observation) ? '·' : isRunning ? '已用时' : '用时' }} {{ compact && elapsed < 1000 ? '不到 1 秒' : formatElapsedTime(elapsed) }}</span>
      <ChevronRight v-if="hasRecords" :size="14" :class="{ 'is-open': expanded }" aria-hidden="true" />
    </button>
    <Transition name="reveal">
    <div v-if="compact && expanded && hasRecords" class="trace-reveal">
    <BusinessTrace
      :facts="facts"
      :choices="choices"
      :rows="traceRows"
      :nodes="!operations.length ? progress?.nodes : undefined"
      :goals="supervisorGoalStates"
      :omitted="progress?.omitted_operation_count"
      :running="Boolean(isRunning)"
      :selection="selection"
      @toggle="toggle"
      @open-record="emit('openRecord')"
    />
    </div>
    </Transition>
    <nav v-if="recordOnly" aria-label="执行记录视图" class="trace-tabs">
      <button v-for="(name, i) in tabs" :key="name" type="button" :aria-pressed="tab === i" @click="tab = i">{{ name }}</button>
    </nav>
    <div v-if="recordOnly && tab === 0" class="trace-overview">
      <strong>{{ task || heading }}</strong>
      <span v-if="task" :class="{ 'trace-warning': warning }">{{ heading }}</span>
      <span v-if="elapsed != null">{{ formatElapsedTime(elapsed) }}</span>
      <p v-for="row in trace.filter(r => r.op.observation)" :key="row.op.operation_id">{{ row.title }}</p>
      <p v-for="fact in facts" :key="fact.key" :class="{ 'trace-warning': fact.warning }">{{ fact.title }}</p>
    </div>
    <div v-if="showRecord && !tab && (goalNames.length || selection || hits)" class="execution-progress__facts">
      <p v-if="goalNames.length">任务目标 · {{ goalNames.join("、") }}</p>
      <p v-if="selection">选中 {{ selection.selected_count }} 个资源 · 已检索 {{ new Set(selection.searched_resource_ids).size }} 个 · 命中 {{ new Set(selection.hit_resource_ids).size }} 个<template v-if="selection.failed_resource_ids.length"> · {{ new Set(selection.failed_resource_ids).size }} 个检索失败</template></p>
      <p v-if="hits">召回记录 · {{ hits }}</p>
    </div>
    <ol :class="{ 'trace-log': tab === 1 }" v-if="showRecord && tab !== 2 && (operationRows.length || progress?.nodes.length || progress?.omitted_operation_count)" class="execution-progress__records" aria-label="操作记录">
      <li v-if="progress?.omitted_operation_count" class="execution-progress__legacy">较早的 {{ progress.omitted_operation_count }} 项记录已折叠</li>
      <li v-for="{ op, parent, live, open, hasDetails, detail, duration, bar } in operationRows" :key="op.operation_id" :class="{ 'is-running': live }">
        <div class="execution-progress__operation-row">
          <button type="button" class="execution-progress__operation" :disabled="!hasDetails" :aria-expanded="hasDetails ? open : undefined" @click="toggle(op.operation_id, open)">
            <LoaderCircle v-if="live" class="execution-progress__spinner" :size="15" aria-hidden="true" />
            <component v-else :is="op.status === 'completed' ? Check : icons[op.kind]" :size="15" aria-hidden="true" />
            <span>{{ op.label }}</span>
            <ChevronRight v-if="hasDetails" :size="12" :class="{ 'is-open': open }" aria-hidden="true" />
          </button>
          <time v-if="tab === 1 && op.started_at" :datetime="op.started_at">{{ new Date(op.started_at).toLocaleTimeString("zh-CN", { hour12: false }) }}</time>
          <span v-if="op.observation && tab === 1">{{ observationTitle(op) }}</span>
          <span v-if="op.actor">执行方 · {{ actorLabels[op.actor] }}</span>
          <template v-if="op.source_name">
            <a v-if="sourceUrl(op.source_ref)" class="execution-progress__source" :href="sourceUrl(op.source_ref)" target="_blank" rel="noopener noreferrer">{{ op.source_name }}</a>
            <span v-else>{{ op.source_name }}</span>
          </template>
          <span class="execution-progress__status">{{ statusLabel(op.status) }}</span>
          <span v-if="duration != null" class="execution-progress__time">{{ recordOnly && duration < 1000 ? (duration === 0 ? '不到 1 毫秒' : duration + ' 毫秒') : formatElapsedTime(duration) }}</span>
        </div>
        <div v-if="bar && !tab" class="operation-track" aria-hidden="true"><span :style="bar" /></div>
        <div v-if="open" class="execution-progress__detail">
          <p v-if="parent">父操作 · 步骤 {{ parent.ordinal }} · {{ parent.label }}</p>
          <p v-if="detail">{{ detail }}</p>
          <details v-if="op.tool_name || op.reason_code || op.source_ref">
            <summary>技术详情</summary>
            <p v-if="op.tool_name">工具 · {{ op.tool_name }}</p>
            <p v-if="op.reason_code">{{ op.reason_code }}</p>
            <p v-if="op.source_ref">{{ op.source_ref }}</p>
          </details>
        </div>
      </li>
      <template v-if="!operations.length">
        <li v-for="node in progress?.nodes ?? []" :key="node.node_id" class="execution-progress__legacy" :class="{ 'is-running': isRunning && node.status === 'running' }">
          <LoaderCircle v-if="isRunning && node.status === 'running'" class="execution-progress__spinner" :size="15" aria-hidden="true" />
          <component v-else :is="node.status === 'completed' ? Check : FileText" :size="15" aria-hidden="true" />
          <span>步骤 {{ node.ordinal }}</span><span>{{ statusLabel(node.status) }}</span>
        </li>
      </template>
    </ol>
    <div v-if="showRecord" v-show="!recordOnly || tab === 2">
    <p v-if="recordOnly && requestId">请求编号 · {{ requestId }}</p>
    <OperationSteps v-if="showRecord && auditScope && requestId" :key="auditScope + ':' + requestId" chat :request-id="requestId" />
    <details v-if="showRecord && (supervisorGoals.length || supervisorState)" :open="recordOnly" :key="storageKey" class="execution-progress__technical">
      <summary>技术详情</summary>
      <div v-if="supervisorGoals.length" class="execution-progress__plan">
        <strong>权威任务计划</strong>
        <ol class="execution-progress__goals">
          <li v-for="goal in supervisorGoals" :key="goal.goal_id">
            <span>目标 {{ goal.ordinal }} · {{ goal.goal_type }}</span>
            <span class="execution-progress__status">
              {{ goal.depends_on_goal_ids.length ? `依赖 ${goal.depends_on_goal_ids.join("、")}` : "无前置依赖" }}
            </span>
          </li>
        </ol>
      </div>
      <div v-if="supervisorState" class="execution-progress__plan">
        <strong>Supervisor 状态</strong>
        <div class="execution-progress__stage-grid">
          <span>Evidence</span><span class="execution-progress__status">{{ supervisorStatuses[supervisorState.evidence_status] }}</span>
          <span>Analysis</span><span class="execution-progress__status">{{ supervisorStatuses[supervisorState.analysis_status] }}</span>
          <span>Delivery</span><span class="execution-progress__status">{{ supervisorStatuses[supervisorState.delivery_status] }}</span>
        </div>
        <ol v-if="supervisorGoalStates.length" class="execution-progress__goals">
          <li v-for="goal in supervisorGoalStates" :key="goal.goal_id">
            <span>目标 {{ goal.ordinal }} · {{ goal.goal_type }}</span>
            <span class="execution-progress__status">{{ goalStatuses[goal.status] }}</span>
            <span v-if="goal.reason_code" class="execution-progress__status">{{ goal.reason_code }}</span>
          </li>
        </ol>
      </div>
    </details>
    <p v-for="row in recordOnly ? operationRows : []" :key="row.op.operation_id">
      {{ row.op.label }} · {{ row.op.tool_name || row.op.kind }} · {{ row.op.reason_code || statusLabel(row.op.status) }}
    </p>
    </div>
  </section>
</template>

<style scoped>
.trace-tabs { display:flex; gap:20px; border-bottom:1px solid var(--c-border); margin:8px 0 14px; }
.trace-tabs button { padding:8px 0 11px; border-bottom:2px solid transparent; }
.trace-tabs button[aria-pressed=true] { color:var(--c-text); border-color:currentColor; font-weight:600; }
.trace-overview { color:var(--c-text); overflow-wrap:anywhere; }
.trace-overview span { margin-left:12px; font-variant-numeric:tabular-nums; }
.trace-log time { order:-1; color:var(--c-text-muted); font-variant-numeric:tabular-nums; }
.trace-log li { border-bottom:1px solid var(--c-border); padding-block:8px; }
.trace-overview p { margin:4px 0; }
.trace-branch { color:var(--c-brand-link); }
.trace-warning { color:var(--c-warning, var(--c-text-sub)); }
.trace-phase { display:grid; min-width:0; }
.trace-phase > span { grid-area:1 / 1; }
.trace-reveal { display:grid; grid-template-rows:1fr; }
.trace-reveal > * { min-height:0; }
.reveal-enter-active > *, .reveal-leave-active > * { overflow:hidden; }
@media (prefers-reduced-motion: no-preference) {
  .reveal-enter-active, .reveal-leave-active { transition:grid-template-rows .22s cubic-bezier(.23,.77,.2,1),opacity .16s; }
  .reveal-enter-active { transition-duration:.26s,.22s; }
  .reveal-enter-from, .reveal-leave-to { grid-template-rows:0fr; opacity:0; }
  .phase-enter-active { transition:all .185s ease-out; }
  .phase-leave-active { transition:all .15s; }
  .phase-enter-from { opacity:0; transform:translateY(4px); }
  .phase-leave-to { opacity:0; transform:translateY(-3px); }
  @supports (background-clip:text) {
    .shine, :deep(.trace-line .shine) {
      background:linear-gradient(108deg,var(--c-text-sub) 32%,var(--c-text) 48%,var(--c-text-sub) 63%) 100% 0/280% 100%;
      background-clip:text; color:transparent; animation:dheShine 1.8s linear infinite;
    }
  }
}
@keyframes dheShine { to { background-position:-55% 0; } }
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
.operation-track { height: 4px; margin: 5px 0 12px 22px; border-radius: 3px; background: var(--c-surface-hover); overflow: hidden; }
.operation-track span { display: block; height: 100%; border-radius: inherit; background: var(--c-text-muted); }
.is-running .operation-track span { background: var(--c-brand); }
.execution-progress__records { margin: 8px 0 0 9px; padding: 0 0 0 14px; border-inline-start: 1px solid var(--c-border); list-style: none; }
.is-running .execution-progress__operation, .is-running .execution-progress__status, .execution-progress__legacy.is-running { color: var(--c-brand-link); font-weight: var(--weight-semibold); }
.execution-progress__spinner { animation: execution-spin 1.1s linear infinite; }
@keyframes execution-spin { to { transform: rotate(1turn); } }
@media (prefers-reduced-motion: reduce) { .execution-progress__spinner { animation: none; } }
.execution-progress__technical { margin: 8px 0 0 24px; }
.execution-progress__facts { margin: 4px 0 6px 24px; }
.execution-progress__facts p { margin: 2px 0; }
.execution-progress__plan { margin: 8px 0 0 12px; }
.execution-progress__plan > strong { display: block; margin-bottom: 4px; color: var(--c-text); font-weight: 600; }
.execution-progress__goals { margin: 0; padding: 0; list-style: none; }
.execution-progress__goals li { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; min-height: 24px; }
.execution-progress__stage-grid { display: grid; grid-template-columns: auto 1fr; gap: 4px 12px; margin-bottom: 6px; }
.execution-progress__records > li + li { margin-top: 8px; }
.execution-progress__detail { margin: 3px 0 0 22px; max-width: 66ch; overflow-wrap: anywhere; }
.execution-progress__detail p { margin: 3px 0; color: inherit; }
.execution-progress__detail details { margin-top: 4px; font-size: var(--text-caption); }
.execution-progress svg { flex: 0 0 auto; stroke-width: 1.5; }
.is-open { transform: rotate(90deg); }
</style>
