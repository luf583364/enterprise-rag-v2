<script setup lang="ts">
import { computed, ref } from "vue";
import { AlertCircle, Clock3, LoaderCircle, ShieldAlert } from "@lucide/vue";

import ReportPreviewDrawer from "@/components/business/ReportPreviewDrawer.vue";
import {
  createReportExportById,
  downloadReportExport,
  getReportExportStatus,
  getReportPreview,
  getReportPreviewHtml,
  retryReportInteraction,
  type ReportExportArtifact,
  type ReportExportFormat,
  type ReportPreviewModel,
} from "@/api/reportExport";
import { useAuthStore } from "@/stores/auth";
import { renderedAnswerText } from "@/utils/copyPlainText";
import { formatDateTime24 } from "@/utils/dateTime";
import { parseSafeMarkdown } from "@/utils/safeMarkdown";
import { resolveDeliveryBlockComponent } from "./blockRegistry";
import { citationPresentation } from "./citationPresentation";
import { ATTACHMENT_DEMAND_OUTPUT_CAPABILITY } from "@shared/answer-view-model";
import { businessDisplayLabel } from "./businessDisplay";
import { attachmentReadingTitle } from "./attachmentReading";
import type { SourceCitation } from "@/utils/citationSources";
import type {
  AnswerBlockV1,
  AnswerBlockV2,
  AnswerViewModel,
  DeliveryActionV1,
} from "@shared/answer-view-model";

type RendererState = "ready" | "loading" | "empty" | "error";

const props = withDefaults(
  defineProps<{
    viewModel?: AnswerViewModel | null;
    state?: RendererState;
    errorMessage?: string;
    compactSources?: boolean;
    externalSources?: boolean;
    artifactInterrupted?: boolean;
    reportMode?: boolean;
    resourcesOnly?: boolean;
    externalStatus?: boolean;
  }>(),
  {
    viewModel: null,
    state: "ready",
    errorMessage: "",
    compactSources: false,
    externalSources: false,
    artifactInterrupted: false,
  },
);
const emit = defineEmits<{ action: [action: DeliveryActionV1]; openSource: [citation: SourceCitation] }>();
const answerElement = ref<HTMLElement | null>(null);
defineExpose({ copyText: () => renderedAnswerText(answerElement.value, props.viewModel?.citations ?? []) });

const orderedBlocks = computed(() => {
  const blocks = [...(props.viewModel?.blocks ?? [])].sort((left, right) => left.order - right.order);
  return isAttachmentDocument.value
    ? [...blocks.filter((block) => block.kind !== "limitations" && block.kind !== "refusal"),
      ...blocks.filter((block) => block.kind === "limitations" || block.kind === "refusal")]
    : blocks;
});
const inlineReportSummary = computed(() =>
  props.viewModel?.schema_version === "answer-view-model.v2"
    ? (props.viewModel.report_summary ?? null)
    : null,
);
const demandOutput = computed(() => props.viewModel?.capabilities.some(c =>
  c.capability_id === ATTACHMENT_DEMAND_OUTPUT_CAPABILITY && c.enabled) ?? false);
// Historical views keep their original document contract; new views use explicit Delivery order.
const isAttachmentDocument = computed(() => !demandOutput.value
  && props.viewModel?.schema_version === "answer-view-model.v1"
  && (props.viewModel.capabilities.some(c => c.capability_id === "attachment-document.v2" && c.enabled)
    || props.viewModel.citations.length > 0 && props.viewModel.citations.every(c => c.source_type === "temporary_attachment")));
function availableAction(action: DeliveryActionV1): boolean {
  const format = action.action_type === "open_artifact" ? "html" : action.action_type.replace("export_", "");
  return !props.artifactInterrupted && action.enabled
    && ["open_artifact", "export_pdf", "export_xlsx", "export_csv"].includes(action.action_type)
    && Boolean(props.viewModel?.artifacts.some(a => a.artifact_id === action.target_artifact_id && a.status === "ready"
      && a.available_formats.some(available => available === format)));
}
const bodyBlocks = computed(() => orderedBlocks.value.flatMap<AnswerBlockV1 | AnswerBlockV2>(block => {
  if ((props.resourcesOnly && !["artifact", "actions"].includes(block.kind))
    || (props.externalSources && block.kind === "citations")) return [];
  if (block.kind === "actions") {
    const actions = block.actions.filter(availableAction);
    return actions.length ? [{ ...block, actions }] : [];
  }
  return [block];
}));
const showStatus = computed(() => !props.externalStatus && !isAttachmentDocument.value && !props.resourcesOnly);
const readingTitle = computed(() => props.resourcesOnly ? "" : attachmentReadingTitle(props.viewModel));
function compactTopic(block: AnswerBlockV1 | AnswerBlockV2) {
  if (block.kind !== "key_findings" || block.visibility === "details" || block.items.length !== 1) return false;
  const item = block.items[0];
  if (item.statement_kind !== "fact" || item.text.length > 180) return false;
  const [title, body, ...more] = parseSafeMarkdown(item.text);
  return title?.type === "heading" && body?.type === "paragraph" && !more.length;
}
const statusLabel = computed(() => {
  if (props.viewModel?.status === "partial") return "部分交付";
  if (props.viewModel?.status === "refused") return "已拒绝";
  if (props.viewModel?.status === "failed") return "交付失败";
  return "已验证交付";
});
const dataAsOf = computed(() => props.viewModel?.data_as_of
  ? `${formatDateTime24(props.viewModel.data_as_of)}（北京时间）` : null);
const actionStatus = ref("");
const retryingReport = ref(false);
const retriedReportId = ref("");
const failedReportArtifact = computed(() => props.viewModel?.schema_version === "answer-view-model.v2" && props.viewModel.reason_codes.includes("GOVERNED_STANDARD_REPORT_V4_FAILED") ? props.viewModel.artifacts.find(item => item.kind === "report" && item.status === "failed") : undefined);
const previewOpen = ref(false);
const previewStatus = ref<"idle" | "loading" | "ready" | "failed">("idle");
const previewHtml = ref("");
const previewError = ref("");
const previewModel = ref<ReportPreviewModel | null>(null);
const previewReportId = ref("");

function renderableBlockKind(block: AnswerBlockV1 | AnswerBlockV2): unknown {
  const kind = (block as { kind?: unknown }).kind;
  if (
    props.viewModel?.schema_version === "answer-view-model.v2" &&
    kind === "chart" &&
    (block as { chart_type?: unknown }).chart_type !== "line"
  ) {
    return "unsupported_v2_chart";
  }
  return kind;
}

function documentBlockProps(block: AnswerBlockV1 | AnswerBlockV2) {
  if (demandOutput.value) {
    const readingBlocks = bodyBlocks.value.filter(b => ["summary", "key_findings", "data_table"].includes(b.kind));
    return { contentMode: true, readingLayout: Boolean(readingTitle.value), compact: props.compactSources,
      ...(block.kind === "summary" ? { lead: readingBlocks.length > 1 && readingBlocks[0] === block } : {}) };
  }
  if (props.reportMode && !isAttachmentDocument.value) return {
    reportMode: true,
    interrupted: props.artifactInterrupted,
  };
  const sourceProps = block.kind === "citations" ? {
    compact: props.compactSources, ...(props.viewModel ? citationPresentation(props.viewModel) : {}),
  } : {};
  if (!isAttachmentDocument.value) return sourceProps;
  const prior = orderedBlocks.value.slice(0, orderedBlocks.value.findIndex((item) => item.block_id === block.block_id));
  const findingCount = prior.reduce((count, item) => {
    if (item.kind === "data_table" && item.binding.claim_ids.length) return count + 1;
    if (item.kind === "key_findings" && item.items.every((finding) => finding.statement_kind !== "recommendation")) return count + item.items.length;
    return count;
  }, 0);
  if (block.kind === "data_table" && block.binding.claim_ids.length) {
    return { documentMode: true, findingStart: findingCount + 1 };
  }
  if (block.kind === "key_findings") {
    const isCore = block.items.every((item) => item.statement_kind !== "recommendation");
    const actionGroup = !isCore && block.label !== "行动建议" && block.items.every((item) => item.statement_kind === "recommendation");
    const actionsStarted = prior.some((item) => item.kind === "key_findings" && item.items.every((finding) => finding.statement_kind === "recommendation"));
    return { documentMode: true, actionGroup, findingStart: isCore ? findingCount + 1 : 1, continuation: isCore ? findingCount > 0 : actionGroup && actionsStarted };
  }
  return ["summary", "limitations", "refusal", "citations"].includes(block.kind) ? { documentMode: true, ...sourceProps } : {};
}

function isDisclosure(block: AnswerBlockV1 | AnswerBlockV2): boolean {
  if (demandOutput.value) return block.visibility === "details";
  if (block.visibility === "details" && block.kind === "metric_grid") return true;
  if (props.reportMode && block.visibility === "details" && ["summary", "key_findings", "data_table"].includes(block.kind)) return true;
  return isAttachmentDocument.value && block.visibility === "details"
    && ["summary", "key_findings", "data_table"].includes(block.kind);
}

async function handleAction(action: DeliveryActionV1): Promise<void> {
  if (!availableAction(action)) return;
  emit("action", action);
  if (!action.target_artifact_id) return;
  const auth = useAuthStore();
  if (!auth.isAuthenticated) {
    actionStatus.value = "登录会话已失效，请重新登录后操作报告。";
    return;
  }
  const reportId = action.target_artifact_id;
  if (action.action_type === "open_artifact") {
    await openPreview(reportId);
    return;
  }
  const formatByAction: Partial<Record<DeliveryActionV1["action_type"], ReportExportFormat>> = {
    export_pdf: "pdf",
    export_xlsx: "xlsx",
    export_csv: "csv",
  };
  const format = formatByAction[action.action_type];
  if (!format) return;
  actionStatus.value = `正在生成 ${format.toUpperCase()}...`;
  const options = { headers: auth.authHeaders() };
  try {
    let artifact = await createReportExportById(reportId, format, options);
    if (format === "pdf" && artifact.status !== "ready") {
      artifact = await waitForArtifact(artifact, options);
    }
    if (artifact.status !== "ready") throw new Error("报告导出尚未就绪，请稍后重试。");
    await downloadReportExport(artifact, options);
    actionStatus.value = `${format.toUpperCase()} 已生成并下载。`;
  } catch (error) {
    actionStatus.value = error instanceof Error ? error.message : "报告导出失败。";
  }
}

async function openPreview(reportId: string): Promise<void> {
  const auth = useAuthStore();
  previewReportId.value = reportId;
  previewOpen.value = true;
  previewStatus.value = "loading";
  previewError.value = "";
  const options = { headers: auth.authHeaders() };
  try {
    const [model, html] = await Promise.all([
      getReportPreview(reportId, options),
      getReportPreviewHtml(reportId, options),
    ]);
    previewModel.value = model;
    previewHtml.value = html;
    previewStatus.value = "ready";
  } catch (error) {
    previewError.value = error instanceof Error ? error.message : "报告预览失败。";
    previewStatus.value = "failed";
  }
}

async function retryReport(): Promise<void> {
  if (!props.viewModel || retryingReport.value) return;
  const auth = useAuthStore();
  const identity = auth.identityRevision;
  retryingReport.value = true;
  try {
    const result = await retryReportInteraction(props.viewModel.request_id, { headers: auth.authHeaders() });
    if (identity !== auth.identityRevision) return;
    retriedReportId.value = result.report_id;
    actionStatus.value = "报表已生成，沿用本次已核验结果。";
    await openPreview(result.report_id);
  } catch (error) {
    if (identity === auth.identityRevision) actionStatus.value = error instanceof Error ? error.message : "报告生成失败，请稍后重试。";
  } finally { retryingReport.value = false; }
}

async function waitForArtifact(
  initial: ReportExportArtifact,
  options: { headers: HeadersInit },
): Promise<ReportExportArtifact> {
  let artifact = initial;
  for (let attempt = 0; attempt < 80; attempt += 1) {
    if (artifact.status === "ready") return artifact;
    if (artifact.status === "failed" || artifact.status === "denied") {
      throw new Error(artifact.error_message ?? "PDF 生成失败，请稍后重试。");
    }
    await new Promise((resolve) => window.setTimeout(resolve, 750));
    artifact = await getReportExportStatus(artifact.report_id, artifact.artifact_id, options);
  }
  throw new Error("PDF 生成超时，请稍后从报告页重试。 ");
}
</script>

<template>
  <section
    ref="answerElement"
    class="answer-view"
    :data-resources-only="resourcesOnly ? '' : undefined"
    :class="{ 'is-document': isAttachmentDocument, 'is-report': reportMode && !demandOutput, 'is-reading': readingTitle }"
    :aria-label="isAttachmentDocument ? '附件分析报告' : '结构化交付结果'"
  >
    <div v-if="state === 'loading'" class="renderer-state" role="status" aria-live="polite">
      <LoaderCircle class="spinner" :size="28" />
      <strong>正在整理交付视图</strong>
      <p>仅格式化已批准的分析结果，不会重新检索或查询数据库。</p>
    </div>

    <div v-else-if="state === 'error'" class="renderer-state is-error" role="alert">
      <AlertCircle :size="28" />
      <strong>交付视图加载失败</strong>
      <p>{{ errorMessage || "请稍后重试。" }}</p>
    </div>

    <div v-else-if="state === 'empty' || !viewModel" class="renderer-state">
      <Clock3 :size="28" />
      <strong>暂无可展示结果</strong>
      <p>当前请求尚未生成可展示内容。</p>
    </div>

    <template v-else>
      <header v-if="showStatus" class="view-meta">
        <div>
          <span v-if="showStatus" data-copy-omit :class="`status-${viewModel.status}`">{{ statusLabel }}</span>
          <p v-if="dataAsOf">数据截止：{{ dataAsOf }}</p>
        </div>
      </header>

      <aside v-if="!externalStatus && !resourcesOnly && viewModel.status === 'partial'" class="delivery-notice is-partial" role="status">
        <ShieldAlert :size="17" />
        结果已生成；使用时请留意下方的数据范围与限制。
      </aside>
      <aside
        v-else-if="!externalStatus && !resourcesOnly && viewModel.status === 'failed'"
        class="delivery-notice is-failed"
        role="alert"
      >
        <AlertCircle :size="17" />
        当前结果暂时无法展示，请稍后重试或联系管理员。
      </aside>

      <section
        v-if="!resourcesOnly && inlineReportSummary"
        class="report-inline-summary"
        aria-label="报表核心指标"
      >
        <header>
          <strong>{{ inlineReportSummary.period_label }}</strong>
          <span :class="{ 'is-limited': inlineReportSummary.quality === 'limited' }">
            {{ inlineReportSummary.quality === "complete" ? "数据完整" : "数据受限" }}
          </span>
        </header>
        <div class="report-kpi-grid">
          <article v-for="kpi in inlineReportSummary.kpis" :key="kpi.metric_id">
            <span>{{ kpi.label }}</span>
            <p>
              <strong>{{ kpi.display_value }}</strong>
              <small v-if="kpi.unit">{{ kpi.unit }}</small>
            </p>
            <small v-if="kpi.comparison_value || kpi.comparison_rate" class="comparison">
              {{ kpi.comparison_value }}{{ kpi.comparison_rate ? ` (${kpi.comparison_rate})` : "" }}
            </small>
          </article>
        </div>
        <ul v-if="inlineReportSummary.limitations.length" class="report-limitations">
          <li v-for="item in inlineReportSummary.limitations" :key="item.limitation_id">
            {{ item.message }}
          </li>
        </ul>
      </section>

      <header v-if="readingTitle" class="reading-head">
        <h2>{{ readingTitle }}</h2>
        <span v-if="externalStatus && viewModel.status === 'partial'">部分交付</span>
      </header>
      <div class="block-stack">
        <div v-if="failedReportArtifact" class="report-retry" role="status">
          <span>分析结果已保留，报告文件未生成。</span>
          <button v-if="!retriedReportId" type="button" :disabled="retryingReport" @click="retryReport">{{ retryingReport ? "正在重新生成…" : "重新生成报告" }}</button>
          <button v-else type="button" @click="openPreview(retriedReportId)">打开已生成的报表</button>
        </div>
        <component :is="isDisclosure(block) ? 'details' : 'div'"
          v-for="block in bodyBlocks" :key="block.block_id" class="delivery-section"
          :class="{ 'document-disclosure': isDisclosure(block), 'reading-topic': readingTitle && compactTopic(block), 'delivery-section--sources': compactSources && block.kind === 'citations' }">
          <summary v-if="isDisclosure(block)">{{ businessDisplayLabel(block.label, "查看详情") }}</summary>
          <component
            :is="resolveDeliveryBlockComponent(renderableBlockKind(block), viewModel.schema_version)"
            :block="block"
            :schema-version="viewModel.schema_version"
            :citations="demandOutput && externalSources && ['summary', 'key_findings'].includes(block.kind) ? [] : viewModel.citations"
            v-bind="documentBlockProps(block)"
            :interrupted="artifactInterrupted"
            @action="handleAction($event)"
            @open-source="emit('openSource', $event)"
          />
        </component>
      </div>
      <footer v-if="!externalStatus && !resourcesOnly && isAttachmentDocument && (viewModel.status !== 'ready' || dataAsOf)" class="document-status" :role="viewModel.status === 'failed' ? 'alert' : 'status'">
        <span v-if="viewModel.status !== 'ready'" :class="`status-${viewModel.status}`">{{ statusLabel }}</span>
        <span v-if="viewModel.status === 'partial'">本次仅展示已核验内容。</span>
        <span v-if="dataAsOf">数据截止：{{ dataAsOf }}</span>
      </footer>
      <p v-if="actionStatus" class="report-action-status" role="status">{{ actionStatus }}</p>
    </template>
  </section>

  <ReportPreviewDrawer
    :open="previewOpen"
    :status="previewStatus"
    :html="previewHtml"
    :error="previewError"
    :report-title="previewModel?.report.title || '固定销售月报'"
    :period-label="previewModel?.report.period_label || ''"
    :data-as-of="previewModel?.data_as_of || ''"
    @close="previewOpen = false"
    @retry="openPreview(previewReportId)"
  />
</template>

<style scoped>
.answer-view {
  width: 100%;
  min-width: 0;
}

.view-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 12px;
}

.view-meta > div {
  display: flex;
  align-items: center;
  gap: 9px;
}

.view-meta p {
  margin: 0;
  color: var(--c-text-muted);
  font-size: var(--text-caption);
}

.view-meta > div > span:first-child {
  border-radius: var(--r-pill);
  background: var(--c-success-soft);
  padding: 4px 9px;
  color: var(--c-success);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.view-meta .status-partial {
  background: var(--c-warning-soft);
  color: var(--c-warning);
}

.view-meta .status-refused,
.view-meta .status-failed {
  background: var(--c-danger-soft);
  color: var(--c-danger);
}

.delivery-notice {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-bottom: 12px;
  border: 1px solid color-mix(in srgb, var(--c-warning) 24%, transparent);
  border-radius: 9px;
  background: var(--c-warning-soft);
  padding: 10px 12px;
  color: var(--c-text-sub);
  line-height: 1.55;
}

.delivery-notice svg {
  flex: none;
  margin-top: 2px;
}

.delivery-notice.is-failed {
  border-color: color-mix(in srgb, var(--c-danger) 24%, transparent);
  background: var(--c-danger-soft);
}

.document-status {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 14px;
  color: var(--c-text-muted);
  font-size: var(--text-caption);
  line-height: 1.6;
}

.document-status .status-partial {
  color: var(--c-warning);
}
.document-status .status-failed,
.document-status .status-refused {
  color: var(--c-danger);
}

.report-inline-summary {
  display: grid;
  gap: 12px;
  margin-bottom: 16px;
  border: var(--border-width) solid var(--c-border);
  border-radius: var(--r-lg);
  background: var(--panel-bg-soft);
  padding: 16px;
}

.report-inline-summary > header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.report-inline-summary > header > span {
  color: var(--c-success);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.report-inline-summary > header > span.is-limited {
  color: var(--c-warning);
}

.report-kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px;
}

.report-kpi-grid article {
  min-width: 0;
  border-left: 3px solid var(--c-brand);
  padding: 8px 10px;
}

.report-kpi-grid article > span,
.report-kpi-grid .comparison {
  color: var(--c-text-muted);
  font-size: var(--text-caption);
}

.report-kpi-grid p {
  display: flex;
  align-items: baseline;
  gap: 6px;
  margin: 4px 0 0;
}

.report-kpi-grid p strong {
  overflow-wrap: anywhere;
  font-size: 22px;
}

.report-limitations {
  margin: 0;
  padding-left: 20px;
  color: var(--c-warning);
  font-size: var(--text-caption);
}

.block-stack {
  display: grid;
  min-width: 0;
  gap: 0;
}

.is-reading { container-type: inline-size; }
.reading-head { display: flex; align-items: baseline; justify-content: space-between; gap: 1rem; margin: 0 0 12px; }
.reading-head h2 { margin: 0; min-width: 0; overflow-wrap: anywhere; color: var(--c-text); font-size: clamp(1.5rem, 3.2cqi, 2.1rem); line-height: 1.35; }
.reading-head span { flex: none; background: var(--c-warning-soft); color: var(--c-warning); padding: 3px 10px; border-radius: var(--r-pill); font-size: var(--text-caption); }
.is-reading .block-stack { gap: 24px 32px; }
.is-reading .delivery-section { min-width: 0; margin: 0; }
.is-reading :deep(.topic-prose h3) { font-size: var(--text-section); }
.is-reading :deep(.is-lead) { border: 0; padding: 0; }
.is-reading :deep(.is-lead .safe-markdown) { font-size: calc(var(--text-chat) + 2px); line-height: 1.7; }
.is-reading :deep(.topic-prose strong) { color: var(--c-brand-deep); font-weight: var(--weight-semibold); }
.is-reading :deep(.result-table) { margin: 0; border: 0; border-radius: 0; background: transparent; }
.is-reading :deep(.result-table__head) { padding: 0 0 10px; background: transparent; }
.is-reading :deep(.result-table__head strong) { color: var(--c-text); font-size: var(--text-section); }
.is-reading :deep(.result-table thead th) { background: var(--c-brand-soft); }
@container (min-width: 680px) {
  .is-reading .block-stack { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .is-reading .delivery-section { grid-column: 1 / -1; }
  .is-reading .reading-topic:has(+ .reading-topic), .is-reading .reading-topic + .reading-topic { grid-column: auto; border-top: var(--border-width) solid var(--c-border); padding-top: 10px; }
}

.is-document .block-stack {
  gap: 24px;
  font-size: var(--text-chat);
  line-height: var(--leading-reading);
}

.delivery-section { min-width: 0; }
.is-document .delivery-section + .delivery-section--sources { margin-top: -24px; }
.document-disclosure { border-block: var(--border-width) solid var(--c-border); padding: 12px 0; }
.document-disclosure > summary { cursor: pointer; color: var(--c-text-sub); font-size: var(--text-label); font-weight: var(--weight-semibold); }
.document-disclosure > summary:focus-visible { outline: 2px solid var(--c-brand); outline-offset: 4px; }
.document-disclosure[open] > summary { margin-bottom: 16px; }
.document-disclosure :deep(.narrative-block > h2) { display: none; }
.is-document .delivery-notice { font-size: var(--text-caption); padding: 9px 12px; margin-bottom: 20px; }

.report-action-status {
  margin: 10px 0 0;
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}

.report-retry {
  margin-top: 10px;
  padding: 6px 12px;
  border: var(--border-width) solid var(--c-border);
  border-radius: var(--r-sm);
  color: var(--c-text);
  background: var(--panel-bg);
  cursor: pointer;
}
.report-retry:focus-visible { outline: 2px solid var(--c-brand); outline-offset: 3px; }
.report-retry:disabled { opacity: .6; cursor: wait; }

.renderer-state {
  display: grid;
  min-height: 280px;
  place-items: center;
  align-content: center;
  gap: 9px;
  border: 1px dashed var(--c-border-strong);
  border-radius: var(--r-lg);
  background: var(--panel-bg-soft);
  padding: 28px;
  color: var(--c-text-sub);
  text-align: center;
}

.renderer-state strong {
  color: var(--c-text);
  font-size: var(--text-chat);
}

.renderer-state p {
  max-width: 480px;
  margin: 0;
}

.renderer-state.is-error {
  color: var(--c-danger);
}

.spinner {
  animation: spin 0.8s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}


@media (prefers-reduced-motion: reduce) {
  .spinner {
    animation: none;
  }
}
</style>
