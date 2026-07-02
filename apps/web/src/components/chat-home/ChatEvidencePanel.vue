<script setup lang="ts">
import { computed } from "vue";

import AppIcon from "@/components/AppIcon.vue";
import type { ChatMessage, TraceState } from "@/stores/chat";
import type { CitationItem } from "@/types/events";

const props = defineProps<{
  bound: boolean;
  knowledgeName: string;
  fileCount?: number;
  trace: TraceState;
  latestAssistant: ChatMessage | null;
  isStreaming: boolean;
}>();

const citations = computed<CitationItem[]>(() => props.latestAssistant?.citations ?? []);
const hasTrace = computed(() =>
  Boolean(
    props.trace.requestId ||
      props.trace.context ||
      props.trace.route ||
      props.trace.retrieval ||
      props.trace.latencyMs ||
      props.trace.error,
  ),
);
const retrievalSummary = computed(() => {
  if (!props.trace.retrieval) return "";
  const parts = [
    `向量 ${props.trace.retrieval.vector_hits}`,
    `表事实 ${props.trace.retrieval.table_fact_hits}`,
    `重排 ${props.trace.retrieval.rerank_hits}`,
  ];
  return parts.join(" / ");
});
const steps = computed(() => [
  {
    label: "理解问题",
    done: Boolean(props.trace.context || props.trace.route || props.trace.retrieval || props.trace.latencyMs),
    active: props.isStreaming && !props.trace.context,
  },
  {
    label: "查询规划",
    done: Boolean(props.trace.route || props.trace.retrieval || props.trace.latencyMs),
    active: props.isStreaming && Boolean(props.trace.context) && !props.trace.route,
  },
  {
    label: "检索召回",
    done: Boolean(props.trace.retrieval || props.trace.latencyMs),
    active: props.isStreaming && Boolean(props.trace.route) && !props.trace.retrieval,
  },
  {
    label: "生成答案",
    done: props.latestAssistant?.status === "complete",
    active: props.isStreaming || props.latestAssistant?.status === "streaming",
  },
]);

function sourceTitle(item: CitationItem): string {
  return item.file_name || item.table_id || item.file_id || item.citation_id;
}

function sourceMeta(item: CitationItem): string {
  const meta: string[] = [];
  if (item.page) meta.push(`第 ${item.page} 页`);
  if (item.source_span) meta.push(item.source_span);
  if (item.score !== null && item.score !== undefined) meta.push(`score ${item.score.toFixed(2)}`);
  return meta.join(" · ");
}
</script>

<template>
  <aside class="evidence-panel" aria-label="知识库与检索上下文">
    <section class="evidence-card context-card">
      <header class="panel-head">
        <h2>知识库上下文</h2>
        <span class="collapse-text">收起</span>
      </header>
      <div class="kb-context">
        <span class="kb-token">{{ bound ? knowledgeName.slice(0, 3) : "--" }}</span>
        <div class="kb-copy">
          <strong>{{ bound ? knowledgeName : "未绑定知识库" }}</strong>
          <span>{{ bound ? "可用于文档问答与业务查询" : "请选择知识库后开始查询" }}</span>
        </div>
        <span class="connect-state" :class="{ active: bound }">
          <span class="connect-dot" aria-hidden="true" />
          {{ bound ? "已连接" : "未连接" }}
        </span>
      </div>
    </section>

    <section class="evidence-card">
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

    <section class="evidence-card">
      <header class="panel-head">
        <h2>本次检索过程</h2>
        <span v-if="trace.latencyMs !== null" class="latency">{{ (trace.latencyMs / 1000).toFixed(2) }}s</span>
      </header>
      <div v-if="hasTrace" class="step-list">
        <div v-for="step in steps" :key="step.label" class="step-row" :class="{ done: step.done, active: step.active }">
          <span class="step-icon"><AppIcon name="check" :size="13" /></span>
          <span>{{ step.label }}</span>
          <small>{{ step.done ? "完成" : step.active ? "进行中" : "等待" }}</small>
        </div>
        <p v-if="trace.route" class="trace-note">路由：{{ trace.route.route }}</p>
        <p v-if="retrievalSummary" class="trace-note">{{ retrievalSummary }}</p>
        <p v-if="trace.error" class="trace-error">{{ trace.error }}</p>
      </div>
      <p v-else class="empty-state">等待本次检索。</p>
    </section>

    <section class="evidence-card sources-card">
      <header class="panel-head">
        <h2>引用来源（{{ citations.length }}）</h2>
      </header>
      <div v-if="citations.length" class="source-list">
        <article v-for="(item, index) in citations" :key="item.citation_id" class="source-row">
          <span class="source-index">{{ index + 1 }}</span>
          <div>
            <strong>{{ sourceTitle(item) }}</strong>
            <small v-if="sourceMeta(item)">{{ sourceMeta(item) }}</small>
            <p v-if="item.preview_text">{{ item.preview_text }}</p>
          </div>
        </article>
      </div>
      <p v-else class="empty-state">暂无引用来源，答案生成后会在这里展示。</p>
    </section>
  </aside>
</template>

<style scoped>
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
  border: 1px solid rgba(31, 35, 32, 0.08);
  border-radius: 18px;
  background: rgba(255, 255, 252, 0.92);
  box-shadow: 0 16px 40px rgba(36, 35, 31, 0.05);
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
  color: #242621;
  font-size: 16px;
  font-weight: 750;
  line-height: 1.35;
}

.collapse-text,
.latency {
  color: #7b7b72;
  font-size: 12px;
}

.kb-context {
  display: grid;
  grid-template-columns: 38px minmax(0, 1fr) auto;
  gap: 12px;
  align-items: center;
  border-radius: 14px;
  background: #fbfaf6;
  padding: 12px;
}

.kb-token {
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  border-radius: 12px;
  background: #e5eee7;
  color: #2f6d55;
  font-size: 14px;
  font-weight: 800;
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
  color: #232620;
  font-size: 14px;
  font-weight: 750;
}

.kb-copy span {
  color: #76766d;
  font-size: 12px;
}

.connect-state {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: #928a73;
  font-size: 12px;
  font-weight: 700;
}

.connect-state.active {
  color: #2f7b5d;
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
  color: #85857b;
  font-size: 12px;
}

.overview-list dd {
  margin: 0;
  color: #292a25;
  font-size: 15px;
  font-weight: 750;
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
  color: #77776f;
  font-size: 13px;
}

.step-row small {
  color: #8b8b82;
  font-size: 12px;
}

.step-icon {
  display: grid;
  place-items: center;
  width: 18px;
  height: 18px;
  border-radius: 999px;
  background: #f0eee8;
  color: #aaa49a;
}

.step-row.done,
.step-row.active {
  color: #2f6d55;
}

.step-row.done .step-icon,
.step-row.active .step-icon {
  background: #e1f0e7;
  color: #2f7b5d;
}

.trace-note,
.trace-error,
.empty-state {
  margin: 4px 0 0;
  color: #7b7b72;
  font-size: 12px;
  line-height: 1.6;
}

.trace-error {
  color: #a4463a;
}

.source-list {
  display: grid;
  gap: 10px;
}

.source-row {
  display: grid;
  grid-template-columns: 22px minmax(0, 1fr);
  gap: 10px;
}

.source-index {
  display: grid;
  place-items: center;
  width: 20px;
  height: 20px;
  border-radius: 7px;
  background: #edf3ef;
  color: #3c6d58;
  font-size: 12px;
  font-weight: 800;
}

.source-row strong {
  display: block;
  color: #2c2d29;
  font-size: 13px;
  font-weight: 750;
  line-height: 1.45;
}

.source-row small,
.source-row p {
  display: block;
  margin: 3px 0 0;
  color: #7b7b72;
  font-size: 12px;
  line-height: 1.55;
}
</style>
