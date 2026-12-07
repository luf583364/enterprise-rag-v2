<script setup lang="ts">
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import {
  Archive,
  ArchiveRestore,
  Download,
  Eye,
  FilePlus2,
  FileText,
  LoaderCircle,

  ShieldAlert,
  Search,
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
const historicalError = ref("");
const jobsLoading = ref(false);
const jobsError = ref("");
const activeView = ref<"reports" | "jobs">("reports");
const jobPage = ref(1);
const jobPageSize = 8;
const jobPageCount = computed(() => Math.max(1, Math.ceil(jobs.value.length / jobPageSize)));
const visibleJobs = computed(() => jobs.value.slice((jobPage.value - 1) * jobPageSize, jobPage.value * jobPageSize));
const canRead = computed(() => auth.hasCapability("report.read"));
const canExport = computed(() => auth.hasCapability("report.export"));
const canGenerate = computed(() => auth.hasCapability("report.generate"));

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
  if (!canGenerate.value) return;
  historicalLoading.value = true;
  historicalError.value = "";
  try {
    historicalAnalyses.value = await listHistoricalAnalyses({ headers: auth.authHeaders() });
    if (!historicalAnalyses.value.some((item) => analysisKey(item) === selectedAnalysisKey.value)) {
      selectedAnalysisKey.value = historicalAnalyses.value[0]
        ? analysisKey(historicalAnalyses.value[0])
        : "";
    }
  } catch (error) {
    historicalAnalyses.value = [];
    selectedAnalysisKey.value = "";
    historicalError.value = error instanceof Error ? error.message : "历史分析加载失败";
  } finally {
    historicalLoading.value = false;
  }
}

async function loadReports(resetPage = false): Promise<void> {
  if (!canRead.value) return;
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
  if (!canExport.value || jobsLoading.value) return;
  jobsLoading.value = true;
  jobsError.value = "";
  try {
    jobs.value = await listReportExportJobs(undefined, { headers: auth.authHeaders() });
    jobPage.value = Math.min(jobPage.value, jobPageCount.value);
  } catch (error) {
    jobs.value = [];
    jobsError.value = error instanceof Error ? error.message : "导出任务加载失败";
  } finally {
    jobsLoading.value = false;
  }
}

async function downloadJob(job: ReportExportJob): Promise<void> {
  if (!canExport.value || activeAction.value) return;
  activeAction.value = job.artifact_id;
  jobsError.value = "";
  try {
    await downloadReportExport(job, { headers: auth.authHeaders() });
  } catch (error) {
    jobsError.value = error instanceof Error ? error.message : "下载失败，请重试";
  } finally {
    activeAction.value = "";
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
  if (!canExport.value || activeAction.value) return;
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
  if (!canExport.value || report.legacy_read_only || activeAction.value) return;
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
  if (!canGenerate.value) return;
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
  if (!canGenerate.value) return;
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

function reportTitle(title: string): string {
  // Translate the legacy generated label; preserve custom titles and stored metadata.
  const labels: Record<string, string> = { analysis_result报告: "分析结果报告" };
  return labels[title] ?? title;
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

function jobLabel(status: ReportExportJob["status"]): string {
  return { ready: "可下载", queued: "排队中", running: "生成中", failed: "生成失败", denied: "无权导出" }[status];
}

function jobTitle(job: ReportExportJob): string {
  const group = groups.value.find((group) => group.versions.some((version) => version.report_id === job.report_id));
  return group ? reportTitle(group.title) : `报告 ${job.report_id}`;
}
</script>

<template>
  <div class="report-center">
    <ConsolePageHeader
      title="报告中心"
      subtitle="查找、预览和导出报告，随时回看历史版本。"
    >
      <template #actions>
        <ConsoleRefreshButton :disabled="loading || jobsLoading" :loading="loading || jobsLoading" @refresh="activeView === 'reports' ? loadReports() : loadJobs()" />
        <button v-if="canGenerate" class="primary" type="button" @click="createInChat">
          <FilePlus2 :size="16" /> 在对话中创建
        </button>
      </template>
    </ConsolePageHeader>

    <nav class="view-switcher" aria-label="报告中心视图">
      <button type="button" :aria-pressed="activeView === 'reports'" @click="activeView = 'reports'"><FileText :size="17" /> 报告列表</button>
      <button v-if="canExport" type="button" :aria-pressed="activeView === 'jobs'" @click="activeView = 'jobs'"><Download :size="17" /> 导出任务 <span v-if="jobs.length">{{ jobs.length }}</span></button>
    </nav>

    <div v-show="activeView === 'reports'" class="report-library">
      <section v-if="canRead" class="filters panel" aria-label="报告筛选">
        <form class="search-form" role="search" @submit.prevent="loadReports(true)">
          <label class="field-shell">
            <Search :size="17" aria-hidden="true" />
            <input v-model="search" type="search" aria-label="搜索报告" placeholder="搜索报告名称、周期或配置标识">
          </label>
          <button type="submit" :disabled="loading">搜索</button>
        </form>
        <AppSelect
          v-model="family"
          :options="[
            { value: '', label: '全部报告类型' },
            { value: 'sales_standard_v1', label: '销售经营' },
            { value: 'logistics_standard_v1', label: '物流经营' },
            { value: 'ad_hoc', label: '分析结果' },
          ]"
          aria-label="报告类型"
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
      <details v-if="canGenerate" class="analysis-conversion panel">
        <summary>从已验证分析生成报告 <span>{{ historicalLoading ? '加载中' : historicalError ? '加载失败' : `${historicalAnalyses.length} 项可选分析` }}</span></summary>
        <p>复用当前账号可访问的分析结果，在对话中继续生成报告。</p>
        <div v-if="historicalError" class="notice error" role="alert">{{ historicalError }} <ConsoleRefreshButton label="重试" @refresh="loadHistoricalAnalyses" /></div>
        <div class="analysis-controls">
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
        </div>
      </details>
      <div v-if="!canRead" class="state panel"><ShieldAlert :size="26" /><strong>当前账号暂无报告查看权限</strong><span>请联系管理员确认授权。</span></div>
      <div v-else-if="loading" class="state panel" role="status"><LoaderCircle class="spinning" /> 正在加载报告中心…</div>
      <div v-else-if="!groups.length && !errorMessage" class="state panel">
        <strong>暂无符合条件的报告</strong>
        <span>可在对话中描述日报、周报或月报需求，生成后会出现在这里。</span>
      </div>

      <section v-else-if="groups.length" class="report-grid panel" aria-label="报告列表">
        <header class="library-heading"><h2>报告目录</h2><span>当前筛选共 {{ totalGroups }} 组 · {{ totalVersions }} 个版本</span></header>
        <article v-for="group in groups" :key="group.group_key" class="report-card">
          <div class="report-row">
            <span class="report-icon" aria-hidden="true"><FileText :size="22" /></span>
            <div class="report-heading">
              <h2>{{ reportTitle(group.title) }}</h2>
              <p class="period">{{ group.period_label }} <span>· {{ modeLabel(group.period_mode) }}</span></p>
              <div class="badges">
                <StatusBadge :tone="group.latest.quality === 'limited' ? 'warning' : group.latest.quality === 'complete' ? 'success' : 'neutral'">
                  {{ qualityLabel(group.latest.quality) }}
                </StatusBadge>
                <StatusBadge v-if="group.latest.legacy_read_only" tone="neutral">历史只读</StatusBadge>
                <StatusBadge v-if="group.latest.is_archived" tone="warning">已归档</StatusBadge>
              </div>
            </div>
            <div class="report-meta"><span>数据截止</span><strong>{{ formatTime(group.latest.data_as_of) }}</strong><small>版本 r{{ group.latest.revision }} · 共 {{ group.versions.length }} 个版本</small></div>
            <div class="actions">
              <button class="preview-button" type="button" @click="openPreview(group.latest)"><Eye :size="15" /> 预览</button>
              <AppSelect v-if="canExport" :model-value="''" :options="group.latest.available_formats.map(format => ({ value: format, label: `导出 ${format.toUpperCase()}` }))" :placeholder="activeAction.startsWith(`${group.latest.report_id}:${group.latest.revision}:`) ? '正在导出…' : '导出报告'" :disabled="Boolean(activeAction) || !group.latest.available_formats.length" :aria-label="`导出 ${group.title} r${group.latest.revision}`" @update:model-value="exportReport(group.latest, $event as ReportCenterVersion['available_formats'][number])" />
            </div>
          </div>

          <div v-if="group.latest.material_limitations.length" class="limitations">
            <ShieldAlert :size="16" />
            <span>{{ group.latest.material_limitations.join("；") }}</span>
          </div>

          <details class="versions">
            <summary>报告详情与版本历史 <span>{{ group.versions.length }} 个版本</span></summary>
            <dl>
              <div><dt>报告配置</dt><dd>{{ group.latest.report_profile_id }} · r{{ group.latest.report_profile_revision }}</dd></div>
              <div><dt>报告类型标识</dt><dd>{{ group.report_family }}</dd></div>
              <div><dt>创建人 ID</dt><dd>{{ group.latest.created_by }}</dd></div>
            </dl>
            <p class="history-caption">查看不可变版本历史 · 已保存版本不会被覆盖</p>
            <div class="version-list">
              <button v-for="version in group.versions" :key="`${version.report_id}:${version.revision}`" type="button" @click="openPreview(version)"><Eye :size="14" /><span>r{{ version.revision }} · {{ formatTime(version.created_at) }}</span></button>
            </div>
            <button
              v-if="canExport"
              class="archive-button"
              type="button"
              :disabled="group.latest.legacy_read_only || Boolean(activeAction)"
              :title="group.latest.legacy_read_only ? '历史报告保持只读' : ''"
              @click="toggleArchive(group.latest)"
            >
              <ArchiveRestore v-if="group.latest.is_archived" :size="15" />
              <Archive v-else :size="15" />
              {{ group.latest.is_archived ? "恢复" : "归档" }}
            </button>
          </details>
        </article>
      </section>

      <nav v-if="canRead && totalGroups" class="pagination" aria-label="报告分页">
        <span>每页最多 {{ pageSize }} 组报告</span>
        <div>
          <button type="button" :disabled="loading || page <= 1" @click="page -= 1; loadReports()">上一页</button>
          <span>{{ page }} / {{ pageCount }}</span>
          <button type="button" :disabled="loading || page >= pageCount" @click="page += 1; loadReports()">下一页</button>
        </div>
      </nav>
    </div>

    <section v-if="canExport" v-show="activeView === 'jobs'" class="jobs panel" aria-label="持久化导出任务">
      <header><div><h2>导出任务</h2><p class="muted">查看生成进度，下载已完成的文件。</p></div><ConsoleRefreshButton :disabled="jobsLoading" :loading="jobsLoading" label="恢复状态" @refresh="loadJobs" /></header>
      <div v-if="jobsError" class="notice error" role="alert">{{ jobsError }}</div>
      <p v-if="jobsLoading" class="muted" role="status">正在加载导出任务…</p>
      <p v-else-if="!jobs.length && !jobsError" class="muted">暂无导出任务。选择报告并导出后，可在这里继续下载。</p>
      <div v-else class="job-list">
        <div v-for="job in visibleJobs" :key="job.artifact_id" class="job-row">
          <span class="job-format">{{ job.format.toUpperCase() }}</span>
          <div class="job-copy"><strong>{{ jobTitle(job) }}</strong><small>版本 r{{ job.report_revision ?? "-" }} · {{ job.artifact_id }}</small><small v-if="job.error_message" class="danger">{{ job.error_message }}</small></div>
          <StatusBadge :tone="jobTone(job.status)">{{ jobLabel(job.status) }}</StatusBadge>
          <small>{{ formatTime(job.created_at) }}</small>
          <button v-if="job.status === 'ready'" type="button" :disabled="Boolean(activeAction)" @click="downloadJob(job)"><Download :size="14" />{{ activeAction === job.artifact_id ? '下载中…' : '下载' }}</button>
        </div>
      </div>
      <nav v-if="jobs.length > jobPageSize" class="pagination" aria-label="导出任务分页"><span>共 {{ jobs.length }} 项任务</span><div><button type="button" :disabled="jobPage <= 1" @click="jobPage -= 1">上一页</button><span>{{ jobPage }} / {{ jobPageCount }}</span><button type="button" :disabled="jobPage >= jobPageCount" @click="jobPage += 1">下一页</button></div></nav>
    </section>

    <ReportPreviewDrawer
      :open="previewOpen"
      :status="previewStatus"
      :html="previewHtml"
      :error="previewError"
      :report-title="previewReport ? reportTitle(previewReport.title) : undefined"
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
.report-center, .report-library { display: grid; gap: var(--console-section-gap); min-width: 0; }
.report-center { width: 100%; max-width: 1440px; margin: 0 auto; }
.report-center :deep(.page-header) { margin-bottom: 4px; }
.panel { min-width: 0; padding: 20px; border: var(--border-width) solid var(--console-border); border-radius: var(--console-card-radius); background: var(--console-card-bg); }
button { display: inline-flex; align-items: center; justify-content: center; gap: 6px; min-height: 36px; padding: 0 12px; border: var(--border-width) solid var(--console-border-strong); border-radius: 8px; background: var(--c-surface); color: var(--console-text-primary); font: inherit; font-size: var(--text-label); font-weight: var(--weight-semibold); cursor: pointer; }
button:disabled { cursor: not-allowed; opacity: .5; }
button:hover:not(:disabled) { background: var(--c-surface-2); }
.report-center :is(button, summary):focus-visible { outline: 2px solid var(--console-primary); outline-offset: 3px; }
.primary, .primary:hover:not(:disabled) { color: var(--c-on-brand); background: var(--console-primary); border-color: var(--console-primary); }
.view-switcher { display: flex; gap: 24px; border-bottom: var(--border-width) solid var(--console-border); }
.view-switcher button { padding: 12px 4px; border: 0; border-radius: 0; border-bottom: 2px solid transparent; background: transparent; color: var(--console-text-secondary); }
.view-switcher button[aria-pressed="true"] { border-bottom-color: var(--console-primary); color: var(--console-primary-ink); }
.view-switcher button span { padding: 1px 7px; border-radius: 6px; background: var(--console-primary-soft); font-size: var(--text-caption); }
.filters { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
.search-form { display: flex; align-items: center; gap: 8px; grid-column: 1 / -1; color: var(--console-text-muted); }
.search-form .field-shell { display: flex; flex: 1; align-items: center; gap: 8px; padding: 0 12px; }
.search-form svg { flex: none; }
.search-form input { flex: 1; }
.analysis-conversion { padding-block: 14px; }
summary { cursor: pointer; color: var(--console-text-secondary); font-size: var(--text-label); }
summary span { margin-left: 12px; color: var(--console-text-muted); font-size: var(--text-caption); font-weight: var(--weight-regular); }
.analysis-conversion > p { margin: 14px 0; color: var(--console-text-secondary); font-size: var(--text-label); }
.analysis-controls { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 12px; }
.report-grid { padding: 0; overflow: hidden; }
.library-heading, .jobs header, .pagination, .pagination div { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.library-heading { padding: 18px 22px; }
.library-heading h2, .jobs h2 { margin: 0; font-size: var(--text-section); }
.library-heading > span, .pagination { color: var(--console-text-secondary); font-size: var(--text-label); }
.report-card { padding: 20px 22px 14px; border-top: var(--border-width) solid var(--console-border); }
.report-row { display: grid; grid-template-columns: auto minmax(0, 1fr) minmax(165px, .5fr) auto; align-items: center; gap: 18px; }
.report-icon { display: grid; place-items: center; width: 44px; height: 50px; border-radius: 10px; background: var(--console-primary-soft); color: var(--console-primary-ink); }
.report-heading { min-width: 0; }
.report-heading h2 { margin: 0 0 7px; color: var(--console-text-primary); font-size: var(--text-chat); overflow-wrap: anywhere; }
.period { margin: 0; color: var(--console-text-secondary); font-size: var(--text-label); font-variant-numeric: tabular-nums; }
.period span { color: var(--console-text-muted); }
.badges { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 9px; }
.report-meta { display: grid; gap: 5px; color: var(--console-text-secondary); font-size: var(--text-caption); font-variant-numeric: tabular-nums; }
.report-meta strong { color: var(--console-text-primary); font-size: var(--text-label); font-weight: var(--weight-medium); }
.report-meta small { font-size: var(--text-caption); }
.actions { display: flex; align-items: center; gap: 8px; }
.actions :deep(.app-select) { width: 125px; }
.preview-button { color: var(--console-primary-ink); }
.limitations, .notice { display: flex; align-items: flex-start; gap: 8px; padding: 10px 12px; border-radius: 8px; overflow-wrap: anywhere; }
.limitations svg, .notice svg { flex: none; }
.limitations { margin-top: 14px; color: var(--console-warning); background: var(--console-warning-soft); font-size: var(--text-label); }
.notice.error { color: var(--console-danger); background: var(--console-danger-soft); }
.state { display: grid; min-height: 220px; place-items: center; align-content: center; gap: 12px; color: var(--console-text-secondary); text-align: center; }
.versions { margin-top: 14px; }
.versions summary { font-size: var(--text-caption); }
.versions dl { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; margin: 18px 0; }
dt { color: var(--console-text-secondary); font-size: var(--text-caption); }
dd { margin: 6px 0 0; font-size: var(--text-label); overflow-wrap: anywhere; }
.history-caption { color: var(--console-text-secondary); font-size: var(--text-caption); }
.version-list { display: flex; flex-wrap: wrap; gap: 8px; }
.versions .archive-button { margin-top: 16px; }
.pagination { padding-block: 8px; }
.jobs { display: grid; gap: 16px; }
.jobs header p { margin: 6px 0 0; font-size: var(--text-label); }
.job-list { display: grid; }
.job-row { display: grid; grid-template-columns: 52px minmax(0, 1fr) 84px 160px 88px; align-items: center; gap: 16px; padding: 18px 0; border-top: var(--border-width) solid var(--console-border); }
.job-format { display: grid; place-items: center; height: 42px; border-radius: 8px; background: var(--console-primary-soft); color: var(--console-primary-ink); font-size: var(--text-caption); font-weight: var(--weight-semibold); }
.job-copy { display: grid; gap: 5px; min-width: 0; overflow-wrap: anywhere; }
.job-copy strong { font-size: var(--text-label); font-weight: var(--weight-medium); }
.job-row small { font-size: var(--text-caption); color: var(--console-text-secondary); }
.job-copy .danger { color: var(--console-danger); }
.muted { color: var(--console-text-secondary); }
.spinning { animation: spin .9s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .spinning { animation: none; } }
@media (max-width: 1100px) {
  .report-row { grid-template-columns: auto minmax(0, 1fr) auto; }
  .report-meta { grid-column: 2; }
  .actions { grid-column: 3; grid-row: 1 / 3; }
  .job-row { grid-template-columns: 44px minmax(0, 1fr) 88px; gap: 12px; }
  .job-row > small { grid-column: 2; }
}
@media (max-width: 700px) {
  .panel { padding: 16px; }
  .filters { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .analysis-controls { grid-template-columns: minmax(0, 1fr); }
  .report-grid { padding: 0; }
  .report-card, .library-heading { padding: 16px; }
  .report-row { grid-template-columns: auto minmax(0, 1fr); gap: 12px; }
  .actions { grid-column: 1 / -1; grid-row: auto; justify-content: flex-end; }
  .versions dl { grid-template-columns: minmax(0, 1fr); }
  .pagination { align-items: flex-start; }
  .job-row { gap: 8px; }
}
</style>
