<script setup lang="ts">
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  BookOpenCheck,
  CheckCircle2,
  Clock3,
  Database,
  Pause,
  RefreshCw,
  ShieldCheck,
} from "@lucide/vue";
import { computed } from "vue";

import type { DashboardStatusItem, OverviewDashboardModel } from "./dashboardModel";
import OverviewTrendChart from "./OverviewTrendChart.vue";
import RouteWaffle from "./RouteWaffle.vue";

const props = withDefaults(
  defineProps<{
    model: OverviewDashboardModel;
    refreshing?: boolean;
    autoRefreshPaused?: boolean;
    preview?: boolean;
  }>(),
  { refreshing: false, autoRefreshPaused: false, preview: false },
);

const emit = defineEmits<{
  refresh: [];
  toggleAutoRefresh: [];
  openRequest: [id: string];
  openBadCase: [id: string];
  openKnowledgeBase: [id: string];
  selectRoute: [id: string];
}>();

const statusIcon = {
  runtime: Activity,
  observability: Database,
  knowledge: BookOpenCheck,
} as const;

const attentionCount = computed(
  () => props.model.attentionRequests.length + props.model.badCases.length,
);

function toneLabel(item: DashboardStatusItem): string {
  if (item.tone === "ready") return "正常";
  if (item.tone === "partial") return "覆盖不完整";
  if (item.tone === "attention") return "需要关注";
  return "当前不可用";
}
</script>

<template>
  <main class="overview-dashboard" aria-labelledby="dashboard-title">
    <header class="dashboard-header">
      <div>
        <div class="eyebrow-row">
          <span class="eyebrow">SYSTEM OBSERVABILITY</span>
          <span v-if="preview" class="preview-chip">高保真原型 · 测试数据</span>
        </div>
        <h1 id="dashboard-title">运行总览</h1>
        <p>先确认基础运行时、观测数据与知识库状态，再处理需要关注的问题。</p>
      </div>
      <div class="refresh-area" aria-label="刷新控制">
        <span class="snapshot-time">最近更新 {{ model.generatedAt }}</span>
        <button
          type="button"
          class="quiet-button"
          :aria-pressed="autoRefreshPaused"
          @click="emit('toggleAutoRefresh')"
        >
          <Pause :size="15" aria-hidden="true" />{{
            autoRefreshPaused ? "恢复自动刷新" : "暂停自动刷新"
          }}
        </button>
        <button
          type="button"
          class="primary-button"
          :disabled="refreshing"
          @click="emit('refresh')"
        >
          <RefreshCw :size="15" :class="{ spinning: refreshing }" aria-hidden="true" />{{
            refreshing ? "刷新中" : "立即刷新"
          }}
        </button>
      </div>
    </header>

    <section class="status-grid" aria-label="系统状态">
      <article
        v-for="item in model.statuses"
        :key="item.id"
        class="status-card"
        :class="`status-card--${item.tone}`"
      >
        <div class="status-icon" aria-hidden="true">
          <component :is="statusIcon[item.id]" :size="18" />
        </div>
        <div class="status-copy">
          <span>{{ item.label }}</span><strong>{{ item.status }}</strong><small>{{ item.detail }}</small>
        </div>
        <span class="status-tag"><span class="status-dot" aria-hidden="true" />{{ toneLabel(item) }}</span>
      </article>
    </section>

    <section class="metric-strip" aria-label="关键指标">
      <article v-for="metric in model.metrics" :key="metric.id" class="metric-item">
        <div class="metric-label">
          <span>{{ metric.label }}</span><span
            class="definition-mark"
            tabindex="0"
            :aria-label="`${metric.label}定义：${metric.definition}`"
            :title="metric.definition"
          >i</span>
        </div>
        <strong>{{ metric.value }}</strong>
        <small>{{ metric.comparison }}</small>
      </article>
    </section>

    <section class="surface trend-section">
      <header class="section-head">
        <div>
          <span class="section-index">01</span>
          <h2>七日流量与响应</h2>
          <p>{{ model.rangeLabel }} · {{ model.coverageLabel }}</p>
        </div>
        <Clock3 :size="18" aria-hidden="true" />
      </header>
      <OverviewTrendChart :points="model.trend" />
    </section>

    <section class="attention-grid" aria-label="待处理事项">
      <article class="surface list-panel">
        <header class="section-head compact">
          <div>
            <span class="section-index">02</span>
            <h2>需关注请求</h2>
            <p>由拒绝、执行失败或明显慢请求产生</p>
          </div>
          <span class="count-badge">{{ model.attentionRequests.length }}</span>
        </header>
        <button
          v-for="item in model.attentionRequests"
          :key="item.id"
          type="button"
          class="row-link"
          @click="emit('openRequest', item.id)"
        >
          <span class="row-icon attention"><AlertTriangle :size="15" aria-hidden="true" /></span>
          <span class="row-copy"><strong>{{ item.title }}</strong><small>{{ item.meta }}</small></span>
          <span class="row-reason">{{ item.reason }}</span><ArrowUpRight :size="15" aria-hidden="true" />
        </button>
      </article>

      <article class="surface list-panel">
        <header class="section-head compact">
          <div>
            <span class="section-index">03</span>
            <h2>待复核 Bad Cases</h2>
            <p>人工确认后才进入修复与评测闭环</p>
          </div>
          <span class="count-badge">{{ model.badCases.length }}</span>
        </header>
        <button
          v-for="item in model.badCases"
          :key="item.id"
          type="button"
          class="row-link"
          @click="emit('openBadCase', item.id)"
        >
          <span class="row-icon"><ShieldCheck :size="15" aria-hidden="true" /></span>
          <span class="row-copy"><strong>{{ item.title }}</strong><small>{{ item.meta }}</small></span>
          <span class="row-reason">{{ item.reason }}</span><ArrowUpRight :size="15" aria-hidden="true" />
        </button>
      </article>
    </section>

    <section class="detail-grid">
      <article class="surface">
        <header class="section-head compact">
          <div>
            <span class="section-index">04</span>
            <h2>路由构成</h2>
            <p>每个圆点代表区间内 1% 的请求</p>
          </div>
        </header>
        <RouteWaffle :items="model.routeShare" @select="emit('selectRoute', $event)" />
      </article>

      <article class="surface list-panel knowledge-panel">
        <header class="section-head compact">
          <div>
            <span class="section-index">05</span>
            <h2>知识库运行明细</h2>
            <p>当前授权范围内的索引与可检索状态</p>
          </div>
          <BookOpenCheck :size="18" aria-hidden="true" />
        </header>
        <button
          v-for="item in model.knowledgeBases"
          :key="item.id"
          type="button"
          class="kb-row"
          @click="emit('openKnowledgeBase', item.id)"
        >
          <span class="kb-state" :class="`kb-state--${item.tone}`"><CheckCircle2 v-if="item.tone === 'ready'" :size="15" /><AlertTriangle
            v-else
            :size="15"
          /></span>
          <span class="row-copy"><strong>{{ item.name }}</strong><small>{{ item.files }} 个文件 · {{ item.detail }}</small></span>
          <span class="status-text" :class="`status-text--${item.tone}`">{{ item.status }}</span><ArrowUpRight :size="15" aria-hidden="true" />
        </button>
      </article>
    </section>

    <footer class="dashboard-foot">
      <span>本页共有 {{ attentionCount }} 个可继续处理的事项。</span>
      <span>状态、时间范围与指标口径均以文字说明，不依赖颜色判断。</span>
    </footer>
  </main>
</template>

<style scoped>
.overview-dashboard {
  display: grid;
  gap: 16px;
  width: 100%;
  max-width: var(--workspace-content-max);
  margin: 0 auto;
  color: var(--console-text-primary);
}
.dashboard-header {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 28px;
  padding: 6px 2px 8px;
}
.eyebrow-row {
  display: flex;
  align-items: center;
  gap: 10px;
}
.eyebrow {
  color: var(--console-primary-ink);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.16em;
}
.preview-chip,
.count-badge {
  display: inline-flex;
  align-items: center;
  min-height: 22px;
  padding: 0 8px;
  border: 1px solid var(--console-border-strong);
  border-radius: 999px;
  background: rgba(255, 254, 250, 0.72);
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
}
h1 {
  margin: 7px 0 4px;
  font-family: var(--font-serif, Georgia, serif);
  font-size: clamp(30px, 3vw, 44px);
  font-weight: var(--weight-semibold);
  letter-spacing: -0.035em;
}
.dashboard-header p {
  margin: 0;
  color: var(--console-text-secondary);
  font-size: var(--text-body);
}
.refresh-area {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  flex-wrap: wrap;
}
.snapshot-time {
  margin-right: 4px;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}
button {
  font: inherit;
}
.quiet-button,
.primary-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 36px;
  padding: 0 12px;
  border-radius: 7px;
  cursor: pointer;
}
.quiet-button {
  border: 1px solid var(--console-border-strong);
  background: var(--console-card-bg);
  color: var(--console-text-secondary);
}
.primary-button {
  border: 1px solid var(--console-primary);
  background: var(--console-primary);
  color: var(--c-on-brand);
}
.quiet-button:hover,
.quiet-button:focus-visible {
  border-color: var(--console-primary);
  color: var(--console-primary-ink);
  outline: none;
}
.primary-button:hover,
.primary-button:focus-visible {
  background: var(--console-primary-active);
  outline: 2px solid rgba(47, 109, 85, 0.22);
  outline-offset: 2px;
}
.primary-button:disabled {
  opacity: 0.65;
  cursor: wait;
}
.spinning {
  animation: spin 0.8s linear infinite;
}
.status-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 10px;
}
.status-card {
  position: relative;
  display: grid;
  grid-template-columns: 40px 1fr auto;
  align-items: start;
  gap: 11px;
  min-height: 92px;
  padding: 14px;
  overflow: hidden;
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  background: var(--console-card-bg);
  box-shadow: var(--console-card-shadow-soft);
}
.status-card::before {
  position: absolute;
  inset: 0 auto 0 0;
  width: 3px;
  content: "";
  background: var(--status-color);
}
.status-card--ready {
  --status-color: var(--console-success);
  --status-soft: var(--console-success-soft);
}
.status-card--partial {
  --status-color: var(--console-warning);
  --status-soft: var(--console-warning-soft);
}
.status-card--attention,
.status-card--unavailable {
  --status-color: var(--console-danger);
  --status-soft: var(--console-danger-soft);
}
.status-icon {
  display: grid;
  place-items: center;
  width: 36px;
  height: 36px;
  border-radius: 7px;
  background: var(--status-soft);
  color: var(--status-color);
}
.status-copy {
  display: grid;
  gap: 2px;
  min-width: 0;
}
.status-copy > span {
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
}
.status-copy strong {
  font-size: 17px;
}
.status-copy small {
  overflow: hidden;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.status-tag {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--status-color);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}
.status-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: currentColor;
}
.metric-strip {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  overflow: hidden;
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  background: var(--console-card-bg);
  box-shadow: var(--console-card-shadow-soft);
}
.metric-item {
  min-width: 0;
  padding: 15px 17px 14px;
  border-right: 1px solid var(--console-border);
}
.metric-item:last-child {
  border-right: 0;
}
.metric-label {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
}
.definition-mark {
  display: inline-grid;
  place-items: center;
  width: 15px;
  height: 15px;
  border: 1px solid var(--console-border-strong);
  border-radius: 50%;
  color: var(--console-text-muted);
  font-family: var(--font-sans);
  font-size: var(--text-caption);
  cursor: help;
}
.metric-item > strong {
  display: block;
  margin: 7px 0 3px;
  font-size: clamp(24px, 2.2vw, 31px);
  font-weight: var(--weight-semibold);
  letter-spacing: -0.03em;
  font-variant-numeric: tabular-nums;
}
.metric-item > small {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}
.surface {
  min-width: 0;
  padding: 16px;
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  background: var(--console-card-bg);
  box-shadow: var(--console-card-shadow-soft);
}
.section-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  min-height: 48px;
  margin-bottom: 10px;
}
.section-head > div {
  display: grid;
  grid-template-columns: 28px auto;
  column-gap: 8px;
  align-items: baseline;
}
.section-index {
  grid-row: 1 / span 2;
  color: var(--console-primary-ink);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.08em;
}
h2 {
  margin: 0;
  font-size: var(--text-chat);
  font-weight: var(--weight-semibold);
}
.section-head p {
  grid-column: 2;
  margin: 3px 0 0;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}
.section-head > svg {
  color: var(--console-text-muted);
}
.section-head.compact {
  min-height: 44px;
  margin-bottom: 6px;
}
.attention-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
}
.detail-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.08fr) minmax(0, 0.92fr);
  gap: 16px;
}
.list-panel {
  padding-bottom: 8px;
}
.row-link,
.kb-row {
  display: grid;
  grid-template-columns: 30px minmax(0, 1fr) auto 16px;
  align-items: center;
  gap: 9px;
  width: 100%;
  min-height: 56px;
  padding: 8px 4px;
  border: 0;
  border-top: 1px solid var(--console-border);
  background: transparent;
  color: inherit;
  text-align: left;
  cursor: pointer;
}
.row-link:hover,
.row-link:focus-visible,
.kb-row:hover,
.kb-row:focus-visible {
  background: rgba(232, 242, 238, 0.72);
  outline: none;
}
.row-icon,
.kb-state {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  border-radius: 6px;
  background: var(--console-primary-soft);
  color: var(--console-primary-ink);
}
.row-icon.attention {
  background: var(--console-warning-soft);
  color: var(--console-warning);
}
.row-copy {
  display: grid;
  gap: 3px;
  min-width: 0;
}
.row-copy strong {
  overflow: hidden;
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.row-copy small {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}
.row-reason {
  max-width: 180px;
  overflow: hidden;
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.row-link > svg,
.kb-row > svg {
  color: var(--console-text-muted);
}
.kb-state--ready {
  background: var(--console-success-soft);
  color: var(--console-success);
}
.kb-state--attention,
.kb-state--partial,
.kb-state--unavailable {
  background: var(--console-warning-soft);
  color: var(--console-warning);
}
.status-text {
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}
.status-text--ready {
  color: var(--console-success);
}
.status-text--attention,
.status-text--partial,
.status-text--unavailable {
  color: var(--console-warning);
}
.dashboard-foot {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  padding: 3px 2px 14px;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}
@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
@media (max-width: 1100px) {
  .metric-strip {
    grid-template-columns: repeat(6, 1fr);
  }
  .metric-item {
    grid-column: span 2;
  }
  .metric-item:nth-child(3),
  .metric-item:nth-child(5) {
    border-right: 0;
  }
  .metric-item:nth-child(n + 4) {
    border-top: 1px solid var(--console-border);
  }
  .metric-item:nth-child(n + 4) {
    grid-column: span 3;
  }
  .attention-grid,
  .detail-grid {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 900px) {
  .overview-dashboard {
    gap: 12px;
  }
  .dashboard-header {
    align-items: flex-start;
    flex-direction: column;
  }
  .refresh-area {
    justify-content: flex-start;
  }
  .status-grid {
    grid-template-columns: 1fr;
  }
  .metric-strip {
    grid-template-columns: repeat(2, 1fr);
  }
  .metric-item,
  .metric-item:nth-child(n + 4) {
    grid-column: auto;
  }
  .metric-item,
  .metric-item:nth-child(3),
  .metric-item:nth-child(5) {
    border-right: 1px solid var(--console-border);
    border-top: 1px solid var(--console-border);
  }
  .metric-item:nth-child(-n + 2) {
    border-top: 0;
  }
  .metric-item:nth-child(even),
  .metric-item:last-child {
    border-right: 0;
  }
  .row-reason {
    display: none;
  }
  .dashboard-foot {
    flex-direction: column;
  }
}
@media (max-width: 520px) {
  .metric-strip {
    grid-template-columns: 1fr;
  }
  .metric-item,
  .metric-item:nth-child(-n + 2) {
    border-top: 1px solid var(--console-border);
    border-right: 0;
  }
  .metric-item:first-child {
    border-top: 0;
  }
  .status-card {
    grid-template-columns: 40px 1fr;
  }
  .status-tag {
    grid-column: 2;
  }
  .snapshot-time {
    flex-basis: 100%;
  }
}
@media (prefers-reduced-motion: reduce) {
  .spinning {
    animation: none;
  }
}
</style>
