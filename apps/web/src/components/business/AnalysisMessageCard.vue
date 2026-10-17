<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { BookOpen, Clock3, Database, Download, Eye, ShieldCheck } from "@lucide/vue";
import type { EChartsCoreOption } from "echarts/core";

import DynamicResultTable from "@/components/DynamicResultTable.vue";
import AnalysisEvidenceTrace from "@/components/business/AnalysisEvidenceTrace.vue";
import ReportPreviewDrawer from "@/components/business/ReportPreviewDrawer.vue";
import ReportInsightCard from "@/components/business/ReportInsightCard.vue";
import { freezeAnalysisReport, requestAnalysisDetails } from "@/api/business";
import {
  createReportExport,
  downloadReportExport,
  getReportExportStatus,
  getReportPreview,
  getReportPreviewHtml,
  type ReportPreviewModel,
  type ReportExportArtifact,
  type ReportSnapshotSummary,
} from "@/api/reportExport";
import ChartPanel from "@/modules/console/components/ChartPanel.vue";
import MetricCard from "@/modules/console/components/MetricCard.vue";
import { useAuthStore } from "@/stores/auth";
import type { CitationItem } from "@/types/events";
import type {
  AnalysisTable,
  AnalysisDetailPage,
  AnalyticsKpi,
  BusinessAnalyticsResponse,
  ChartPayload,
} from "@shared/analytics";

const props = withDefaults(
  defineProps<{
    response?: BusinessAnalyticsResponse | null;
    loading?: boolean;
    autoGenerateReport?: boolean;
  }>(),
  { response: null, loading: false, autoGenerateReport: false },
);
const emit = defineEmits<{ prompt: [message: string] }>();

const detailPage = ref<AnalysisDetailPage | null>(null);
const detailLoading = ref(false);
const detailError = ref("");
const detailModalOpen = ref(false);
const exportStatus = ref("");
const exportLoading = ref(false);
const pdfExportStatus = ref<"idle" | "queued" | "running" | "ready" | "failed">("idle");
const frozenReport = ref<ReportSnapshotSummary | null>(null);
const reportPreview = ref<ReportPreviewModel | null>(null);
const reportPreviewHtml = ref("");
const reportPreviewError = ref("");
const reportPreviewOpen = ref(false);
const reportPreviewStatus = ref<"idle" | "loading" | "ready" | "failed">("idle");
const reportSummaryStatus = ref<"idle" | "loading" | "ready" | "failed">("idle");
let frozenReportRequest: Promise<ReportSnapshotSummary> | null = null;
const DETAIL_PAGE_SIZE = 20;

const result = computed(() => props.response?.result ?? null);
const knowledgeEnrichment = computed(() => result.value?.knowledge_enrichment ?? null);
const presentation = computed(() => result.value?.presentation ?? null);
const primaryTable = computed(() => {
  const tables = result.value?.tables ?? [];
  const index = presentation.value?.primary_table_index;
  return index === null || index === undefined ? (tables[0] ?? null) : (tables[index] ?? null);
});
const primaryChart = computed(() => {
  const spec = presentation.value;
  if (spec?.primary_chart === "none") return null;
  if (spec?.primary_chart === "comparison_bar") {
    return { kind: "comparison_bar" as const, chart: null, table: primaryTable.value };
  }
  if (spec) {
    const chart =
      (spec.primary_chart_index === null
        ? null
        : result.value?.charts[spec.primary_chart_index ?? -1]) ??
      result.value?.charts.find((candidate) => candidate.chart_type === spec.primary_chart) ??
      result.value?.charts.find((candidate) => candidate.chart_type !== "table") ??
      null;
    return chart ? { kind: spec.primary_chart, chart, table: primaryTable.value } : null;
  }
  const chart = result.value?.charts.find((candidate) => candidate.chart_type !== "table");
  if (!chart || chart.chart_type === "table") return null;
  return { kind: chart.chart_type, chart, table: primaryTable.value };
});
const detailPageNumber = computed(() => {
  if (!detailPage.value) return 1;
  return Math.floor(detailPage.value.offset / DETAIL_PAGE_SIZE) + 1;
});
const detailPageCount = computed(() => {
  if (!detailPage.value) return 1;
  return Math.max(1, Math.ceil(detailPage.value.total_rows / DETAIL_PAGE_SIZE));
});
const detailNextDisabled = computed(
  () =>
    detailLoading.value ||
    !detailPage.value ||
    detailPage.value.offset + detailPage.value.rows.length >= detailPage.value.total_rows,
);
const pdfExportBusy = computed(
  () => pdfExportStatus.value === "queued" || pdfExportStatus.value === "running",
);

const METRIC_LABELS: Record<string, string> = {
  sales_amount_total: "销售额",
  sales_quantity_total: "销售数量",
  order_count: "订单数",
  avg_order_value: "平均客单价",
};

function metricLabel(metricId: string): string {
  return METRIC_LABELS[metricId] ?? metricId;
}

function metricIcon(metricId: string): string {
  if (metricId === "order_count") return "list";
  if (metricId === "sales_quantity_total") return "box";
  if (metricId === "avg_order_value") return "gauge";
  return "database";
}

function metricTone(metricId: string): "blue" | "success" | "warning" | "purple" {
  if (metricId === "order_count") return "blue";
  if (metricId === "sales_quantity_total") return "warning";
  if (metricId === "avg_order_value") return "purple";
  return "success";
}

function kpiValue(kpi: AnalyticsKpi): string {
  if (kpi.value === null) return "—";
  const formatted = formatDecimalString(kpi.value);
  if (kpi.metric_id === "sales_amount_total" || kpi.metric_id === "avg_order_value") {
    return `¥${formatted}`;
  }
  return formatted;
}

function kpiDelta(kpi: AnalyticsKpi): string {
  if (kpi.delta_pct !== undefined && kpi.delta_pct !== null) {
    return `${formatDecimalString(kpi.delta_pct)}%`;
  }
  return kpi.delta ? formatDecimalString(kpi.delta) : "";
}

function deltaUp(kpi: AnalyticsKpi): boolean {
  return !(kpi.delta ?? kpi.delta_pct ?? "").trim().startsWith("-");
}

function formatDecimalString(value: string): string {
  const sign = value.startsWith("-") ? "-" : "";
  const unsigned = sign ? value.slice(1) : value;
  const [integer, decimal] = unsigned.split(".");
  const grouped = (integer ?? "").replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${sign}${grouped}${decimal === undefined ? "" : `.${decimal}`}`;
}

function chartTitle(chart: ChartPayload | null, table?: AnalysisTable | null): string {
  if (presentation.value?.title) return presentation.value.title;
  if (table?.title) return table.title;
  return chart?.chart_type === "line"
    ? "时间趋势"
    : chart?.chart_type === "pie"
      ? "占比分布"
      : "排名分析";
}

function chartOption(
  kind: "line" | "bar" | "pie" | "comparison_bar",
  chart: ChartPayload | null,
  table?: AnalysisTable | null,
): EChartsCoreOption {
  if (kind === "comparison_bar") return comparisonOption();
  if (kind === "line" && chart) return lineOption(chart);
  if (kind === "pie") return pieOption(table ?? undefined);
  return barOption(table);
}

function comparisonOption(): EChartsCoreOption {
  const metricId = presentation.value?.primary_metric_id;
  const kpi = result.value?.kpis.find((item) => item.metric_id === metricId);
  const labels = presentation.value?.comparison_labels ?? ["对比期间", "当前期间"];
  return {
    xAxis: { type: "category", data: labels },
    yAxis: { type: "value" },
    series: [
      {
        name: metricLabel(metricId ?? "指标"),
        type: "bar",
        barMaxWidth: 46,
        data: [kpi?.previous_value ?? null, kpi?.value ?? null],
      },
    ],
  };
}

function lineOption(chart: ChartPayload): EChartsCoreOption {
  const series = chart.series.map((item) => {
    const data = arrayValue(item.data);
    return {
      name: metricLabel(stringValue(item.metric_id)),
      type: "line" as const,
      smooth: true,
      symbolSize: 7,
      data: data.map((entry) => (Array.isArray(entry) ? entry[1] : entry)),
    };
  });
  const firstData = arrayValue(chart.series[0]?.data);
  return {
    xAxis: {
      type: "category",
      boundaryGap: false,
      data: firstData.map((entry) => (Array.isArray(entry) ? String(entry[0] ?? "") : "")),
    },
    yAxis: { type: "value" },
    series,
  };
}

function barOption(table?: AnalysisTable | null): EChartsCoreOption {
  const rows = table?.rows ?? [];
  return {
    xAxis: {
      type: "category",
      data: rows.map((row) => rowLabel(row, table?.columns ?? [])),
      axisLabel: { interval: 0, rotate: rows.length > 6 ? 28 : 0 },
    },
    yAxis: { type: "value" },
    series: [
      {
        name: table?.columns.at(-1) ?? "数值",
        type: "bar",
        barMaxWidth: 42,
        data: rows.map((row) => row.at(-1)),
      },
    ],
  };
}

function pieOption(table?: AnalysisTable): EChartsCoreOption {
  const rows = table?.rows ?? [];
  return {
    tooltip: { trigger: "item" },
    legend: { type: "scroll", orient: "vertical", right: 0, top: 20, bottom: 20 },
    series: [
      {
        name: table?.title ?? "占比",
        type: "pie",
        radius: ["44%", "70%"],
        center: ["40%", "52%"],
        avoidLabelOverlap: true,
        data: rows.map((row) => ({
          name: rowLabel(row, table?.columns ?? [], 2),
          value: row.at(-2),
        })),
      },
    ],
  };
}

function rowLabel(row: unknown[], columns: string[], trailingValues = 1): string {
  const dimensionCount = Math.max(columns.length - trailingValues, 1);
  return row
    .slice(0, dimensionCount)
    .filter((value) => value !== null && value !== undefined && value !== "")
    .map(String)
    .join(" · ");
}

function arrayValue(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function stringValue(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function dateTimeLabel(value: string): string {
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? value
    : new Intl.DateTimeFormat("zh-CN", {
        dateStyle: "medium",
        timeStyle: "short",
        timeZone: "Asia/Shanghai",
      }).format(parsed);
}

function planRangeLabel(): string {
  const range = props.response?.decision.plan?.time_range;
  if (!range) return "待补充统计范围";
  return `${range.start} 至 ${range.end}`;
}

function citationTitle(citation: CitationItem): string {
  return citation.file_name || citation.table_id || citation.file_id || citation.citation_id;
}

async function loadDetailPage(offset = 0): Promise<void> {
  const detail = props.response?.detail;
  if (!detail || detailLoading.value) return;
  const auth = useAuthStore();
  if (!auth.isAuthenticated) {
    detailError.value = "登录会话已失效，请重新登录后查看明细。";
    return;
  }
  detailLoading.value = true;
  detailError.value = "";
  try {
    detailPage.value = await requestAnalysisDetails(detail.detail_id, {
      apiKey: auth.normalizedApiKey,
      offset,
      limit: DETAIL_PAGE_SIZE,
    });
  } catch (error) {
    detailError.value = error instanceof Error ? error.message : "明细加载失败。";
  } finally {
    detailLoading.value = false;
  }
}

async function openDetailModal(): Promise<void> {
  detailModalOpen.value = true;
  if (!detailPage.value) {
    await loadDetailPage(0);
  }
}

function closeDetailModal(): void {
  if (!detailLoading.value) {
    detailModalOpen.value = false;
  }
}

async function exportAnalysis(): Promise<void> {
  const detail = props.response?.detail;
  if (!detail || exportLoading.value) return;
  const auth = useAuthStore();
  if (!auth.isAuthenticated) {
    exportStatus.value = "登录会话已失效，请重新登录后导出。";
    return;
  }
  exportLoading.value = true;
  exportStatus.value = "正在固化分析快照...";
  try {
    const report = await ensureFrozenReport();
    exportStatus.value = "正在生成正式业务 XLSX...";
    const artifact = await createReportExport(report, "xlsx", {
      headers: auth.authHeaders(),
    });
    await downloadReportExport(artifact, { headers: auth.authHeaders() });
    exportStatus.value = "正式业务 XLSX 已生成并下载。";
  } catch (error) {
    exportStatus.value = error instanceof Error ? error.message : "导出失败。";
  } finally {
    exportLoading.value = false;
  }
}

async function exportPdf(): Promise<void> {
  const detail = props.response?.detail;
  if (!detail || pdfExportStatus.value === "queued" || pdfExportStatus.value === "running") return;
  const auth = useAuthStore();
  if (!auth.isAuthenticated) {
    exportStatus.value = "登录会话已失效，请重新登录后导出。";
    return;
  }
  pdfExportStatus.value = "queued";
  exportStatus.value = "正在固化分析快照...";
  try {
    const report = await ensureFrozenReport();
    const options = { headers: auth.authHeaders() };
    exportStatus.value = "PDF 已进入生成队列...";
    let artifact = await createReportExport(report, "pdf", options);
    pdfExportStatus.value =
      artifact.status === "queued" || artifact.status === "running"
        ? artifact.status
        : artifact.status === "ready"
          ? "ready"
          : "failed";
    if (artifact.status !== "ready") {
      artifact = await waitForPdfArtifact(artifact, options);
    }
    await downloadReportExport(artifact, options);
    pdfExportStatus.value = "ready";
    exportStatus.value = "正式 PDF 已生成并下载。";
  } catch (error) {
    pdfExportStatus.value = "failed";
    exportStatus.value = error instanceof Error ? error.message : "PDF 导出失败，请稍后重试。";
  }
}

async function waitForPdfArtifact(
  initial: ReportExportArtifact,
  options: { headers: HeadersInit },
): Promise<ReportExportArtifact> {
  let artifact = initial;
  for (let attempt = 0; attempt < 80; attempt += 1) {
    if (artifact.status === "ready") return artifact;
    if (artifact.status === "failed" || artifact.status === "denied") {
      throw new Error(artifact.error_message ?? "PDF 生成失败，请稍后重试。");
    }
    pdfExportStatus.value = artifact.status === "queued" ? "queued" : "running";
    exportStatus.value = artifact.status === "queued" ? "PDF 排队中..." : "正在生成正式 PDF...";
    await delay(750);
    artifact = await getReportExportStatus(artifact.report_id, artifact.artifact_id, options);
  }
  throw new Error("PDF 生成超时，请稍后重试。已生成的任务仍可从导出中心查看。");
}

function delay(milliseconds: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, milliseconds));
}

function pdfButtonLabel(): string {
  if (pdfExportStatus.value === "queued") return "PDF 排队中...";
  if (pdfExportStatus.value === "running") return "PDF 生成中...";
  if (pdfExportStatus.value === "failed") return "重试 PDF";
  if (pdfExportStatus.value === "ready") return "重新下载 PDF";
  return "导出正式 PDF";
}

async function ensureFrozenReport(): Promise<ReportSnapshotSummary> {
  if (frozenReport.value) return frozenReport.value;
  if (frozenReportRequest) return frozenReportRequest;
  const detail = props.response?.detail;
  if (!detail) throw new Error("当前分析没有可固化的冻结明细。");
  const auth = useAuthStore();
  if (!auth.isAuthenticated) throw new Error("登录会话已失效，请重新登录后重试。");

  frozenReportRequest = freezeAnalysisReport(detail.detail_id, {
    apiKey: auth.normalizedApiKey,
  });
  try {
    frozenReport.value = await frozenReportRequest;
    return frozenReport.value;
  } finally {
    frozenReportRequest = null;
  }
}

async function openReportPreview(): Promise<void> {
  if (reportPreviewStatus.value === "loading") return;
  reportPreviewOpen.value = true;
  reportPreviewStatus.value = "loading";
  reportPreviewError.value = "";
  const auth = useAuthStore();
  try {
    const report = await ensureFrozenReport();
    const options = { headers: auth.authHeaders() };
    const [model, html] = await Promise.all([
      reportPreview.value ? Promise.resolve(reportPreview.value) : getReportPreview(report.report_id, options),
      getReportPreviewHtml(report.report_id, options),
    ]);
    reportPreview.value = model;
    reportPreviewHtml.value = html;
    reportPreviewStatus.value = "ready";
  } catch (error) {
    reportPreviewError.value = error instanceof Error ? error.message : "报告预览失败。";
    reportPreviewStatus.value = "failed";
  }
}

async function generateReportSummary(): Promise<void> {
  if (reportSummaryStatus.value === "loading" || reportPreview.value) return;
  const auth = useAuthStore();
  if (!auth.isAuthenticated) {
    exportStatus.value = "登录会话已失效，请重新登录后生成报告。";
    return;
  }
  reportSummaryStatus.value = "loading";
  exportStatus.value = "正在冻结分析快照并整理报告概要...";
  try {
    const report = await ensureFrozenReport();
    reportPreview.value = await getReportPreview(report.report_id, { headers: auth.authHeaders() });
    reportSummaryStatus.value = "ready";
    exportStatus.value = "销售分析报告已基于冻结快照生成。";
  } catch (error) {
    reportSummaryStatus.value = "failed";
    exportStatus.value = error instanceof Error ? error.message : "报告生成失败。";
  }
}

onMounted(() => {
  if (props.autoGenerateReport && props.response?.result && props.response.detail) {
    void generateReportSummary();
  }
});

function closeReportPreview(): void {
  reportPreviewOpen.value = false;
}
</script>

<template>
  <section class="analysis-card" aria-label="描述性分析结果">
    <template v-if="props.loading">
      <div class="analysis-card__loading-copy">
        <span class="analysis-card__pulse" />
        <div>
          <strong>正在计算分析结果</strong>
          <p>查询、统计与叙述校验正在依次执行。</p>
        </div>
      </div>
      <ChartPanel title="分析图表" :option="{}" :loading="true" :height="220" />
    </template>

    <template v-else-if="props.response">
      <header class="analysis-card__head">
        <div>
          <p class="analysis-card__eyebrow"><ShieldCheck :size="14" /> 确定性分析</p>
          <h2>{{ presentation?.title ?? "分析结果" }}</h2>
        </div>
        <span v-if="props.response.fallback_used" class="analysis-card__badge">模板已回退</span>
      </header>

      <div v-if="result" class="analysis-card__context">
        <span>{{ planRangeLabel() }}</span>
        <span>{{ props.response.source.source_name }}</span>
      </div>

      <div
        v-if="result?.kpis.length && presentation?.show_kpis !== false"
        class="analysis-card__metrics"
      >
        <MetricCard
          v-for="kpi in result.kpis"
          :key="kpi.metric_id"
          :icon="metricIcon(kpi.metric_id)"
          :label="metricLabel(kpi.metric_id)"
          :value="kpiValue(kpi)"
          :delta="kpiDelta(kpi)"
          :delta-up="deltaUp(kpi)"
          :tone="metricTone(kpi.metric_id)"
        />
      </div>

      <div v-if="primaryChart" class="analysis-card__charts">
        <ChartPanel
          :title="chartTitle(primaryChart.chart, primaryChart.table)"
          :subtitle="`${result?.row_count ?? 0} 条有效记录`"
          :time-range="result ? dateTimeLabel(result.data_as_of) : ''"
          :option="chartOption(primaryChart.kind, primaryChart.chart, primaryChart.table)"
          :empty="(primaryChart.table?.rows.length ?? 0) === 0"
          :height="280"
        />
      </div>

      <div v-if="result" class="analysis-card__summary">
        <p>{{ presentation?.summary ?? "本次结果由受治理查询确定性计算。" }}</p>
        <details v-if="props.response.narrative">
          <summary>查看完整分析说明</summary>
          <p class="analysis-card__narrative">{{ props.response.narrative }}</p>
        </details>
      </div>

      <AnalysisEvidenceTrace v-if="result?.analysis_trace" :trace="result.analysis_trace" />

      <div v-if="primaryTable" class="analysis-card__tables">
        <DynamicResultTable
          :title="primaryTable.title ?? '分析明细'"
          :columns="primaryTable.columns"
          :rows="primaryTable.rows"
        />
      </div>

      <section v-if="props.response.detail" class="analysis-card__details">
        <div class="analysis-card__details-head">
          <div>
            <strong>范围内明细</strong>
            <small>{{ props.response.detail.total_rows }} 条 · 仅显示权限允许字段</small>
          </div>
          <button type="button" :disabled="detailLoading" @click="openDetailModal">
            {{ detailLoading ? "加载中..." : "查看明细" }}
          </button>
        </div>
      </section>

      <aside
        v-if="knowledgeEnrichment"
        class="analysis-card__knowledge"
        aria-label="知识库背景信息"
      >
        <header>
          <span><BookOpen :size="18" /> 知识库背景</span>
          <small>{{ knowledgeEnrichment.citations.length }} 条引用</small>
        </header>
        <p class="analysis-card__disclaimer">{{ knowledgeEnrichment.disclaimer }}</p>
        <p class="analysis-card__knowledge-status">{{ knowledgeEnrichment.message }}</p>
        <ul v-if="knowledgeEnrichment.citations.length">
          <li v-for="citation in knowledgeEnrichment.citations" :key="citation.citation_id">
            <div>
              <b>{{ citationTitle(citation) }}</b>
              <small v-if="citation.page">第 {{ citation.page }} 页</small>
            </div>
            <p v-if="citation.preview_text">{{ citation.preview_text }}</p>
          </li>
        </ul>
      </aside>

      <ReportInsightCard
        v-if="reportPreview"
        :preview="reportPreview"
        :source-query-count="result?.source_query_ids.length ?? 0"
        :knowledge-available="Boolean(knowledgeEnrichment?.citations.length)"
        @open-report="openReportPreview"
        @open-detail="openDetailModal"
        @prompt="emit('prompt', $event)"
      />

      <footer v-if="result" class="analysis-card__meta">
        <div>
          <span><Clock3 :size="15" /> 数据截止 {{ dateTimeLabel(result.data_as_of) }}</span>
          <span :title="result.source_query_ids.join(', ')">
            <Database :size="15" /> 数据来源 {{ result.source_query_ids.length }} 项受治理查询
          </span>
        </div>
        <div class="analysis-card__export-action">
          <small v-if="exportStatus">{{ exportStatus }}</small>
          <button
            type="button"
            :disabled="!props.response.detail || reportSummaryStatus === 'loading' || reportPreviewStatus === 'loading'"
            @click="reportPreview ? openReportPreview() : generateReportSummary()"
          >
            <Eye :size="16" />
            {{
              reportSummaryStatus === "loading" || reportPreviewStatus === "loading"
                ? "报告生成中..."
                : reportPreview
                  ? "查看正式报告"
                  : "生成正式报告"
            }}
          </button>
          <button
            type="button"
            :disabled="!props.response.detail || exportLoading"
            @click="exportAnalysis"
          >
            <Download :size="16" /> {{ exportLoading ? "导出中..." : "导出正式 XLSX" }}
          </button>
          <button
            type="button"
            :disabled="!props.response.detail || pdfExportBusy"
            @click="exportPdf"
          >
            <Download :size="16" /> {{ pdfButtonLabel() }}
          </button>
        </div>
      </footer>

      <Teleport to="body">
        <div
          v-if="detailModalOpen"
          class="analysis-detail-modal-backdrop"
          @click.self="closeDetailModal"
        >
          <section
            class="analysis-detail-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="analysis-detail-modal-title"
          >
            <header class="analysis-detail-modal__head">
              <div>
                <p>范围内明细</p>
                <h3 id="analysis-detail-modal-title">全部可访问数据</h3>
                <span>
                  {{ detailPage?.total_rows ?? props.response.detail?.total_rows ?? 0 }} 条记录 · 每页
                  20 条
                </span>
              </div>
              <button
                type="button"
                title="关闭明细"
                :disabled="detailLoading"
                @click="closeDetailModal"
              >
                ×
              </button>
            </header>

            <p v-if="detailError" class="analysis-card__details-error">{{ detailError }}</p>
            <div v-else-if="detailLoading && !detailPage" class="analysis-detail-modal__loading">
              正在加载第 1 页明细…
            </div>
            <template v-else-if="detailPage">
              <DynamicResultTable
                :title="`明细记录 · 第 ${detailPageNumber} / ${detailPageCount} 页`"
                :columns="detailPage.columns"
                :rows="detailPage.rows"
              />
              <footer class="analysis-card__pager">
                <button
                  type="button"
                  :disabled="detailLoading || detailPage.offset === 0"
                  @click="loadDetailPage(Math.max(0, detailPage.offset - DETAIL_PAGE_SIZE))"
                >
                  上一页
                </button>
                <span>
                  第 {{ detailPageNumber }} / {{ detailPageCount }} 页 · 显示
                  {{ detailPage.offset + 1 }}–{{
                    Math.min(detailPage.offset + detailPage.rows.length, detailPage.total_rows)
                  }}
                  / {{ detailPage.total_rows }} 条
                </span>
                <button
                  type="button"
                  :disabled="detailNextDisabled"
                  @click="loadDetailPage(detailPage.offset + DETAIL_PAGE_SIZE)"
                >
                  {{ detailLoading ? "加载中…" : "下一页" }}
                </button>
              </footer>
            </template>
          </section>
        </div>
      </Teleport>

      <ReportPreviewDrawer
        :open="reportPreviewOpen"
        :status="reportPreviewStatus"
        :html="reportPreviewHtml"
        :error="reportPreviewError"
        :report-title="reportPreview?.report.title"
        :period-label="reportPreview?.report.period_label"
        :data-as-of="reportPreview?.data_as_of"
        @close="closeReportPreview"
        @retry="openReportPreview"
      />
    </template>
  </section>
</template>

<style scoped>
.analysis-card {
  display: grid;
  gap: 18px;
  width: 100%;
  border: 1px solid var(--c-border);
  border-radius: 18px;
  background: var(--panel-bg);
  box-shadow: var(--panel-shadow);
  padding: clamp(18px, 3vw, 28px);
}

.analysis-card__head,
.analysis-card__meta,
.analysis-card__loading-copy {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.analysis-card__eyebrow,
.analysis-card__head h2,
.analysis-card__narrative,
.analysis-card__loading-copy p {
  margin: 0;
}

.analysis-card__context {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}

.analysis-card__context span + span::before {
  content: "·";
  margin-right: 16px;
}

.analysis-card__eyebrow {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--c-brand-link);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.08em;
}

.analysis-card__head h2 {
  margin-top: 3px;
  font-size: 23px;
}

.analysis-card__badge {
  border-radius: 999px;
  background: var(--c-warning-soft);
  color: var(--c-warning);
  padding: 5px 10px;
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.analysis-card__narrative {
  border-left: 3px solid var(--c-brand);
  background: var(--c-brand-soft);
  color: var(--c-text);
  padding: 14px 16px;
  line-height: 1.8;
  white-space: pre-line;
}

.analysis-card__summary {
  border: 1px solid var(--c-border);
  border-radius: 12px;
  background: rgba(var(--c-brand-rgb), 0.035);
  padding: 12px 14px;
}

.analysis-card__summary > p,
.analysis-card__summary details p {
  margin: 0;
}

.analysis-card__summary > p {
  line-height: 1.65;
}

.analysis-card__summary details {
  margin-top: 8px;
}

.analysis-card__summary summary {
  width: fit-content;
  cursor: pointer;
  color: var(--c-brand-link);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.analysis-card__summary details .analysis-card__narrative {
  margin-top: 10px;
}

.analysis-card__metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 12px;
}

.analysis-card__charts {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 420px), 1fr));
  gap: 14px;
}

.analysis-card__tables {
  display: grid;
  gap: 12px;
}

.analysis-card__details {
  display: grid;
  gap: 10px;
  border-top: 1px solid var(--c-border);
  padding-top: 14px;
}

.analysis-card__details-head,
.analysis-card__pager {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.analysis-card__details-head > div {
  display: grid;
  gap: 2px;
}

.analysis-card__details-head small,
.analysis-card__pager,
.analysis-card__details-error {
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}

.analysis-card__details-head button,
.analysis-card__pager button {
  border: 1px solid var(--c-border-strong);
  border-radius: 8px;
  background: var(--c-surface);
  padding: 7px 11px;
  color: var(--c-text);
  font-weight: var(--weight-semibold);
}

.analysis-card__details-head button:disabled,
.analysis-card__pager button:disabled {
  cursor: not-allowed;
  opacity: 0.45;
}

.analysis-card__details-error {
  margin: 0;
  color: var(--c-danger);
}

.analysis-detail-modal-backdrop {
  position: fixed;
  z-index: 80;
  inset: 0;
  display: grid;
  place-items: center;
  background: rgba(27, 31, 27, 0.42);
  padding: 28px;
}

.analysis-detail-modal {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr) auto;
  gap: 16px;
  width: min(1240px, 94vw);
  max-height: min(780px, 88vh);
  overflow: hidden;
  border: 1px solid rgba(var(--c-brand-rgb), 0.18);
  border-radius: 18px;
  background: var(--c-surface-soft);
  box-shadow: 0 24px 68px rgba(22, 28, 23, 0.26);
  padding: 22px;
}

.analysis-detail-modal__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 18px;
  border-bottom: 1px solid var(--c-border);
  padding-bottom: 14px;
}

.analysis-detail-modal__head p,
.analysis-detail-modal__head h3,
.analysis-detail-modal__head span {
  margin: 0;
}

.analysis-detail-modal__head p {
  color: var(--c-brand-link);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.08em;
}

.analysis-detail-modal__head h3 {
  margin-top: 3px;
  color: var(--c-text);
  font-size: 21px;
}

.analysis-detail-modal__head span {
  display: block;
  margin-top: 5px;
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}

.analysis-detail-modal__head button {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border: 1px solid var(--c-border-strong);
  border-radius: 9px;
  background: var(--c-surface);
  color: var(--c-text-sub);
  font-size: 22px;
  line-height: 1;
}

.analysis-detail-modal__head button:hover:not(:disabled) {
  border-color: var(--c-brand);
  color: var(--c-brand-link);
}

.analysis-detail-modal__loading {
  display: grid;
  min-height: 240px;
  place-items: center;
  color: var(--c-text-sub);
  font-size: var(--text-body);
}

.analysis-detail-modal :deep(.result-table) {
  max-height: 100%;
  margin: 0;
}

.analysis-detail-modal :deep(.result-table__scroll) {
  max-height: min(510px, 56vh);
  overflow: auto;
}

.analysis-detail-modal .analysis-card__pager {
  border-top: 1px solid var(--c-border);
  padding-top: 14px;
}

.analysis-card__knowledge {
  display: grid;
  gap: 10px;
  border: 1px solid rgba(var(--c-brand-rgb), 0.25);
  border-radius: 14px;
  background: linear-gradient(135deg, rgba(var(--c-brand-rgb), 0.08), rgba(var(--c-brand-rgb), 0.02));
  padding: 15px 16px;
}

.analysis-card__knowledge > header,
.analysis-card__knowledge > header span,
.analysis-card__knowledge li > div {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.analysis-card__knowledge > header span {
  justify-content: flex-start;
  color: var(--c-brand-link);
  font-weight: var(--weight-semibold);
}

.analysis-card__knowledge small {
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}

.analysis-card__disclaimer {
  margin: 0;
  color: var(--c-text-sub);
  font-size: var(--text-caption);
  line-height: 1.6;
}

.analysis-card__knowledge-status {
  margin: 0;
  color: var(--c-text);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.analysis-card__knowledge ul {
  display: grid;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.analysis-card__knowledge li {
  display: grid;
  gap: 5px;
  border-top: 1px solid rgba(var(--c-brand-rgb), 0.16);
  padding-top: 9px;
}

.analysis-card__knowledge li p {
  margin: 0;
  color: var(--c-text-sub);
  font-size: var(--text-caption);
  line-height: 1.55;
}

.analysis-card__meta {
  border-top: 1px solid var(--c-border);
  padding-top: 15px;
}

.analysis-card__meta > div {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 18px;
}

.analysis-card__meta span {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}

.analysis-card__meta button {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  flex: none;
  border: 1px solid var(--c-border-strong);
  border-radius: 9px;
  background: var(--c-surface);
  color: var(--c-text);
  padding: 8px 13px;
  font-weight: var(--weight-semibold);
}

.analysis-card__meta button:hover {
  border-color: var(--c-brand);
  color: var(--c-brand-link);
}

.analysis-card__export-action {
  display: flex;
  align-items: center;
  gap: 9px;
}

.analysis-card__export-action small {
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}

.analysis-card__loading-copy {
  justify-content: flex-start;
}

.analysis-card__loading-copy p {
  margin-top: 3px;
  color: var(--c-text-sub);
}

.analysis-card__pulse {
  width: 13px;
  height: 13px;
  border-radius: 50%;
  background: var(--c-brand);
  box-shadow: 0 0 0 7px rgba(var(--c-brand-rgb), 0.12);
  animation: pulse 1.3s ease-in-out infinite;
}

@keyframes pulse {
  50% {
    box-shadow: 0 0 0 11px rgba(var(--c-brand-rgb), 0.04);
  }
}

@media (max-width: 640px) {
  .analysis-card {
    border-radius: 14px;
    padding: 15px;
  }

  .analysis-card__meta {
    align-items: stretch;
    flex-direction: column;
  }

  .analysis-card__meta button {
    justify-content: center;
    width: 100%;
  }

  .analysis-detail-modal-backdrop {
    align-items: end;
    padding: 10px;
  }

  .analysis-detail-modal {
    width: 100%;
    max-height: 92vh;
    border-radius: 16px;
    padding: 16px;
  }

  .analysis-card__pager {
    align-items: stretch;
    flex-direction: column;
  }

  .analysis-card__pager button {
    width: 100%;
  }
}
</style>
