<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import {
  AlertCircle,
  CheckCircle2,
  Code2,
  Download,
  FileSpreadsheet,
  FileText,
  LoaderCircle,
  RefreshCw,
  ShieldCheck,
  Table2,
} from "@lucide/vue";

import {
  createReportExport,
  downloadReportExport,
  getReportExportStatus,
  listReportSnapshotsWithIntegrity,
  type ReportExportArtifact,
  type ReportExportFormat,
  type ReportSnapshotSummary,
} from "@/api/reportExport";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import MetricCard from "@/modules/console/components/MetricCard.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";
import { useAuthStore } from "@/stores/auth";

type AvailableFormat = ReportExportFormat;

const auth = useAuthStore();
const reports = ref<ReportSnapshotSummary[]>([]);
const selectedReportId = ref("");
const selectedFormat = ref<AvailableFormat>("xlsx");
const loading = ref(false);
const exporting = ref(false);
const errorMessage = ref("");
const successMessage = ref("");
const integrityFailureCount = ref<number | null>(null);

const formats: Array<{
  value: AvailableFormat;
  label: string;
  description: string;
  icon: typeof FileText;
}> = [
  { value: "markdown", label: "Markdown", description: "适合归档与协作编辑", icon: FileText },
  { value: "html", label: "HTML", description: "保留完整网页预览", icon: Code2 },
  { value: "csv", label: "CSV", description: "逐字段核对快照明细", icon: Table2 },
  { value: "xlsx", label: "XLSX", description: "按实际章节生成多 Sheet", icon: FileSpreadsheet },
  { value: "pdf", label: "PDF", description: "后台生成可打印正式报告", icon: FileText },
];

const selectedReport = computed(
  () => reports.value.find((report) => report.report_id === selectedReportId.value) ?? null,
);
const latestCount = computed(() => reports.value.filter((report) => report.is_latest).length);
const roleCount = computed(
  () => new Set(reports.value.map((report) => report.created_by_role)).size,
);

onMounted(loadReports);

async function loadReports(): Promise<void> {
  loading.value = true;
  errorMessage.value = "";
  try {
    const result = await listReportSnapshotsWithIntegrity({ headers: auth.authHeaders() });
    reports.value = result.reports;
    integrityFailureCount.value = result.integrityFailureCount;
    if (!reports.value.some((report) => report.report_id === selectedReportId.value)) {
      selectedReportId.value = reports.value[0]?.report_id ?? "";
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : "报告快照加载失败";
  } finally {
    loading.value = false;
  }
}

async function runExport(): Promise<void> {
  if (!selectedReport.value || exporting.value) return;
  exporting.value = true;
  errorMessage.value = "";
  successMessage.value = "";
  try {
    const options = {
      headers: auth.authHeaders(),
    };
    let artifact = await createReportExport(selectedReport.value, selectedFormat.value, options);
    if (selectedFormat.value === "pdf" && artifact.status !== "ready") {
      successMessage.value = "PDF 已进入生成队列，请稍候...";
      artifact = await waitForArtifact(artifact, options);
    }
    await downloadReportExport(artifact, { headers: auth.authHeaders() });
    successMessage.value = `${formatLabel(selectedFormat.value)} 已生成并开始下载`;
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : "导出失败，请稍后重试";
  } finally {
    exporting.value = false;
  }
}

async function waitForArtifact(
  initial: ReportExportArtifact,
  options: { headers: HeadersInit },
): Promise<ReportExportArtifact> {
  let artifact = initial;
  for (let attempt = 0; attempt < 80; attempt += 1) {
    if (artifact.status === "ready") return artifact;
    if (artifact.status === "failed" || artifact.status === "denied") {
      throw new Error(artifact.error_message ?? "PDF 生成失败，请稍后重试");
    }
    await new Promise((resolve) => window.setTimeout(resolve, 750));
    artifact = await getReportExportStatus(artifact.report_id, artifact.artifact_id, options);
  }
  throw new Error("PDF 生成超时，请稍后重试");
}

function formatLabel(value: AvailableFormat): string {
  return formats.find((item) => item.value === value)?.label ?? value;
}

function periodLabel(report: ReportSnapshotSummary): string {
  const periodNames: Record<ReportSnapshotSummary["period_type"], string> = {
    day: "日报",
    week: "周报",
    month: "月报",
    quarter: "季报",
    half_year: "半年报",
    year: "年报",
    custom: "自定义范围",
  };
  return `${periodNames[report.period_type]} · ${report.period_start} 至 ${report.period_end}`;
}

function shortHash(value: string): string {
  return value.length > 14 ? `${value.slice(0, 10)}…${value.slice(-4)}` : value;
}
</script>

<template>
  <div class="exports-page">
    <ConsolePageHeader
      crumb="业务工作台"
      title="报告快照导出"
      subtitle="从已定稿的报告快照生成 Markdown、HTML、CSV、XLSX 或 PDF；导出不会重新查询业务数据库。"
    />

    <section class="metric-grid">
      <MetricCard
        icon="file"
        label="可导出报告"
        :value="reports.length"
        delta="来自真实报告快照"
        tone="blue"
      />
      <MetricCard
        icon="shield"
        label="最新版本"
        :value="latestCount"
        delta="旧版本仍可追溯"
        tone="success"
      />
      <MetricCard
        icon="users"
        label="角色范围"
        :value="roleCount"
        delta="导出时二次校验"
        tone="purple"
      />
      <MetricCard icon="download" label="支持格式" value="5" delta="PDF 后台生成" tone="warning" />
    </section>

    <section class="workspace-grid">
      <article class="panel export-builder">
        <header class="panel-heading">
          <div>
            <span class="eyebrow">ON-DEMAND EXPORT</span>
            <h3>创建快照导出</h3>
            <p>所有内容直接取自 ReportSnapshot，生成前会重新校验内容哈希。</p>
          </div>
          <button
            class="icon-button"
            type="button"
            :disabled="loading"
            title="刷新报告列表"
            @click="loadReports"
          >
            <RefreshCw :size="17" :class="{ spinning: loading }" />
            <span>刷新</span>
          </button>
        </header>

        <div v-if="integrityFailureCount && integrityFailureCount > 0" class="notice warning">
          <AlertCircle :size="18" />
          部分历史报告完整性校验失败（{{ integrityFailureCount }} 条），已安全隔离，不影响其他报告。
        </div>

        <div v-if="loading && reports.length === 0" class="state-box">
          <LoaderCircle class="spinning" :size="24" />
          <b>正在读取报告快照</b>
          <span>只读取已定稿内容，不触发分析查询。</span>
        </div>

        <div v-else-if="reports.length === 0" class="state-box empty">
          <FileText :size="28" />
          <b>暂无可导出的报告</b>
          <span>请先在业务工作台生成一份报告快照。</span>
        </div>

        <template v-else>
          <label class="field-label" for="report-select">报告快照</label>
          <AppSelect
            id="report-select"
            v-model="selectedReportId"
            class="report-select"
            :options="reports.map((report) => ({
              value: report.report_id,
              label: `${periodLabel(report)} · ${report.created_by}`,
            }))"
            aria-label="报告快照"
          />

          <div v-if="selectedReport" class="snapshot-card">
            <div>
              <span class="snapshot-title">销售经营报告</span>
              <strong>{{ periodLabel(selectedReport) }}</strong>
            </div>
            <dl>
              <div>
                <dt>快照 ID</dt>
                <dd>{{ selectedReport.report_id }}</dd>
              </div>
              <div>
                <dt>数据截止</dt>
                <dd>{{ new Date(selectedReport.data_as_of).toLocaleString("zh-CN") }}</dd>
              </div>
              <div>
                <dt>生成角色</dt>
                <dd>{{ selectedReport.created_by_role }}</dd>
              </div>
              <div>
                <dt>内容哈希</dt>
                <dd class="mono">{{ shortHash(selectedReport.content_hash) }}</dd>
              </div>
            </dl>
          </div>

          <div class="format-heading">
            <div>
              <span class="field-label">导出格式</span><small>选择交付场景对应的格式</small>
            </div>
            <StatusBadge tone="success">快照只读</StatusBadge>
          </div>
          <div class="format-grid">
            <button
              v-for="format in formats"
              :key="format.value"
              class="format-option"
              :class="{ active: selectedFormat === format.value }"
              type="button"
              @click="selectedFormat = format.value"
            >
              <component :is="format.icon" :size="20" />
              <span>
                <b>{{ format.label }}</b>
                <small>{{ format.description }}</small>
              </span>
              <CheckCircle2 v-if="selectedFormat === format.value" class="check" :size="18" />
            </button>
          </div>

          <div v-if="errorMessage" class="notice error">
            <AlertCircle :size="18" />{{ errorMessage }}
          </div>
          <div v-if="successMessage" class="notice success">
            <CheckCircle2 :size="18" />{{ successMessage }}
          </div>

          <footer class="builder-footer">
            <p><ShieldCheck :size="17" />权限、行数、文件大小和一致性校验会在服务端执行并审计。</p>
            <button
              class="primary-btn"
              type="button"
              :disabled="!selectedReport || exporting"
              @click="runExport"
            >
              <LoaderCircle v-if="exporting" class="spinning" :size="17" />
              <Download v-else :size="17" />
              {{ exporting ? "正在生成…" : `导出 ${formatLabel(selectedFormat)}` }}
            </button>
          </footer>
        </template>
      </article>

      <aside class="panel safeguards">
        <span class="eyebrow">EXPORT SAFEGUARDS</span>
        <h3>导出边界</h3>
        <div class="guard-item">
          <ShieldCheck :size="19" />
          <div>
            <b>角色范围匹配</b>
            <p>请求角色必须与报告生成角色一致，拒绝记录也会进入审计 Outbox。</p>
          </div>
        </div>
        <div class="guard-item">
          <CheckCircle2 :size="19" />
          <div>
            <b>内容一致性</b>
            <p>导出前复算快照哈希，发现内容变化立即拒绝，不生成文件。</p>
          </div>
        </div>
        <div class="guard-item">
          <Table2 :size="19" />
          <div>
            <b>硬上限保护</b>
            <p>超过最大行数或文件大小会明确提示缩小范围，不做静默截断。</p>
          </div>
        </div>
        <div class="guard-note">
          <AlertCircle :size="17" /><span>
            PDF 在后台隔离生成；若服务端未启用或 Chromium 健康检查失败，会明确提示且不影响其他格式。
          </span>
        </div>
      </aside>
    </section>

    <section class="panel history-panel">
      <header class="panel-heading">
        <div>
          <span class="eyebrow">SNAPSHOT HISTORY</span>
          <h3>可用报告快照</h3>
        </div>
        <span class="count">共 {{ reports.length }} 份</span>
      </header>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>报告周期</th>
              <th>生成者</th>
              <th>角色范围</th>
              <th>数据截止</th>
              <th>快照哈希</th>
              <th>版本</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="report in reports"
              :key="report.report_id"
              :class="{ selected: report.report_id === selectedReportId }"
              @click="selectedReportId = report.report_id"
            >
              <td>
                <b>{{ periodLabel(report) }}</b>
                <small class="row-id">{{ report.report_id }}</small>
              </td>
              <td>{{ report.created_by }}</td>
              <td>{{ report.created_by_role }}</td>
              <td>{{ new Date(report.data_as_of).toLocaleString("zh-CN") }}</td>
              <td class="mono">{{ shortHash(report.content_hash) }}</td>
              <td>
                <StatusBadge :tone="report.is_latest ? 'success' : 'neutral'">
                  {{ report.is_latest ? "最新" : "历史" }}
                </StatusBadge>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<style scoped>
.exports-page {
  display: grid;
  gap: var(--console-section-gap);
}
.metric-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--console-section-gap);
}
.workspace-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 340px;
  gap: var(--console-section-gap);
  align-items: start;
}
.panel {
  min-width: 0;
  padding: 18px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
}
.panel-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 18px;
}
.panel-heading h3,
.safeguards h3 {
  margin: 3px 0 4px;
  font-size: 18px;
  color: var(--console-text-primary);
}
.panel-heading p,
.guard-item p {
  margin: 0;
  color: var(--console-text-secondary);
  line-height: 1.55;
}
.eyebrow {
  color: var(--console-primary);
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 0.14em;
}
.icon-button,
.primary-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  height: 38px;
  padding: 0 14px;
  border-radius: 8px;
  font-weight: 750;
  cursor: pointer;
}
.icon-button {
  color: var(--console-text-primary);
  background: #fffefa;
  border: 1px solid var(--console-border);
}
.primary-btn {
  min-width: 154px;
  color: #fff;
  background: var(--console-primary);
  border: 1px solid var(--console-primary);
}
button:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}
.field-label {
  display: block;
  margin-bottom: 8px;
  color: var(--console-text-secondary);
  font-size: 12px;
  font-weight: 750;
}
.report-select {
  width: min(100%, 640px);
  height: 42px;
  padding: 0 12px;
  color: var(--console-text-primary);
  background: #fffefa;
  border: 1px solid var(--console-border);
  border-radius: 9px;
}
.snapshot-card {
  display: grid;
  grid-template-columns: minmax(180px, 0.7fr) 1.3fr;
  gap: 20px;
  margin: 14px 0 20px;
  padding: 16px;
  background: linear-gradient(135deg, rgba(47, 109, 85, 0.09), rgba(47, 109, 85, 0.02));
  border: 1px solid rgba(47, 109, 85, 0.22);
  border-radius: 10px;
}
.snapshot-title {
  display: block;
  margin-bottom: 5px;
  color: var(--console-primary);
  font-size: 12px;
  font-weight: 750;
}
.snapshot-card strong {
  font-size: 16px;
}
.snapshot-card dl {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px 18px;
  margin: 0;
}
.snapshot-card dl div {
  min-width: 0;
}
.snapshot-card dt {
  color: var(--console-text-secondary);
  font-size: 11px;
}
.snapshot-card dd {
  margin: 3px 0 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
}
.format-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 9px;
}
.format-heading .field-label {
  margin: 0;
}
.format-heading small {
  color: var(--console-text-secondary);
}
.format-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.format-option {
  position: relative;
  display: grid;
  grid-template-columns: 24px 1fr 20px;
  align-items: center;
  gap: 10px;
  min-height: 66px;
  padding: 11px 12px;
  text-align: left;
  color: var(--console-text-primary);
  background: #fffefa;
  border: 1px solid var(--console-border);
  border-radius: 9px;
  cursor: pointer;
}
.format-option:hover {
  border-color: rgba(47, 109, 85, 0.45);
}
.format-option.active {
  color: var(--console-primary);
  border-color: var(--console-primary);
  box-shadow: inset 0 0 0 1px var(--console-primary);
}
.format-option span {
  display: grid;
  gap: 3px;
}
.format-option small {
  color: var(--console-text-secondary);
  font-size: 11px;
}
.check {
  justify-self: end;
}
.builder-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-top: 18px;
  padding-top: 16px;
  border-top: 1px solid var(--console-border);
}
.builder-footer p {
  display: flex;
  align-items: center;
  gap: 7px;
  margin: 0;
  color: var(--console-text-secondary);
  font-size: 12px;
}
.safeguards {
  position: sticky;
  top: 16px;
}
.guard-item {
  display: grid;
  grid-template-columns: 22px 1fr;
  gap: 10px;
  padding: 15px 0;
  border-bottom: 1px solid var(--console-border);
}
.guard-item > svg {
  color: var(--console-primary);
}
.guard-item b {
  font-size: 13px;
}
.guard-item p {
  margin-top: 4px;
  font-size: 12px;
}
.guard-note,
.notice {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-top: 15px;
  padding: 11px 12px;
  border-radius: 8px;
  font-size: 12px;
  line-height: 1.5;
}
.guard-note {
  color: #8a651e;
  background: #fff7df;
  border: 1px solid #ead9a9;
}
.notice.error {
  color: #a33a34;
  background: #fff1ef;
  border: 1px solid #edc0bc;
}
.notice.success {
  color: #176d5c;
  background: #edf8f5;
  border: 1px solid #b9ded4;
}
.notice.warning {
  color: #8a651e;
  background: #fff7df;
  border: 1px solid #ead9a9;
}
.state-box {
  display: grid;
  place-items: center;
  gap: 7px;
  min-height: 250px;
  color: var(--console-primary);
  border: 1px dashed var(--console-border);
  border-radius: 10px;
}
.state-box span {
  color: var(--console-text-secondary);
}
.history-panel .panel-heading {
  align-items: center;
}
.count {
  color: var(--console-text-secondary);
  font-size: 12px;
}
.table-wrap {
  overflow-x: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
th,
td {
  padding: 13px 12px;
  text-align: left;
  white-space: nowrap;
  border-bottom: 1px solid var(--console-border);
}
thead {
  color: var(--console-text-secondary);
  background: #faf8f2;
}
tbody tr {
  cursor: pointer;
}
tbody tr:hover,
tbody tr.selected {
  background: rgba(47, 109, 85, 0.055);
}
.row-id {
  display: block;
  max-width: 250px;
  margin-top: 4px;
  overflow: hidden;
  color: var(--console-text-secondary);
  text-overflow: ellipsis;
}
.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
.spinning {
  animation: spin 0.9s linear infinite;
}
@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
@media (max-width: 1200px) {
  .workspace-grid {
    grid-template-columns: 1fr;
  }
  .safeguards {
    position: static;
  }
}
@media (max-width: 860px) {
  .metric-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .snapshot-card {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 620px) {
  .metric-grid,
  .format-grid,
  .snapshot-card dl {
    grid-template-columns: 1fr;
  }
  .builder-footer {
    align-items: stretch;
    flex-direction: column;
  }
  .primary-btn {
    width: 100%;
  }
}
</style>
