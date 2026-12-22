<script setup lang="ts">
import { retrievalHitSummary } from "@/components/dialogue/dialogueActivity";
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { formatElapsedTime } from "@/utils/dateTime";

import DriverContactView from "@/components/DriverContactView.vue";
import AppIcon from "@/components/AppIcon.vue";
import type { ChatMessage, TraceState } from "@/stores/chat";
import type { RouteTerminalStage } from "@/types/events";
import { isRouteCancellation, isRouteFailure } from "@/utils/chatHistory";
import { accessRecovery, refusedGoalCodes } from "@/utils/messageRecovery";
import {
  citationPreview,
  citationWebUrl,
  groupCitationSources,
  type SourceCitation as CitationItem,
} from "@/utils/citationSources";

const recordTab = ref(0);
function changeRecordTab(index: number) { recordTab.value = index; }
const props = defineProps<{
  bound: boolean;
  knowledgeName: string;
  fileCount?: number;
  trace: TraceState;
  latestAssistant: ChatMessage | null;
  isStreaming: boolean;
  selectedCitationId?: string | null;
  highlightCitationId?: string | null;
  compact?: boolean;
}>();

interface CitationSourceGroup {
  key: string;
  title: string;
  meta: string;
  count: number;
  items: CitationItem[];
}

const ROUTE_LABELS: Record<NonNullable<TraceState["route"]>["route"], string> = {
  doc: "知识库检索",
  db: "业务数据查询",
  chat: "智能对话",
  hybrid: "混合检索",
  clarify: "需要澄清",
};

const now = ref(Date.now());
let timer: ReturnType<typeof setInterval> | null = null;
const citations = computed<CitationItem[]>(() => props.latestAssistant?.answerView?.citations ?? props.latestAssistant?.deliveryDraft?.manifest.citations ?? props.latestAssistant?.citations ?? []);
const legacyBusinessRoute = computed(() => props.trace.route?.route === "doc"
  && props.trace.route.reason === "multi_goal_delivery_v1"
  && props.latestAssistant?.status === "complete"
  && props.latestAssistant.executionProgress?.nodes.length === 1
  && citations.value.length > 0 && citations.value.every((item) => item.source_type === "db_row")
  && retrievalTotal.value === 0 && !props.trace.retrieval?.resource_selection);
const routeLabel = computed(() => {
  if (isRouteCancellation(props.trace.route)) return "任务已取消";
  const disposition = props.trace.route?.flags?.route_plan_disposition;
  if (disposition === "reject") return "请求已终止";
  const route = legacyBusinessRoute.value ? "db" : props.trace.route?.route;
  return route ? ROUTE_LABELS[route] : "";
});
const fixedE0Primary = computed(() => props.trace.route?.flags?.fixed_e0_primary === true);
const hasTrace = computed(() =>
  Boolean(
    props.trace.requestId ||
    props.trace.workspaceTraceId ||
    props.trace.startedAt ||
    props.trace.context ||
    props.trace.route ||
    props.trace.retrieval ||
    props.trace.latencyMs !== null ||
    props.trace.error,
  ),
);
const retrievalTotal = computed(() => {
  if (!props.trace.retrieval) return 0;
  return (
    props.trace.retrieval.vector_hits +
    props.trace.retrieval.table_fact_hits +
    props.trace.retrieval.rerank_hits
  );
});
const retrievalSummary = computed(() => {
  if (!props.trace.retrieval || legacyBusinessRoute.value || props.trace.route?.route === "db") return "";
  return retrievalHitSummary(props.trace.retrieval);
});
const resourceSelection = computed(() => props.trace.retrieval?.resource_selection ?? null);
const resourceModeLabel = computed(() => {
  const mode = resourceSelection.value?.selection_mode;
  if (mode === "scoped") return "指定业务范围";
  if (mode === "all_authorized") return "全部授权资源";
  return "自动选择";
});
const selectedResourceRows = computed(() => {
  const selection = resourceSelection.value;
  if (!selection) return [];
  const hits = new Set(selection.hit_resource_ids);
  const failures = new Set(selection.failed_resource_ids);
  const searched = new Set(selection.searched_resource_ids);
  return selection.selected_resources.map((resource) => ({
    ...resource,
    state: failures.has(resource.resource_id)
      ? "检索失败"
      : hits.has(resource.resource_id)
        ? "已命中"
        : searched.has(resource.resource_id)
          ? "未命中"
          : "已选择",
    tone: failures.has(resource.resource_id)
      ? "failed"
      : hits.has(resource.resource_id)
        ? "hit"
        : "idle",
  }));
});
const selectionReason = computed(() => {
  const reasons = resourceSelection.value?.reason_codes ?? [];
  if (reasons.includes("RESOURCE_SELECTION_EXPLICIT_SCOPE")) {
    return "按你指定的业务范围检索";
  }
  if (reasons.includes("RESOURCE_SELECTION_BOUNDED_FANOUT")) {
    return "在授权资源内按预算上限检索";
  }
  if (reasons.includes("RESOURCE_SELECTION_DETERMINISTIC")) {
    return "根据问题与资源目录的相关性选择";
  }
  if (reasons.includes("RESOURCE_SELECTION_NO_CANDIDATE")) {
    return "当前账号暂无可查询的已发布知识资源";
  }
  return "选择过程受授权边界与检索预算约束";
});
const isDatabaseRoute = computed(
  () =>
    props.trace.route?.route === "db" ||
    props.latestAssistant?.business?.capability === "business_lookup" ||
    citations.value.some((item) => item.source_type === "db_row"),
);
const panelIsStreaming = computed(
  () => props.isStreaming && props.latestAssistant?.status === "streaming",
);
const terminalClarification = computed(
  () =>
    !isRouteCancellation(props.trace.route) && (
      props.trace.route?.route === "clarify" ||
      props.trace.route?.flags?.route_plan_disposition === "clarify"
    ),
);
const terminalFailure = computed(
  () =>
    Boolean(
      props.trace.error ||
      props.latestAssistant?.status === "error" ||
      isRouteFailure(props.trace.route),
    ) ||
    [
      "capability_not_ready",
      "source_binding_not_ready",
      "permission_denied",
      "source_unavailable",
      "failed",
    ].includes(props.latestAssistant?.business?.status ?? ""),
);
const terminalFailureStage = computed<RouteTerminalStage | null>(() => {
  if (!terminalFailure.value) return null;
  return props.trace.route?.terminal_stage ?? (props.trace.route ? "execution" : "routing");
});
const terminalSuccess = computed(
  () =>
    !terminalFailure.value &&
    !isRouteCancellation(props.trace.route) &&
    !terminalClarification.value &&
    !panelIsStreaming.value &&
    (props.latestAssistant?.status === "complete" || props.trace.latencyMs !== null),
);
const executionDone = computed(() => {
  if (terminalFailure.value) {
    return ["evidence", "analysis", "delivery"].includes(terminalFailureStage.value ?? "execution");
  }
  if (terminalSuccess.value) return true;
  if (isDatabaseRoute.value) {
    return Boolean(
      props.latestAssistant?.table ||
      (!panelIsStreaming.value &&
        props.latestAssistant?.status === "complete" &&
        props.trace.latencyMs !== null),
    );
  }
  return Boolean(props.trace.retrieval);
});
const executionFailed = computed(
  () =>
    Boolean(props.trace.route) &&
    terminalFailure.value &&
    terminalFailureStage.value === "execution",
);
const steps = computed(() => [
  {
    label: "理解问题",
    done: Boolean(props.trace.context) || terminalSuccess.value,
    failed: false,
    active: panelIsStreaming.value && !props.trace.context,
  },
  {
    label: "查询规划",
    done: Boolean(props.trace.route) || terminalSuccess.value,
    failed: false,
    active: panelIsStreaming.value && Boolean(props.trace.context) && !props.trace.route,
  },
  {
    label: isDatabaseRoute.value ? "数据查询" : "检索召回",
    done: executionDone.value,
    failed: executionFailed.value,
    active:
      panelIsStreaming.value &&
      Boolean(props.trace.route) &&
      !executionDone.value &&
      !executionFailed.value,
  },
  {
    label: "生成答案",
    done: terminalSuccess.value,
    failed: terminalFailure.value,
    active: panelIsStreaming.value && executionDone.value && !terminalFailure.value,
  },
]);
const layerSteps = computed(() => {
  const [understanding, planning, execution, answer] = steps.value;
  const routingFailed = ["routing", "authorization"].includes(terminalFailureStage.value ?? "");
  const evidenceFailed = terminalFailureStage.value === "evidence";
  const analysisFailed = terminalFailureStage.value === "analysis";
  const deliveryFailed = terminalFailureStage.value === "delivery";
  const evidenceDone =
    citations.value.length > 0 || terminalSuccess.value || analysisFailed || deliveryFailed;
  const analysisDone =
    Boolean(props.latestAssistant?.answerView || terminalSuccess.value) || deliveryFailed;
  return [
    {
      label: "查询路由",
      done: !routingFailed && (
        (understanding.done && planning.done) ||
        ["execution", "evidence", "analysis", "delivery"].includes(terminalFailureStage.value ?? "")
      ),
      failed: routingFailed,
      active: understanding.active || planning.active,
    },
    {
      label: "执行处理",
      done: execution.done,
      failed: execution.failed,
      active: execution.active,
    },
    {
      label: "证据整理",
      done: evidenceDone,
      failed: evidenceFailed,
      active: panelIsStreaming.value && execution.done && !evidenceDone,
    },
    {
      label: "分析生成",
      done: analysisDone,
      failed: analysisFailed,
      active: panelIsStreaming.value && evidenceDone && (answer.active || !analysisDone),
    },
    {
      label: "结果交付",
      done: terminalSuccess.value,
      failed: deliveryFailed,
      active: panelIsStreaming.value && analysisDone && !terminalSuccess.value,
    },
  ];
});
const runningMs = computed(() => panelIsStreaming.value && props.trace.startedAt
  ? Math.max(0, now.value - props.trace.startedAt) : null);
const runningSeconds = computed(() => runningMs.value === null ? "" : formatElapsedTime(runningMs.value));
const finalLatency = computed(() =>
  props.trace.latencyMs !== null ? formatElapsedTime(props.trace.latencyMs) : "",
);
const processStatus = computed(() => {
  if (terminalFailure.value) {
    return { label: "失败", tone: "error" };
  }
  if (isRouteCancellation(props.trace.route)) {
    return { label: "已取消", tone: "idle" };
  }
  if (terminalClarification.value) {
    return { label: "等待补充", tone: "clarify" };
  }
  if (panelIsStreaming.value) {
    return { label: "处理中", tone: "active" };
  }
  if (props.trace.latencyMs !== null || props.latestAssistant?.status === "complete") {
    return { label: "已完成", tone: "done" };
  }
  return { label: "等待", tone: "idle" };
});
const badCaseHint = computed(() => {
  const content = props.latestAssistant?.content ?? "";
  const looksLikeNoAnswer = /未在知识库中找到|未找到|暂无相关|没有找到|引用来源：无/.test(content);
  if (props.trace.error || props.latestAssistant?.status === "error") {
    const traceCode = props.trace.error !== content && props.trace.error.includes(":")
      ? props.trace.error.split(":", 1)[0] : "";
    const access = accessRecovery(props.latestAssistant?.business?.status, [
      ...refusedGoalCodes(props.latestAssistant?.supervisorState ?? props.latestAssistant?.executionProgress?.supervisor_state),
      props.latestAssistant?.errorCode ?? "", props.latestAssistant?.business?.diagnostics.error_code ?? "", traceCode,
    ]);
    if (access) return access.hint;
    return "建议收入异常案例：执行错误，需要排查接口、数据库或检索链路。";
  }
  if (looksLikeNoAnswer && retrievalTotal.value > 0) {
    return "建议收入异常案例：检索有召回，但答案仍未命中或证据未覆盖。";
  }
  if (looksLikeNoAnswer && props.latestAssistant?.status === "complete") {
    return "建议人工判断：可能是知识库缺口，也可能是召回失败。";
  }
  return "";
});
const sourceGroups = computed<CitationSourceGroup[]>(() => {
  return groupCitationSources(citations.value).map((group) => ({
    ...group, meta: sourceMeta(group.items[0]), count: group.items.length,
  }));
});
function sourceGroupForCitation(citationId?: string | null): CitationSourceGroup | null {
  if (!citationId) return null;
  return (
    sourceGroups.value.find((group) =>
      group.items.some((item) => item.citation_id === citationId),
    ) ?? null
  );
}

const activeSourceGroup = computed(() => sourceGroupForCitation(props.selectedCitationId));
const highlightedSourceGroup = computed(() => sourceGroupForCitation(props.highlightCitationId));

watch(
  () => [panelIsStreaming.value, props.trace.startedAt] as const,
  ([streaming, startedAt]) => {
    stopTimer();
    if (!streaming || !startedAt) {
      return;
    }
    now.value = Date.now();
    timer = setInterval(() => {
      now.value = Date.now();
    }, 100);
  },
  { immediate: true },
);

onBeforeUnmount(stopTimer);

function stopTimer(): void {
  if (!timer) {
    return;
  }
  clearInterval(timer);
  timer = null;
}

function sourceMeta(item: CitationItem): string {
  const meta: string[] = [];
  if ("page" in item && item.page) meta.push(`第 ${item.page} 页`);
  if (item.source_type !== "public_web" && "source_span" in item && item.source_span) {
    meta.push(item.source_span);
  }
  if ("score" in item && item.score !== null && item.score !== undefined) {
    meta.push(`相关度 ${item.score.toFixed(2)}`);
  }
  return meta.join(" · ");
}
</script>

<template>
  <aside class="evidence-panel" aria-label="知识库与检索上下文">
    <section v-if="$slots.execution && !selectedCitationId" class="evidence-card">
      <header class="panel-head"><h2>完整执行记录</h2></header>
      <slot name="execution" :change-tab="changeRecordTab" :elapsed-ms="runningMs ?? trace.latencyMs" />
    </section>
    <section v-if="!compact" class="evidence-card context-card">
      <header class="panel-head">
        <h2>知识库上下文</h2>
        <span class="collapse-text">收起</span>
      </header>
      <div class="kb-context">
        <div class="kb-copy">
          <strong>{{ bound ? knowledgeName : "未绑定知识库" }}</strong>
        </div>
        <span class="connect-state" :class="{ active: bound }">
          <span class="connect-dot" aria-hidden="true" />
          {{ bound ? "已连接" : "未连接" }}
        </span>
      </div>
    </section>

    <section v-if="!compact" class="evidence-card">
      <header class="panel-head">
        <h2>知识库概览</h2>
      </header>
      <dl class="overview-list">
        <div v-if="fileCount !== undefined">
          <dt>文档数</dt>
          <dd>{{ fileCount }}</dd>
        </div>
        <div>
          <dt>当前用途</dt>
          <dd>{{ bound ? "文档问答" : "待绑定" }}</dd>
        </div>
      </dl>
    </section>

    <section v-if="!$slots.execution || selectedCitationId || recordTab === 2" class="evidence-card">
      <header class="panel-head">
        <h2>本次处理过程</h2>
        <span class="process-head-meta">
          <span class="status-pill" :class="`status-pill--${processStatus.tone}`">{{
            processStatus.label
          }}</span>
          <span v-if="runningSeconds" class="latency active">已用时 {{ runningSeconds }}</span>
          <span v-else-if="finalLatency" class="latency">{{ finalLatency }}</span>
        </span>
      </header>
      <div v-if="hasTrace" class="step-list">
        <div
          v-for="step in layerSteps"
          :key="step.label"
          class="step-row"
          :class="{ done: step.done, active: step.active, failed: step.failed }"
        >
          <span class="step-icon">
            <AppIcon v-if="step.done" name="check" :size="13" />
            <AppIcon v-else-if="step.failed" name="x" :size="13" />
            <i v-else-if="step.active" class="pulse-dot" aria-hidden="true" />
            <i v-else class="wait-dot" aria-hidden="true" />
          </span>
          <span>{{ step.label }}</span>
          <small>{{
            step.done ? "完成" : step.failed ? "失败" : step.active ? "处理中" : "等待"
          }}</small>
        </div>
        <p v-if="terminalFailure && trace.error" class="trace-error" role="alert">{{ latestAssistant?.content || trace.error }}</p>
        <details class="technical-details">
          <summary>技术详情</summary>
          <dl class="trace-grid">
            <div v-if="finalLatency || runningSeconds">
              <dt>处理时间</dt>
              <dd>{{ finalLatency || runningSeconds }}</dd>
            </div>
            <div v-if="trace.route">
              <dt>路由</dt>
              <dd>{{ routeLabel }}</dd>
            </div>
            <div v-if="fixedE0Primary">
              <dt>执行能力</dt>
              <dd><span class="runtime-chip">固定知识问答 · E0 只读</span></dd>
            </div>
            <div v-if="retrievalSummary">
              <dt>召回状态</dt>
              <dd>{{ retrievalSummary }}</dd>
            </div>
            <div v-if="trace.requestId">
              <dt>请求ID</dt>
              <dd>{{ trace.requestId }}</dd>
            </div>
            <div v-if="trace.workspaceTraceId">
              <dt>路由追踪ID</dt>
              <dd>{{ trace.workspaceTraceId }}</dd>
            </div>
          </dl>
          <p v-if="badCaseHint" class="badcase-hint">{{ badCaseHint }}</p>
          <p v-if="trace.error" class="trace-error">{{ trace.error }}</p>
        </details>
        <div v-if="resourceSelection" class="resource-trace">
          <header>
            <div>
              <strong>{{ resourceModeLabel }}</strong>
              <span>{{ selectionReason }}</span>
            </div>
            <small>
              候选 {{ resourceSelection.candidate_count }} · 选中
              {{ resourceSelection.selected_count }}
            </small>
          </header>
          <TransitionGroup
            v-if="selectedResourceRows.length"
            name="resource-list"
            tag="div"
            class="resource-trace-list"
          >
            <div
              v-for="(resource, index) in selectedResourceRows"
              :key="resource.resource_id"
              :style="{ '--resource-entry-index': index }"
            >
              <span>{{ resource.name }}</span>
              <small :class="`resource-state--${resource.tone}`">{{ resource.state }}</small>
            </div>
          </TransitionGroup>
          <p v-else>没有可用候选资源，本次不会扩大检索范围。</p>
        </div>
      </div>
      <p v-else class="empty-state">等待本次检索。</p>
    </section>

    <section v-if="!$slots.execution || selectedCitationId || (recordTab === 0 && sourceGroups.length)" class="evidence-card sources-card">
      <header class="panel-head">
        <h2>引用来源（{{ sourceGroups.length }}）</h2>
      </header>
      <div v-if="sourceGroups.length" class="source-list">
        <article
          v-for="(group, index) in sourceGroups"
          :key="group.key"
          class="source-row"
          :class="{
            active: activeSourceGroup?.key === group.key,
            preview:
              highlightedSourceGroup?.key === group.key && activeSourceGroup?.key !== group.key,
          }"
        >
          <span class="source-index">{{ index + 1 }}</span>
          <div>
            <strong>{{ group.title }}</strong>
            <small>
              {{ group.count }} 个引用<template v-if="group.meta"> · {{ group.meta }}</template>
            </small>
            <div v-if="!selectedCitationId || activeSourceGroup?.key === group.key" class="source-detail-list">
              <details v-for="(item, itemIndex) in group.items" :key="item.citation_id" class="citation-detail">
                <summary>
                  <b>引用 {{ itemIndex + 1 }}</b>
                  <span v-if="sourceMeta(item)">{{ sourceMeta(item) }}</span>
                  <span class="citation-excerpt">{{ citationPreview(item) || "暂无片段预览。" }}</span>
                  <span class="citation-expand-label">展开原文</span>
                </summary>
                <p class="citation-full-text">{{ citationPreview(item) || "暂无片段预览。" }}</p>
                <small class="citation-identity">引用编号：{{ item.citation_id }}</small>
              </details>
            </div>
            <p v-else-if="group.items[0] && citationPreview(group.items[0])">{{ citationPreview(group.items[0]) }}</p>
            <template v-for="citation in group.items" :key="`contact-${citation.citation_id}`">
              <DriverContactView v-if="'shipment_number' in citation && citation.shipment_number"
                :shipment-number="citation.shipment_number" />
            </template>
            <a
              v-if="group.items[0] && citationWebUrl(group.items[0])"
              class="web-source-link"
              :href="citationWebUrl(group.items[0]) ?? undefined"
              target="_blank"
              rel="noopener noreferrer"
            >打开网页</a>
          </div>
        </article>
      </div>
      <p v-else class="empty-state">暂无引用来源</p>
    </section>
  </aside>
</template>

<style scoped>
.technical-details { margin-top: 14px; border-top: var(--border-width) solid var(--c-border); padding-top: 12px; }
.technical-details > summary { color: var(--c-text-sub); font-size: var(--text-label); cursor: pointer; }
.evidence-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
  height: 100%;
  overflow-y: auto;
  padding-right: 2px;
}

.evidence-card {
  border: var(--border-width) solid var(--c-border);
  border-radius: 18px;
  background: var(--panel-bg);
  box-shadow: var(--panel-shadow-soft);
  padding: 18px;
}

.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}

.panel-head h2 {
  margin: 0;
  color: var(--c-text);
  font-size: var(--text-chat);
  font-weight: var(--weight-semibold);
  line-height: 1.35;
}

.collapse-text,
.latency {
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}

.process-head-meta {
  display: inline-flex;
  align-items: center;
  justify-content: flex-end;
  gap: 7px;
  min-width: 0;
}

.status-pill {
  display: inline-flex;
  align-items: center;
  min-height: 22px;
  border-radius: 999px;
  padding: 0 9px;
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.status-pill--done {
  background: var(--c-success-soft);
  color: var(--c-success);
}

.status-pill--active {
  background: var(--c-brand-soft);
  color: var(--c-brand-link);
}

.status-pill--error {
  background: var(--c-danger-soft);
  color: var(--c-danger);
}

.status-pill--clarify {
  background: var(--c-warning-soft);
  color: var(--c-warning);
}

.status-pill--idle {
  background: var(--c-surface-2);
  color: var(--c-text-muted);
}

.latency.active {
  display: inline-flex;
  align-items: center;
  min-height: 22px;
  border-radius: 999px;
  background: var(--c-brand-soft);
  color: var(--c-brand-link);
  padding: 0 9px;
  font-weight: var(--weight-semibold);
}

.kb-context {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 12px;
  align-items: center;
  border-radius: 14px;
  background: var(--c-surface-soft);
  padding: 12px;
}

.kb-copy {
  min-width: 0;
  display: grid;
  gap: 4px;
}

.kb-copy strong,
.kb-copy span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.kb-copy strong {
  color: var(--c-text);
  font-size: var(--text-body);
  font-weight: var(--weight-semibold);
}

.kb-copy span {
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}

.connect-state {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--c-text-muted);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.connect-state.active {
  color: var(--c-success);
}

.connect-dot {
  width: 7px;
  height: 7px;
  border-radius: 999px;
  background: currentColor;
}

.overview-list {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  margin: 0;
}

.overview-list div {
  display: grid;
  gap: 5px;
}

.overview-list dt {
  color: var(--c-text-muted);
  font-size: var(--text-caption);
}

.overview-list dd {
  margin: 0;
  color: var(--c-text);
  font-size: 15px;
  font-weight: var(--weight-semibold);
}

.runtime-chip {
  display: inline-flex;
  align-items: center;
  min-height: 22px;
  border: var(--border-width) solid var(--c-border);
  border-radius: 999px;
  background: var(--c-brand-soft);
  color: var(--c-brand-link);
  padding: 0 8px;
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  line-height: 1;
}

.step-list {
  display: grid;
  gap: 10px;
}

.step-row {
  display: grid;
  grid-template-columns: 22px minmax(0, 1fr) auto;
  align-items: center;
  gap: 9px;
  color: var(--c-text-muted);
  font-size: var(--text-label);
}

.step-row small {
  color: var(--c-text-muted);
  font-size: var(--text-caption);
}

.step-icon {
  display: grid;
  place-items: center;
  width: 18px;
  height: 18px;
  border-radius: 999px;
  background: var(--c-surface-2);
  color: var(--c-text-muted);
}

.step-row.done {
  color: var(--c-success);
}

.step-row.active {
  color: var(--c-brand-link);
}

.step-row.failed {
  color: var(--c-danger);
}

.step-row.done .step-icon {
  background: var(--c-success-soft);
  color: var(--c-success);
}

.step-row.failed .step-icon {
  background: var(--c-danger-soft);
  color: var(--c-danger);
}

.step-row.active .step-icon {
  background: var(--c-brand-soft);
  color: var(--c-brand-link);
  box-shadow: 0 0 0 4px rgba(var(--c-brand-rgb), 0.1);
}

.pulse-dot {
  width: 7px;
  height: 7px;
  border-radius: 999px;
  background: currentColor;
  animation: stage-pulse 1.15s ease-in-out infinite;
}

.wait-dot {
  width: 6px;
  height: 6px;
  border-radius: 999px;
  background: currentColor;
  opacity: 0.55;
}

@keyframes stage-pulse {
  0%,
  100% {
    opacity: 0.46;
    transform: scale(0.82);
  }
  50% {
    opacity: 1;
    transform: scale(1);
  }
}

.trace-note,
.trace-error,
.empty-state,
.badcase-hint {
  margin: 4px 0 0;
  color: var(--c-text-sub);
  font-size: var(--text-caption);
  line-height: 1.6;
}

.resource-trace {
  display: grid;
  gap: 9px;
  border: 1px solid rgba(var(--c-brand-rgb), 0.14);
  border-radius: 12px;
  background: var(--c-surface-soft);
  padding: 11px;
}

.resource-trace > header {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: start;
  gap: 10px;
}

.resource-trace > header div,
.resource-trace-list {
  display: grid;
  gap: 4px;
}

.resource-trace strong {
  color: var(--c-brand-link);
  font-size: var(--text-caption);
}

.resource-trace span,
.resource-trace small,
.resource-trace p {
  color: var(--c-text-sub);
  font-size: var(--text-caption);
  line-height: 1.45;
}

.resource-trace p {
  margin: 0;
}

.resource-trace-list div {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 8px;
  min-height: 27px;
  border-top: 1px solid rgba(var(--c-brand-rgb), 0.1);
  padding-top: 5px;
}

.resource-list-enter-active {
  animation: resource-list-enter 150ms ease-out both;
  animation-delay: calc(var(--resource-entry-index, 0) * 55ms);
}

@keyframes resource-list-enter {
  from {
    opacity: 0;
    transform: translateY(3px);
  }

  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.resource-trace-list span {
  overflow: hidden;
  color: var(--c-text);
  font-weight: var(--weight-semibold);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.resource-state--hit {
  color: var(--c-success) !important;
}

.resource-state--failed {
  color: var(--c-danger) !important;
}

.trace-error {
  color: var(--c-danger);
}

.trace-grid {
  display: grid;
  gap: 8px;
  margin: 4px 0 0;
  padding-top: 4px;
}

.trace-grid div {
  display: grid;
  grid-template-columns: 64px minmax(0, 1fr);
  gap: 8px;
  align-items: baseline;
}

.trace-grid dt {
  color: var(--c-text-muted);
  font-size: var(--text-caption);
}

.trace-grid dd {
  min-width: 0;
  margin: 0;
  color: var(--c-text);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.badcase-hint {
  border: 1px solid rgba(190, 125, 44, 0.18);
  border-radius: 10px;
  background: var(--c-warning-soft);
  color: var(--c-warning);
  padding: 8px 10px;
}

.source-list {
  display: grid;
  gap: 10px;
}

.source-row {
  display: grid;
  grid-template-columns: 22px minmax(0, 1fr);
  gap: 10px;
  border: 1px solid transparent;
  border-radius: 12px;
  padding: 8px 6px;
  transition:
    border-color 0.16s ease,
    background 0.16s ease;
}

.source-row.active {
  border-color: rgba(var(--c-brand-rgb), 0.22);
  background: var(--c-brand-soft);
}

.source-row.preview {
  border-color: rgba(var(--c-brand-rgb), 0.16);
  background: rgba(var(--c-brand-rgb), 0.06);
}

.source-index {
  display: grid;
  place-items: center;
  width: 20px;
  height: 20px;
  border-radius: 7px;
  background: var(--c-brand-soft);
  color: var(--c-brand-link);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.source-row strong {
  display: block;
  color: var(--c-text);
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
  line-height: 1.45;
}

.source-row small,
.source-row p {
  display: block;
  margin: 3px 0 0;
  color: var(--c-text-sub);
  font-size: var(--text-caption);
  line-height: 1.55;
}

.web-source-link {
  display: inline-block;
  margin-top: 6px;
  color: var(--c-brand-link);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.source-detail-list {
  display: grid;
  gap: 7px;
  margin-top: 9px;
}

.citation-detail {
  margin: 0;
  border: var(--border-width) solid var(--c-border);
  border-radius: 10px;
  background: var(--c-surface-soft);
  padding: 9px 10px;
}
.citation-detail summary { cursor: pointer; list-style-position: inside; }
.citation-detail summary:focus-visible { outline: var(--focus-outline); outline-offset: 3px; }
.citation-detail summary b { display: inline; }
.source-detail-list .citation-excerpt { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; color: var(--c-text-sub); font-size: var(--text-caption); line-height: 1.65; }
.citation-detail[open] .citation-excerpt, .citation-detail[open] .citation-expand-label { display: none; }
.source-detail-list .citation-expand-label { color: var(--c-brand-link); margin-top: 6px; }
.source-detail-list .citation-full-text { margin: 10px 0 0; padding-top: 10px; border-top: var(--border-width) solid var(--c-border); white-space: pre-wrap; overflow-wrap: anywhere; color: var(--c-text-sub); }
.source-detail-list .citation-identity { overflow-wrap: anywhere; }

.source-detail-list b,
.source-detail-list span {
  display: block;
}

.source-detail-list b {
  color: var(--c-brand-link);
  font-size: var(--text-caption);
}

.source-detail-list span {
  margin: 2px 0 4px;
  color: var(--c-text-muted);
  font-size: var(--text-caption);
}
</style>
