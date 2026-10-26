<script setup lang="ts">
import { computed } from "vue";

import type {
  OperationAvailabilityStatus,
  OperationMetricDto,
  OperationMetricName,
  OperationMetricUnit,
  OperationOverallStatus,
  OperationSnapshotDto,
  OperationSourceKind,
} from "@/modules/console/api/types";
import OperationStageRail from "@/modules/console/components/operations/OperationStageRail.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

const props = defineProps<{ snapshot: OperationSnapshotDto }>();

const overallStatusLabels: Record<OperationOverallStatus, string> = {
  complete: "完整快照",
  partial: "部分数据",
  legacy_only: "仅 Legacy",
  failed: "运行失败",
  refused: "请求拒绝",
  clarification_required: "需要澄清",
};

const sourceLabels: Record<OperationSourceKind, string> = {
  query_log: "Query Log",
  audit: "审计",
  runtime_span: "运行 Span",
  evidence_store: "Evidence Store",
};

const availabilityLabels: Record<OperationAvailabilityStatus, string> = {
  available: "可用",
  not_recorded: "未记录",
  disabled: "已停用",
  expired: "已过期",
  unavailable: "不可用",
  rejected: "已拒绝",
};

const metricLabels: Partial<Record<OperationMetricName, string>> = {
  "routing.goal_count": "路由目标",
  "routing.missing_requirement_count": "缺失需求",
  "execution.node_count": "执行节点",
  "execution.failed_node_count": "失败节点",
  "execution.round_count": "执行轮次",
  "execution.tool_call_count": "工具调用",
  "evidence.item_count": "证据项",
  "evidence.requirement_count": "证据需求",
  "evidence.covered_requirement_count": "已覆盖需求",
  "evidence.conflict_count": "证据冲突",
  "evidence.limitation_count": "证据限制",
  "analysis.candidate_claim_count": "候选声明",
  "analysis.verified_claim_count": "已验证声明",
  "analysis.rejected_claim_count": "拒绝声明",
  "analysis.limitation_count": "分析限制",
  "delivery.section_count": "交付章节",
  "delivery.block_count": "交付区块",
  "delivery.citation_count": "引用数量",
};

interface VisibleMetric {
  key: string;
  label: string;
  value: number;
  unit: OperationMetricUnit;
}

function presentMetric(metric: OperationMetricDto, layer: string): VisibleMetric | null {
  const label = metricLabels[metric.name];
  if (!label) return null;
  return { key: `${layer}:${metric.name}`, label, value: metric.value, unit: metric.unit };
}

function isVisibleMetric(metric: VisibleMetric | null): metric is VisibleMetric {
  return metric !== null;
}

const visibleStageMetrics = computed(() =>
  props.snapshot.stages
    .flatMap((stage) => stage.metrics.map((metric) => presentMetric(metric, stage.layer)))
    .filter(isVisibleMetric),
);

function overallTone(status: OperationOverallStatus): "success" | "warning" | "danger" | "info" {
  if (status === "complete") return "success";
  if (status === "failed" || status === "refused") return "danger";
  if (status === "partial" || status === "clarification_required") return "warning";
  return "info";
}

function availabilityTone(
  status: OperationAvailabilityStatus,
): "success" | "warning" | "danger" | "neutral" {
  if (status === "available") return "success";
  if (status === "unavailable" || status === "rejected") return "danger";
  if (status === "disabled" || status === "expired") return "warning";
  return "neutral";
}

function metricValue(value: number, unit: OperationMetricUnit): string {
  if (unit === "fraction") return `${Math.round(value * 1000) / 10}%`;
  return `${value.toLocaleString("zh-CN")} ${unit === "count" ? "" : unit}`.trim();
}

function formatTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false });
}
</script>

<template>
  <article class="snapshot" aria-live="polite">
    <header class="snapshot-header">
      <div>
        <span class="eyebrow">运行诊断</span>
        <h4>五层运行快照</h4>
        <p class="snapshot-time">诊断汇总时间 · {{ formatTime(snapshot.generatedAt) }}</p>
      </div>
      <StatusBadge :tone="overallTone(snapshot.overallStatus)">
        {{ overallStatusLabels[snapshot.overallStatus] }}
      </StatusBadge>
    </header>

    <p v-if="snapshot.overallStatus === 'partial'" class="partial-note" role="status">
      此请求包含兼容执行路径或部分采集信息；请分别查看阶段结果与采集详情。
    </p>
    <OperationStageRail :key="snapshot.requestId" :stages="snapshot.stages" />

    <section class="metrics-section" aria-label="运行指标">
      <div class="section-heading">
        <h5>运行指标</h5>
        <span>{{ visibleStageMetrics.length }} 项</span>
      </div>
      <div v-if="visibleStageMetrics.length" class="metric-grid">
        <div v-for="metric in visibleStageMetrics" :key="metric.key">
          <span>{{ metric.label }}</span
          ><strong>{{ metricValue(metric.value, metric.unit) }}</strong>
        </div>
      </div>
      <p v-else class="empty-note">该请求未采集阶段计数，不代表请求没有执行。</p>
    </section>

    <details class="technical-details" :key="snapshot.requestId">
      <summary>版本与采集详情 <span>运行版本 · 数据来源 · 审计摘要</span></summary>
      <p class="request-id">请求 ID · {{ snapshot.requestId }}</p>
      <p class="empty-note detail-note">
        按请求发生时保存的记录汇总。缺失信息不由前端估算，不适用的阶段不表示执行失败。
      </p>
      <dl class="runtime-meta">
        <div>
          <dt>Release</dt>
          <dd>{{ snapshot.runtime.releaseId || "未记录" }}</dd>
        </div>
        <div>
          <dt>能力注册表</dt>
          <dd>{{ snapshot.runtime.capabilityRegistryVersion || "未记录" }}</dd>
        </div>
        <div>
          <dt>数据配置</dt>
          <dd>{{ snapshot.runtime.dataProfileVersion || "未记录" }}</dd>
        </div>
      </dl>
      <div class="snapshot-details">
        <section aria-labelledby="snapshot-availability-title">
          <div class="section-heading">
            <h5 id="snapshot-availability-title">数据可用性</h5>
            <span>{{ snapshot.availability.length }} 个来源</span>
          </div>
          <ul class="availability-list">
            <li v-for="source in snapshot.availability" :key="source.sourceKind">
              <span>{{ sourceLabels[source.sourceKind] }}</span>
              <StatusBadge :tone="availabilityTone(source.status)">
                {{ availabilityLabels[source.status] }}
              </StatusBadge>
              <code :title="source.reasonCodes.join(', ')">
                {{ source.reasonCodes[0] || "无附加原因" }}
              </code>
            </li>
          </ul>
        </section>
      </div>

      <footer class="audit-summary" aria-label="审计摘要">
        <strong>审计摘要</strong>
        <template
          v-if="
            snapshot.availability.some(
              (source) => source.sourceKind === 'audit' && source.status === 'available',
            )
          "
        >
          <span>记录 {{ snapshot.auditSummary.recordCount }}</span>
          <span>允许 {{ snapshot.auditSummary.allowedCount }}</span>
          <span>拒绝 {{ snapshot.auditSummary.deniedCount }}</span>
          <span>失败 {{ snapshot.auditSummary.failedCount }}</span>
        </template>
        <span v-else>未读取到对应的业务数据访问审计，不能据此判断全部审计正常。</span>
      </footer>
    </details>
  </article>
</template>

<style scoped>
.snapshot {
  container-type: inline-size;
  min-width: 0;
  padding: 24px;
  margin-bottom: 16px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: 12px;
  font-family: var(--font-sans);
}
.snapshot-header,
.section-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}
.snapshot-header {
  margin-bottom: 20px;
  flex-wrap: wrap;
}
.eyebrow {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}
h4,
h5,
p,
dl,
dd {
  margin: 0;
}
h4 {
  margin: 4px 0 8px;
  color: var(--console-text-primary);
  font-size: var(--text-chat);
}
.snapshot-time {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}
.partial-note {
  margin-bottom: 18px;
  padding-left: 10px;
  border-left: 2px solid var(--console-warning);
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
  line-height: 1.6;
}
.metrics-section {
  margin: 22px 0;
}
.section-heading {
  margin-bottom: 12px;
}
h5 {
  font-size: var(--text-label);
}
.section-heading span,
.empty-note {
  font-size: var(--text-caption);
  color: var(--console-text-muted);
  line-height: 1.6;
}
.metric-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 16px 32px;
}
.metric-grid div {
  display: flex;
  align-items: baseline;
  gap: 14px;
}
.metric-grid span {
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
}
.metric-grid strong {
  font-size: var(--text-chat);
  color: var(--console-primary-ink);
  font-variant-numeric: tabular-nums;
}
.technical-details {
  border-top: 1px solid var(--console-border);
}
summary {
  padding: 16px 0 0;
  cursor: pointer;
  color: var(--console-text-primary);
  font-size: var(--text-label);
}
summary span {
  margin-left: 14px;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}
summary:focus-visible {
  outline: 2px solid var(--console-primary-ink);
  outline-offset: 4px;
}
.detail-note {
  margin: 8px 0 16px;
}
.request-id {
  margin-top: 18px;
  color: var(--console-text-muted);
  font-family: var(--font-mono);
  font-size: var(--text-caption);
  overflow-wrap: anywhere;
}
.runtime-meta {
  display: grid;
  gap: 12px;
  padding-bottom: 18px;
}
.runtime-meta div {
  display: grid;
  grid-template-columns: 100px minmax(0, 1fr);
  gap: 16px;
}
dt {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}
dd {
  color: var(--console-text-secondary);
  font-family: var(--font-mono);
  font-size: var(--text-caption);
  overflow-wrap: anywhere;
}
.snapshot-details {
  padding: 18px 0;
  border-top: 1px solid var(--console-border);
}
.availability-list {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px 24px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.availability-list li {
  display: grid;
  grid-template-columns: 1fr auto;
  align-items: center;
  gap: 6px;
  font-size: var(--text-caption);
}
.availability-list code {
  grid-column: 1/-1;
  font-size: var(--text-caption);
  color: var(--console-text-muted);
  overflow-wrap: anywhere;
}
.audit-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  padding-top: 16px;
  border-top: 1px solid var(--console-border);
  font-size: var(--text-caption);
  color: var(--console-text-secondary);
  line-height: 1.6;
}
.audit-summary strong {
  color: var(--console-text-primary);
}
@container (max-width:620px) {
  summary span {
    display: none;
  }
  .availability-list {
    grid-template-columns: 1fr;
  }
}
</style>
