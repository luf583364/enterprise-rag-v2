<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import {
  Archive,
  ArchiveRestore,
  Download,
  Eye,
  FilePlus2,
  LoaderCircle,
  RefreshCw,
  ShieldAlert,
} from "@lucide/vue";

import {
  createReportCenterExport,
  downloadReportExport,
  getReportCenterPreviewHtml,
  getReportExportStatus,
  listReportCenter,
  listReportExportJobs,
  listHistoricalAnalyses,
  setReportArchived,
  type ReportCenterGroup,
  type ReportCenterVersion,
  type ReportExportJob,
  type HistoricalAnalysisSummary,
} from "@/api/reportExport";
import ReportPreviewDrawer from "@/components/business/ReportPreviewDrawer.vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";
import { useAuthStore } from "@/stores/auth";

const router = useRouter();
const auth = useAuthStore();
const groups = ref<ReportCenterGroup[]>([]);
const jobs = ref<ReportExportJob[]>([]);
const loading = ref(false);
const errorMessage = ref("");
const page = ref(1);
const pageSize = 12;
const totalGroups = ref(0);
const totalVersions = ref(0);
const search = ref("");
const family = ref("");
const granularity = ref("");
const periodMode = ref("");
const archiveState = ref<"active" | "archived" | "all">("active");
const previewOpen = ref(false);
const previewStatus = ref<"idle" | "loading" | "ready" | "failed">("idle");
const previewHtml = ref("");
const previewError = ref("");
const previewReport = ref<ReportCenterVersion | null>(null);
const activeAction = ref("");
const historicalAnalyses = ref<HistoricalAnalysisSummary[]>([]);
const selectedAnalysisKey = ref("");
const historicalLoading = ref(false);

const pageCount = computed(() => Math.max(1, Math.ceil(totalGroups.value / pageSize)));
const historicalAnalysisOptions = computed(() =>
  historicalAnalyses.value.map((item) => ({
    value: analysisKey(item),
    label: analysisLabel(item),
  })),
);

onMounted(async () => {
  await Promise.all([loadReports(), loadJobs(), loadHistoricalAnalyses()]);
});

async function loadHistoricalAnalyses(): Promise<void> {
  historicalLoading.value = true;
  try {
    historicalAnalyses.value = await listHistoricalAnalyses({ headers: auth.authHeaders() });
    if (!historicalAnalyses.value.some((item) => analysisKey(item) === selectedAnalysisKey.value)) {
      selectedAnalysisKey.value = historicalAnalyses.value[0]
        ? analysisKey(historicalAnalyses.value[0])
        : "";
    }
  } catch {
    historicalAnalyses.value = [];
    selectedAnalysisKey.value = "";
  } finally {
    historicalLoading.value = false;
  }
}

async function loadReports(resetPage = false): Promise<void> {
  if (resetPage) page.value = 1;
  loading.value = true;
  errorMessage.value = "";
  try {
    const result = await listReportCenter(
      {
        page: page.value,
        pageSize,
        family: family.value || undefined,
        granularity: granularity.value || undefined,
        periodMode: periodMode.value || undefined,
        archived: archiveState.value === "all" ? undefined : archiveState.value === "archived",
        q: search.value || undefined,
      },
      { headers: auth.authHeaders() },
    );
    groups.value = result.items;
    totalGroups.value = result.total_groups;
    totalVersions.value = result.total_versions;
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : "报告中心加载失败";
  } finally {
    loading.value = false;
  }
}

async function loadJobs(): Promise<void> {
  try {
    jobs.value = await listReportExportJobs(undefined, { headers: auth.authHeaders() });
  } catch {
    jobs.value = [];
  }
}

async function openPreview(report: ReportCenterVersion): Promise<void> {
  previewReport.value = report;
  previewOpen.value = true;
  previewStatus.value = "loading";
  previewError.value = "";
  try {
    previewHtml.value = await getReportCenterPreviewHtml(report, {
      headers: auth.authHeaders(),
    });
    previewStatus.value = "ready";
  } catch (error) {
    previewStatus.value = "failed";
    previewError.value = error instanceof Error ? error.message : "报告预览失败";
  }
}

async function exportReport(
  report: ReportCenterVersion,
  format: "html" | "pdf" | "xlsx" | "csv",
): Promise<void> {
  const actionKey = `${report.report_id}:${report.revision}:${format}`;
  if (activeAction.value) return;
  activeAction.value = actionKey;
  errorMessage.value = "";
  try {
    let artifact = await createReportCenterExport(report, format, {
      headers: auth.authHeaders(),
    });
    if (artifact.status === "queued" || artifact.status === "running") {
      artifact = await pollExport(report.report_id, artifact.artifact_id);
    }
    await loadJobs();
    if (artifact.status === "ready") {
      await downloadReportExport(artifact, { headers: auth.authHeaders() });
    } else {
      throw new Error(artifact.error_message || "导出任务未完成");
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : "报告导出失败";
    await loadJobs();
  } finally {
    activeAction.value = "";
  }
}

async function pollExport(reportId: string, artifactId: string) {
  for (let attempt = 0; attempt < 45; attempt += 1) {
    await new Promise((resolve) => setTimeout(resolve, 1_000));
    const artifact = await getReportExportStatus(reportId, artifactId, {
      headers: auth.authHeaders(),
    });
    if (artifact.status === "ready" || artifact.status === "failed") return artifact;
  }
  throw new Error("导出仍在后台处理中，可稍后从任务列表恢复")
}

async function toggleArchive(report: ReportCenterVersion): Promise<void> {
  if (report.legacy_read_only || activeAction.value) return;
  activeAction.value = `archive:${report.report_id}`;
  try {
    await setReportArchived(report.report_id, !report.is_archived, {
      headers: auth.authHeaders(),
    });
    await loadReports();
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : "归档状态更新失败";
  } finally {
    activeAction.value = "";
  }
}

function createInChat(): void {
  void router.push({
    path: "/dialogue",
    query: { q: "请生成上一完整周期的销售经营月报，并标明数据截止时间和重要限制。" },
  });
}

function analysisKey(item: HistoricalAnalysisSummary): string {
  return `${item.analysis_output_ref.artifact_id}:${item.analysis_output_ref.revision}`;
}

function analysisLabel(item: HistoricalAnalysisSummary): string {
  const metrics = item.metric_ids.join("、");
  return `${metrics} · ${formatTime(item.produced_at)}`;
}

function createFromAnalysis(): void {
  const selected = historicalAnalyses.value.find(
    (item) => analysisKey(item) === selectedAnalysisKey.value,
  );
  if (!selected) return;
  sessionStorage.setItem(
    "report-analysis-selection-v1",
    JSON.stringify(selected.analysis_output_ref),
  );
  void router.push({
    path: "/dialogue",
    query: { q: "请基于已选择的历史分析生成治理报告。", analysis: "selected" },
  });
}

function formatTime(value: string): string {
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? value
    : new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" }).format(parsed);
}

function qualityLabel(value: ReportCenterVersion["quality"]): string {
  return { complete: "完整", limited: "受限", unknown: "历史兼容" }[value];
}

function modeLabel(value: string): string {
  return { completed: "完整周期", current_to_date: "截至当前", exact: "指定周期" }[value] ?? value;
}

function jobTone(status: ReportExportJob["status"]): "success" | "warning" | "danger" | "neutral" {
  if (status === "ready") return "success";
  if (status === "failed" || status === "denied") return "danger";
  if (status === "queued" || status === "running") return "warning";
  return "neutral";
}
</script>

<template>
  <div class="report-center">
    <ConsolePageHeader
      crumb="DELIVERY / REPORT CENTER"
      title="报告中心"
      subtitle="按定义与精确周期管理受治理报告、不可变版本及持久化导出任务。"
    >
      <template #actions>
        <button class="secondary" type="button" :disabled="loading" @click="loadReports()">
          <RefreshCw :size="16" :class="{ spinning: loading }" /> 刷新
        </button>
        <button class="primary" type="button" @click="createInChat">
          <FilePlus2 :size="16" /> 在对话中创建
        </button>
      </template>
    </ConsolePageHeader>

    <section class="filters panel" aria-label="报告筛选">
      <input v-model="search" type="search" placeholder="搜索报告名称、周期或 Profile" @keyup.enter="loadReports(true)">
      <AppSelect
        v-model="family"
        :options="[
          { value: '', label: '全部报告族' },
          { value: 'sales_standard_v1', label: '销售经营' },
          { value: 'logistics_standard_v1', label: '物流经营' },
          { value: 'ad_hoc', label: '分析结果' },
        ]"
        aria-label="报告族"
        @change="loadReports(true)"
      />
      <AppSelect
        v-model="granularity"
        :options="[
          { value: '', label: '全部周期' },
          { value: 'day', label: '日报' },
          { value: 'week', label: '周报' },
          { value: 'month', label: '月报' },
        ]"
        aria-label="报告周期"
        @change="loadReports(true)"
      />
      <AppSelect
        v-model="periodMode"
        :options="[
          { value: '', label: '全部模式' },
          { value: 'completed', label: '完整周期' },
          { value: 'current_to_date', label: '截至当前' },
          { value: 'exact', label: '指定周期' },
        ]"
        aria-label="周期模式"
        @change="loadReports(true)"
      />
      <AppSelect
        v-model="archiveState"
        :options="[
          { value: 'active', label: '使用中' },
          { value: 'archived', label: '已归档' },
          { value: 'all', label: '全部归档状态' },
        ]"
        aria-label="归档状态"
        @change="loadReports(true)"
      />
    </section>

    <div v-if="errorMessage" class="notice error" role="alert"><ShieldAlert :size="17" /> {{ errorMessage }}</div>
    <section class="analysis-conversion panel" aria-label="从历史分析生成报告">
      <div>
        <p class="profile">ANALYSIS → REPORT</p>
        <h2>从已验证分析生成报告</h2>
        <p>选择当前账号仍有权访问的历史分析，系统会使用完整证据闭包生成报告。</p>
      </div>
      <AppSelect
        v-model="selectedAnalysisKey"
        :options="historicalAnalysisOptions"
        placeholder="暂无可用历史分析"
        :disabled="historicalLoading || !historicalAnalyses.length"
        aria-label="选择历史分析"
      />
      <button
        class="primary"
        type="button"
        :disabled="historicalLoading || !selectedAnalysisKey"
        @click="createFromAnalysis"
      >
        <FilePlus2 :size="16" /> 在对话中生成报告
      </button>
    </section>
    <div v-if="loading" class="state panel"><LoaderCircle class="spinning" /> 正在加载报告中心…</div>
    <div v-else-if="!groups.length" class="state panel">
      <strong>暂无符合条件的报告</strong>
      <span>可在对话中描述日报、周报或月报需求，生成后会出现在这里。</span>
    </div>

    <section v-else class="report-grid" aria-label="报告列表">
      <article v-for="group in groups" :key="group.group_key" class="report-card panel">
        <header>
          <div>
            <p class="profile">{{ group.latest.report_profile_id }} · r{{ group.latest.report_profile_revision }}</p>
            <h2>{{ group.title }}</h2>
            <p>{{ group.period_label }}</p>
          </div>
          <div class="badges">
            <StatusBadge :tone="group.latest.quality === 'limited' ? 'warning' : 'success'">
              {{ qualityLabel(group.latest.quality) }}
            </StatusBadge>
            <StatusBadge tone="neutral">{{ modeLabel(group.period_mode) }}</StatusBadge>
            <StatusBadge v-if="group.latest.legacy_read_only" tone="neutral">历史只读</StatusBadge>
            <StatusBadge v-if="group.latest.is_archived" tone="warning">已归档</StatusBadge>
          </div>
        </header>

        <dl>
          <div><dt>数据截止</dt><dd>{{ formatTime(group.latest.data_as_of) }}</dd></div>
          <div><dt>当前版本</dt><dd>r{{ group.latest.revision }} / {{ group.versions.length }} 个版本</dd></div>
          <div><dt>创建人</dt><dd>{{ group.latest.created_by }}</dd></div>
          <div><dt>报告族</dt><dd>{{ group.report_family }}</dd></div>
        </dl>

        <div v-if="group.latest.material_limitations.length" class="limitations">
          <ShieldAlert :size="16" />
          <span>{{ group.latest.material_limitations.join("；") }}</span>
        </div>

        <div class="actions">
          <button type="button" @click="openPreview(group.latest)"><Eye :size="15" /> 预览</button>
          <button
            v-for="format in group.latest.available_formats"
            :key="format"
            type="button"
            :disabled="Boolean(activeAction)"
            @click="exportReport(group.latest, format)"
          >
            <Download :size="14" /> {{ format.toUpperCase() }}
          </button>
          <button
            type="button"
            :disabled="group.latest.legacy_read_only || Boolean(activeAction)"
            :title="group.latest.legacy_read_only ? '历史报告保持只读' : ''"
            @click="toggleArchive(group.latest)"
          >
            <ArchiveRestore v-if="group.latest.is_archived" :size="15" />
            <Archive v-else :size="15" />
            {{ group.latest.is_archived ? "恢复" : "归档" }}
          </button>
        </div>

        <details v-if="group.versions.length > 1" class="versions">
          <summary>查看不可变版本历史</summary>
          <button
            v-for="version in group.versions"
            :key="`${version.report_id}:${version.revision}`"
            type="button"
            @click="openPreview(version)"
          >
            <span>r{{ version.revision }} · {{ formatTime(version.created_at) }}</span>
          </button>
        </details>
      </article>
    </section>

    <nav class="pagination panel" aria-label="报告分页">
      <span>共 {{ totalGroups }} 组、{{ totalVersions }} 个不可变版本</span>
      <div>
        <button type="button" :disabled="page <= 1" @click="page -= 1; loadReports()">上一页</button>
        <span>{{ page }} / {{ pageCount }}</span>
        <button type="button" :disabled="page >= pageCount" @click="page += 1; loadReports()">下一页</button>
      </div>
    </nav>

    <section class="jobs panel" aria-label="持久化导出任务">
      <header><div><p class="profile">RECOVERY</p><h2>导出任务</h2></div><button type="button" @click="loadJobs"><RefreshCw :size="15" /> 恢复状态</button></header>
      <p v-if="!jobs.length" class="muted">暂无导出任务。</p>
      <div v-else class="job-list">
        <div v-for="job in jobs" :key="job.artifact_id" class="job-row">
          <span>{{ job.format.toUpperCase() }} · r{{ job.report_revision ?? "-" }}</span>
          <StatusBadge :tone="jobTone(job.status)">{{ job.status }}</StatusBadge>
          <small>{{ formatTime(job.created_at) }}</small>
          <button v-if="job.status === 'ready'" type="button" @click="downloadReportExport(job, { headers: auth.authHeaders() })">下载</button>
          <small v-else-if="job.error_message" class="danger">{{ job.error_message }}</small>
        </div>
      </div>
    </section>

    <ReportPreviewDrawer
      :open="previewOpen"
      :status="previewStatus"
      :html="previewHtml"
      :error="previewError"
      :report-title="previewReport?.title"
      :period-label="previewReport?.period_label"
      :data-as-of="previewReport?.data_as_of"
      :quality="previewReport?.quality"
      :limitations="previewReport?.material_limitations"
      @close="previewOpen = false"
      @retry="previewReport && openPreview(previewReport)"
    />
  </div>
</template>

<style scoped>
.report-center { display: grid; gap: var(--console-section-gap); }
.panel { padding: 18px; border: 1px solid var(--console-border); border-radius: var(--console-card-radius); background: var(--console-card-bg); box-shadow: var(--console-card-shadow-soft); }
.filters { display: grid; grid-template-columns: minmax(240px, 2fr) repeat(4, minmax(130px, 1fr)); gap: 10px; }
.filters input, button { min-height: 38px; border: 1px solid var(--console-border); border-radius: 8px; background: #fffefa; color: var(--console-text-primary); padding: 0 11px; }
.analysis-conversion { display: grid; grid-template-columns: minmax(280px, 1fr) minmax(260px, 1fr) auto; align-items: center; gap: 16px; }
.analysis-conversion h2, .analysis-conversion p { margin: 2px 0; }
button { display: inline-flex; align-items: center; justify-content: center; gap: 6px; font-weight: var(--weight-semibold); cursor: pointer; }
button:disabled { cursor: not-allowed; opacity: .5; }
.primary { color: var(--c-on-brand); background: var(--console-primary); border-color: var(--console-primary); }
.report-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--console-section-gap); }
.report-card { display: grid; gap: 16px; }
.report-card header, .jobs header, .pagination, .pagination div, .actions, .badges { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.report-card h2, .jobs h2 { margin: 2px 0 4px; font-size: var(--text-section); }
.report-card header p, .profile { margin: 0; color: var(--console-text-secondary); font-size: var(--text-caption); }
.profile { color: var(--console-primary-ink); font-weight: var(--weight-semibold); letter-spacing: .08em; }
.badges, .actions { flex-wrap: wrap; justify-content: flex-end; }
dl { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin: 0; }
dt { color: var(--console-text-secondary); font-size: var(--text-caption); }
dd { margin: 3px 0 0; font-size: var(--text-label); overflow-wrap: anywhere; }
.limitations, .notice { display: flex; align-items: flex-start; gap: 8px; padding: 10px 12px; border-radius: 8px; }
.limitations { color: #8a651e; background: #fff7df; border: 1px solid #ead9a9; font-size: var(--text-caption); }
.notice.error { color: #a33a34; background: #fff1ef; border: 1px solid #edc0bc; }
.state { display: grid; min-height: 220px; place-items: center; align-content: center; gap: 8px; color: var(--console-text-secondary); }
.versions { border-top: 1px solid var(--console-border); padding-top: 12px; }
.versions summary { cursor: pointer; font-weight: var(--weight-semibold); }
.versions button { display: flex; width: 100%; justify-content: space-between; margin-top: 8px; }
.pagination { padding-block: 12px; }
.jobs { display: grid; gap: 12px; }
.job-list { display: grid; gap: 8px; }
.job-row { display: grid; grid-template-columns: minmax(160px, 1fr) 100px 180px auto; align-items: center; gap: 10px; padding: 9px 0; border-top: 1px solid var(--console-border); }
.muted { color: var(--console-text-secondary); }
.danger { color: #a33a34; }
.spinning { animation: spin .9s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
@media (max-width: 1100px) { .filters, .report-grid { grid-template-columns: 1fr 1fr; } .filters input { grid-column: 1 / -1; } }
@media (max-width: 700px) { .filters, .report-grid, dl, .analysis-conversion { grid-template-columns: 1fr; } .report-card header, .pagination { align-items: flex-start; flex-direction: column; } .badges, .actions { justify-content: flex-start; } .job-row { grid-template-columns: 1fr auto; } }
</style>
