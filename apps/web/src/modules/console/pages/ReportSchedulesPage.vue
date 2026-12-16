<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";

import {
  activateReportSchedule,
  archiveReportSchedule,
  createReportSchedule,
  editReportSchedule,
  listReportScheduleRuns,
  listReportSchedules,
  pauseReportSchedule,
  previewReportSchedule,
  resumeReportSchedule,
  retryLatestReportBackfill,
  reviseReportScheduleRecipients,
  upgradeReportScheduleTemplate,
  type ReportRunProjection,
  type ReportScheduleProjection,
  type ScheduleStatus,
} from "@/api/reportSchedules";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import { useAuthStore } from "@/stores/auth";
import { useAppDialog } from "@/composables/useAppDialog";

const auth = useAuthStore();
const ask = useAppDialog();
const canManage = computed(() => auth.hasCapability("report.schedule.manage"));
const items = ref<ReportScheduleProjection[]>([]);
const runs = reactive<Record<string, ReportRunProjection[]>>({});
const status = ref<ScheduleStatus | "">("");
const busy = ref(false);
const error = ref("");
const previewInputs = reactive<Record<string, { id: string; revision: number }>>({});
const confirmed = reactive<Record<string, boolean>>({});
const showCreate = ref(false);
const draft = reactive({
  definitionId: "",
  definitionRevision: 1,
  definitionHash: "",
  frequency: "daily" as "daily" | "weekly" | "monthly",
  localTime: "08:00:00",
  selector: 1,
  recipients: "",
});

onMounted(load);

async function load(): Promise<void> {
  if (!canManage.value) return;
  busy.value = true;
  error.value = "";
  try {
    items.value = (await listReportSchedules(status.value || undefined)).items;
    for (const item of items.value) {
      previewInputs[item.schedule.schedule_id] ||= { id: "", revision: 1 };
    }
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : "报告计划加载失败";
  } finally {
    busy.value = false;
  }
}

async function createDraft(): Promise<void> {
  await perform(async () => {
    await createReportSchedule({
      definition_ref: {
        schema_version: "versioned-artifact-ref.v1",
        artifact_id: draft.definitionId,
        artifact_schema_version: "standard-report-definition.v1",
        revision: draft.definitionRevision,
        artifact_hash: draft.definitionHash,
      },
      recurrence: {
        frequency: draft.frequency,
        local_time: draft.localTime,
        weekday: draft.frequency === "weekly" ? draft.selector : null,
        day_of_month: draft.frequency === "monthly" ? draft.selector : null,
      },
      timezone: "Asia/Shanghai",
      readiness_deadline_minutes: 120,
      retry_policy: { max_attempts: 3, retry_delay_seconds: 300 },
      recipient_actor_ids: draft.recipients.split(",").map((item) => item.trim()).filter(Boolean),
    });
    showCreate.value = false;
  });
}

async function preview(item: ReportScheduleProjection): Promise<void> {
  const input = previewInputs[item.schedule.schedule_id];
  if (!input?.id) return;
  await perform(async () => {
    await previewReportSchedule(item.schedule.schedule_id, {
      expected_revision: item.schedule.revision,
      preview_report_snapshot_id: input.id,
      preview_report_snapshot_revision: input.revision,
    });
    confirmed[item.schedule.schedule_id] = true;
  }, false);
}

async function activate(item: ReportScheduleProjection): Promise<void> {
  const input = previewInputs[item.schedule.schedule_id];
  if (!confirmed[item.schedule.schedule_id] || !input?.id) return;
  await perform(() => activateReportSchedule(item.schedule.schedule_id, {
    expected_revision: item.schedule.revision,
    preview_report_snapshot_id: input.id,
    preview_report_snapshot_revision: input.revision,
  }));
}

async function toggle(item: ReportScheduleProjection): Promise<void> {
  const action = item.schedule.status === "active" ? pauseReportSchedule : resumeReportSchedule;
  await perform(() => action(item.schedule.schedule_id, item.schedule.revision));
}

async function quickEdit(item: ReportScheduleProjection): Promise<void> {
  await perform(() => editReportSchedule(item.schedule.schedule_id, {
    expected_revision: item.schedule.revision,
    recurrence: item.schedule.recurrence,
    timezone: item.schedule.timezone,
    readiness_deadline_minutes: item.schedule.readiness_deadline_minutes,
    retry_policy: item.schedule.retry_policy,
  }));
}

async function recipients(item: ReportScheduleProjection): Promise<void> {
  const result = await ask({
    title: "修改接收人", fields: [{ label: "接收人 ID（多个用逗号分隔）" }], confirmLabel: "保存",
  });
  if (!result) return;
  await perform(() => reviseReportScheduleRecipients(
    item.schedule.schedule_id,
    item.schedule.revision,
    result[0].split(",").map((entry) => entry.trim()).filter(Boolean),
  ));
}

async function upgradeTemplate(item: ReportScheduleProjection): Promise<void> {
  const result = await ask({
    title: "升级报告模板", confirmLabel: "升级",
    fields: [{ label: "已发布的模板版本号", number: true }, { label: "该版本的 SHA-256" }],
  });
  if (!result) return;
  const revision = Number(result[0]);
  const hash = result[1];
  if (!Number.isInteger(revision) || revision < 1 || !hash) return;
  await perform(() => upgradeReportScheduleTemplate(
    item.schedule.schedule_id,
    item.schedule.revision,
    { ...item.schedule.definition_ref, revision, artifact_hash: hash },
  ));
}

async function retryBackfill(item: ReportScheduleProjection): Promise<void> {
  await perform(() => retryLatestReportBackfill(
    item.schedule.schedule_id,
    item.schedule.revision,
  ));
}

async function archive(item: ReportScheduleProjection): Promise<void> {
  await perform(() => archiveReportSchedule(item.schedule.schedule_id, item.schedule.revision));
}

async function loadRuns(item: ReportScheduleProjection): Promise<void> {
  await perform(async () => {
    runs[item.schedule.schedule_id] = (await listReportScheduleRuns(item.schedule.schedule_id)).items;
  }, false);
}

async function perform(action: () => Promise<unknown>, reload = true): Promise<void> {
  busy.value = true;
  error.value = "";
  try {
    await action();
    if (reload) await load();
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : "操作失败";
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <section class="schedule-page">
    <ConsolePageHeader title="定时报告">
      <template #actions>
        <button v-if="canManage" class="primary" type="button" @click="showCreate = !showCreate">新建草稿</button>
      </template>
    </ConsolePageHeader>

    <p v-if="!canManage" class="notice">当前账号没有 report.schedule.manage 权限。</p>
    <template v-else>
      <form v-if="showCreate" class="panel create" @submit.prevent="createDraft">
        <input v-model="draft.definitionId" required placeholder="Definition ID">
        <input v-model.number="draft.definitionRevision" required type="number" min="1" placeholder="Revision">
        <input v-model="draft.definitionHash" required minlength="64" maxlength="64" placeholder="Definition SHA-256">
        <AppSelect
          v-model="draft.frequency"
          :options="[
            { value: 'daily', label: '日报' },
            { value: 'weekly', label: '周报' },
            { value: 'monthly', label: '月报' },
          ]"
          aria-label="报告频率"
        />
        <input v-model="draft.localTime" type="time" step="1">
        <input v-if="draft.frequency !== 'daily'" v-model.number="draft.selector" type="number" :min="draft.frequency === 'weekly' ? 0 : 1" :max="draft.frequency === 'weekly' ? 6 : 28" :placeholder="draft.frequency === 'weekly' ? '星期（0-6）' : '每月日期（1-28）'">
        <input v-model="draft.recipients" required placeholder="接收人 actor ID，逗号分隔">
        <button class="primary" :disabled="busy" type="submit">保存草稿</button>
      </form>

      <div class="toolbar">
        <AppSelect
          v-model="status"
          :options="[
            { value: '', label: '全部状态' },
            { value: 'draft', label: '草稿' },
            { value: 'active', label: '运行中' },
            { value: 'paused', label: '已暂停' },
            { value: 'suspended', label: '需复核' },
            { value: 'archived', label: '已归档' },
          ]"
          aria-label="计划状态"
          @change="load()"
        />
        <ConsoleRefreshButton :loading="busy" label="刷新运行状态" @refresh="load" />
      </div>
      <p v-if="error" class="error">{{ error }}</p>
      <p v-if="!busy && !items.length" class="notice">暂无定时报告。</p>

      <article v-for="item in items" :key="item.schedule.schedule_id" class="panel schedule-card">
        <header><div><small>{{ item.schedule.recurrence.frequency }} · {{ item.schedule.timezone }}</small><h2>{{ item.definition_name }}</h2></div><b>{{ item.schedule.status }}</b></header>
        <dl>
          <div><dt>计划版本</dt><dd>v{{ item.schedule.revision }} / {{ item.version_count }} 个历史版本</dd></div>
          <div><dt>固定模板</dt><dd>{{ item.pinned_template_ref.artifact_id }} · r{{ item.pinned_template_ref.revision }}</dd></div>
          <div><dt>最近运行</dt><dd>{{ item.latest_run?.run.status ?? "尚未运行" }}</dd></div>
          <div><dt>报告 / 交付 / 导出</dt><dd>{{ item.latest_run?.snapshot_quality ?? "—" }} / {{ item.latest_run?.delivery_status ?? "—" }} / {{ item.latest_run?.export_status ?? "—" }}</dd></div>
        </dl>
        <p v-if="item.action_reason || item.latest_run?.status_reason" class="reason">{{ item.action_reason || item.latest_run?.status_reason }}</p>
        <div v-if="item.can_manage" class="actions">
          <template v-if="item.schedule.status === 'draft' || item.schedule.status === 'suspended'">
            <input v-model="previewInputs[item.schedule.schedule_id].id" placeholder="V4 预览 Snapshot ID">
            <input v-model.number="previewInputs[item.schedule.schedule_id].revision" type="number" min="1" aria-label="预览版本">
            <button type="button" @click="preview(item)">预览</button>
            <button type="button" :disabled="!confirmed[item.schedule.schedule_id]" @click="activate(item)">确认并启用</button>
          </template>
          <button v-if="item.schedule.status === 'active' || item.schedule.status === 'paused'" type="button" @click="toggle(item)">{{ item.schedule.status === "active" ? "暂停" : "恢复" }}</button>
          <button type="button" @click="quickEdit(item)">保存为新版本</button>
          <button type="button" @click="recipients(item)">更新接收人</button>
          <button type="button" @click="upgradeTemplate(item)">升级模板</button>
          <button v-if="item.schedule.status === 'active'" type="button" @click="retryBackfill(item)">补跑最新周期</button>
          <button type="button" @click="loadRuns(item)">运行历史</button>
          <button type="button" @click="archive(item)">归档</button>
        </div>
        <ul v-if="runs[item.schedule.schedule_id]" class="runs">
          <li v-for="run in runs[item.schedule.schedule_id]" :key="run.run.run_id">{{ run.run.nominal_period.period_start }} — {{ run.run.status }} · {{ run.snapshot_quality ?? "无快照" }} · {{ run.delivery_status }} · {{ run.export_status }}</li>
        </ul>
      </article>
    </template>
  </section>
</template>

<style scoped>
.schedule-page{display:grid;gap:16px}.panel{padding:18px;border:var(--border-width) solid var(--console-border);border-radius:12px;background:var(--c-surface)}.create{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}.toolbar,.actions,.schedule-card header{display:flex;align-items:center;gap:9px}.toolbar{justify-content:flex-end}.schedule-card{display:grid;gap:14px}.schedule-card header{justify-content:space-between}.schedule-card h2{margin:3px 0}.schedule-card small,dt{color:var(--console-text-muted)}dl{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin:0}dl div{padding:10px;background:var(--console-page-bg);border-radius:8px}dd{margin:3px 0 0;font-weight: var(--weight-semibold);overflow-wrap:anywhere}.actions{flex-wrap:wrap}.actions input:first-of-type{min-width:240px}.actions input[type=number]{width:80px}.primary{border:0;background:var(--console-primary);color: var(--c-on-brand)}.primary,button{min-height:36px;padding:0 11px;border-radius:8px}input{min-height:36px}.notice,.reason{padding:12px;border-radius:8px;background:var(--console-primary-soft);color: var(--console-primary-ink)}.error{padding:12px;border-radius:8px;background:var(--console-danger-soft);color:var(--console-danger)}.runs{display:grid;gap:7px;margin:0;padding-left:20px;color:var(--console-text-secondary)}
.toolbar { justify-content: space-between; flex-wrap: wrap; }
.toolbar :deep(.app-select) { width: min(100%, 240px); }
</style>
