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
        <span class="eyebrow">OPERATION SNAPSHOT V1</span>
        <h4>五层运行快照</h4>
        <p>{{ snapshot.requestId }}</p>
      </div>
      <StatusBadge :tone="overallTone(snapshot.overallStatus)">
        {{ overallStatusLabels[snapshot.overallStatus] }}
      </StatusBadge>
    </header>

    <p v-if="snapshot.overallStatus === 'partial'" class="partial-note" role="status">
      部分数据：仅展示已记录且通过治理白名单的运行事实，缺失阶段不会由前端估算。
    </p>

    <dl class="runtime-meta">
      <div>
        <dt>生成时间</dt>
        <dd>{{ formatTime(snapshot.generatedAt) }}</dd>
      </div>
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

    <OperationStageRail :stages="snapshot.stages" />

    <div class="snapshot-details">
      <section aria-labelledby="snapshot-metrics-title">
        <div class="section-heading">
          <h5 id="snapshot-metrics-title">运行指标</h5>
          <span>{{ visibleStageMetrics.length }} 项</span>
        </div>
        <div v-if="visibleStageMetrics.length" class="metric-grid">
          <div v-for="metric in visibleStageMetrics" :key="metric.key">
            <span>{{ metric.label }}</span>
            <strong>{{ metricValue(metric.value, metric.unit) }}</strong>
          </div>
        </div>
        <p v-else class="empty-note">当前快照没有可展示的白名单指标。</p>
      </section>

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
      <span>记录 {{ snapshot.auditSummary.recordCount }}</span>
      <span>允许 {{ snapshot.auditSummary.allowedCount }}</span>
      <span>拒绝 {{ snapshot.auditSummary.deniedCount }}</span>
      <span>失败 {{ snapshot.auditSummary.failedCount }}</span>
    </footer>
  </article>
</template>

<style scoped>
.snapshot {
  display: grid;
  gap: 13px;
  min-width: 0;
  padding: 14px;
  margin-bottom: 14px;
  background: #fbfaf5;
  border: 1px solid var(--console-border);
  border-radius: 11px;
}

.snapshot-header,
.section-heading,
.audit-summary {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}

.eyebrow {
  color: var(--console-primary-ink);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.12em;
}

h4,
h5,
p,
dl,
dd {
  margin: 0;
}

h4 {
  margin-top: 2px;
  font-size: var(--text-chat);
}

.snapshot-header p {
  margin-top: 3px;
  overflow: hidden;
  color: var(--console-text-muted);
  font-family: var(--font-mono);
  font-size: var(--text-caption);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.partial-note {
  padding: 8px 10px;
  color: var(--console-warning);
  background: var(--console-warning-soft);
  border-radius: 7px;
  font-size: var(--text-caption);
}

.runtime-meta {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 7px;
}

.runtime-meta div {
  min-width: 0;
  padding: 8px 9px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: 7px;
}

dt {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}

dd {
  margin-top: 3px;
  overflow: hidden;
  color: var(--console-text-primary);
  font-family: var(--font-mono);
  font-size: var(--text-caption);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.snapshot-details {
  display: grid;
  grid-template-columns: minmax(0, 1.1fr) minmax(240px, 0.9fr);
  gap: 10px;
}

.snapshot-details > section {
  min-width: 0;
  padding: 10px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: 8px;
}

.section-heading {
  align-items: center;
  margin-bottom: 8px;
}

.section-heading h5 {
  font-size: var(--text-caption);
}

.section-heading span {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}

.metric-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
}

.metric-grid div {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 7px;
  min-width: 0;
  padding: 6px 7px;
  background: var(--console-neutral-soft);
  border-radius: 6px;
}

.metric-grid span,
.availability-list span,
.audit-summary span {
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
}

.metric-grid strong {
  color: var(--console-primary-ink);
  font-size: var(--text-caption);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.availability-list {
  display: grid;
  gap: 6px;
  max-height: 118px;
  margin: 0;
  padding: 0;
  overflow-y: auto;
  list-style: none;
}

.availability-list li {
  display: grid;
  grid-template-columns: minmax(90px, 1fr) auto;
  gap: 4px 8px;
  align-items: center;
}

.availability-list code {
  grid-column: 1 / -1;
  overflow: hidden;
  color: var(--console-text-muted);
  font-family: var(--font-mono);
  font-size: var(--text-caption);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.empty-note {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}

.audit-summary {
  justify-content: flex-start;
  padding-top: 9px;
  border-top: 1px solid var(--console-border);
}

.audit-summary strong {
  margin-right: auto;
  font-size: var(--text-caption);
}

@media (max-width: 900px) {
  .runtime-meta,
  .snapshot-details {
    grid-template-columns: 1fr 1fr;
  }

  .snapshot-details {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 600px) {
  .runtime-meta,
  .metric-grid {
    grid-template-columns: 1fr;
  }

  .audit-summary {
    flex-wrap: wrap;
  }
}
</style>
