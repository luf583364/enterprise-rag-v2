<script setup lang="ts">
import { computed } from "vue";
import { AlertCircle, CalendarDays, FileText, RefreshCw, ShieldCheck, X } from "@lucide/vue";

type PreviewStatus = "idle" | "loading" | "ready" | "failed";

const props = withDefaults(
  defineProps<{
    open: boolean;
    status?: PreviewStatus;
    html?: string;
    error?: string;
    reportTitle?: string;
    periodLabel?: string;
    dataAsOf?: string;
    quality?: "complete" | "limited" | "unknown";
    limitations?: string[];
  }>(),
  {
    status: "idle",
    html: "",
    error: "",
    reportTitle: "正式分析报告",
    periodLabel: "",
    dataAsOf: "",
    quality: "unknown",
    limitations: () => [],
  },
);

const emit = defineEmits<{
  close: [];
  retry: [];
}>();

const formattedDataAsOf = computed(() => {
  if (!props.dataAsOf) return "";
  const value = new Date(props.dataAsOf);
  if (Number.isNaN(value.getTime())) return props.dataAsOf;
  return new Intl.DateTimeFormat("zh-CN", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "Asia/Shanghai",
  }).format(value);
});
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="report-preview-backdrop" @click.self="emit('close')">
      <section
        class="report-preview-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="report-preview-title"
      >
        <header class="report-preview-drawer__header">
          <div class="report-preview-drawer__title-group">
            <span class="report-preview-drawer__mark"><FileText :size="19" /></span>
            <div>
              <p>REPORT PREVIEW</p>
              <h2 id="report-preview-title">{{ reportTitle }}</h2>
            </div>
          </div>
          <button type="button" aria-label="关闭正式报告预览" @click="emit('close')">
            <X :size="20" />
          </button>
        </header>

        <div v-if="periodLabel || formattedDataAsOf" class="report-preview-drawer__context">
          <span v-if="periodLabel"><CalendarDays :size="14" /> {{ periodLabel }}</span>
          <span v-if="formattedDataAsOf">数据截止 {{ formattedDataAsOf }}</span>
          <span class="report-preview-drawer__quality" :class="`is-${quality}`">
            {{ quality === "limited" ? "受限报告" : quality === "complete" ? "完整报告" : "历史兼容" }}
          </span>
          <span v-if="limitations.length" class="report-preview-drawer__limitation">
            {{ limitations.join("；") }}
          </span>
        </div>

        <div v-if="status === 'loading'" class="report-preview-drawer__state" aria-live="polite">
          <span class="report-preview-drawer__spinner" />
          <strong>正在生成正式预览</strong>
          <p>仅从已冻结的报告快照整理版式，不会重新查询业务数据。</p>
        </div>

        <div v-else-if="status === 'failed'" class="report-preview-drawer__state is-error">
          <AlertCircle :size="30" />
          <strong>报告预览未能完成</strong>
          <p>{{ error || "请稍后重试。" }}</p>
          <button type="button" @click="emit('retry')"><RefreshCw :size="15" /> 重新加载</button>
        </div>

        <div v-else-if="status === 'ready' && html" class="report-preview-drawer__document">
          <div class="report-preview-drawer__safe-note">
            <ShieldCheck :size="14" /> 已使用冻结快照生成 · 预览明细最多 20 行
          </div>
          <iframe
            :title="`${reportTitle}预览`"
            :srcdoc="html"
            sandbox=""
            referrerpolicy="no-referrer"
          />
        </div>
      </section>
    </div>
  </Teleport>
</template>

<style scoped>
.report-preview-backdrop {
  position: fixed;
  z-index: 90;
  inset: 0;
  display: flex;
  justify-content: flex-end;
  background: rgba(25, 29, 26, 0.38);
  backdrop-filter: blur(2px);
}

.report-preview-drawer {
  display: grid;
  grid-template-rows: auto auto minmax(0, 1fr);
  width: min(1040px, 88vw);
  height: 100%;
  border-left: 1px solid rgba(var(--c-brand-rgb), 0.18);
  background: var(--c-bg);
  box-shadow: -20px 0 54px rgba(21, 27, 23, 0.16);
}

.report-preview-drawer__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  border-bottom: 1px solid var(--c-border);
  background: var(--c-surface-soft);
  padding: 18px 22px;
}

.report-preview-drawer__title-group,
.report-preview-drawer__context,
.report-preview-drawer__context span,
.report-preview-drawer__safe-note {
  display: flex;
  align-items: center;
}

.report-preview-drawer__title-group {
  gap: 12px;
}

.report-preview-drawer__mark {
  display: grid;
  width: 38px;
  height: 38px;
  place-items: center;
  border-radius: 10px;
  background: var(--c-brand-soft);
  color: var(--c-brand-link);
}

.report-preview-drawer__title-group p,
.report-preview-drawer__title-group h2,
.report-preview-drawer__state p {
  margin: 0;
}

.report-preview-drawer__title-group p {
  color: var(--c-brand-link);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.12em;
}

.report-preview-drawer__title-group h2 {
  margin-top: 2px;
  color: var(--c-text);
  font-size: 19px;
}

.report-preview-drawer__header > button {
  display: grid;
  width: 34px;
  height: 34px;
  place-items: center;
  border: 1px solid var(--c-border-strong);
  border-radius: 9px;
  background: var(--c-surface);
  color: var(--c-text-sub);
}

.report-preview-drawer__context {
  flex-wrap: wrap;
  gap: 8px 18px;
  border-bottom: 1px solid var(--c-border);
  background: var(--c-surface-soft);
  padding: 9px 22px;
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}

.report-preview-drawer__context span {
  gap: 6px;
}

.report-preview-drawer__quality {
  border-radius: 999px;
  background: var(--c-brand-soft);
  padding: 3px 8px;
  color: var(--c-brand-link);
  font-weight: var(--weight-semibold);
}

.report-preview-drawer__quality.is-complete {
  background: var(--c-success-soft);
  color: var(--c-success);
}

.report-preview-drawer__quality.is-limited {
  background: var(--c-warning-soft);
}

.report-preview-drawer__quality.is-limited,
.report-preview-drawer__limitation {
  color: var(--c-warning);
}

.report-preview-drawer__limitation {
  flex-basis: 100%;
}

.report-preview-drawer__state {
  display: grid;
  align-content: center;
  justify-items: center;
  gap: 10px;
  padding: 36px;
  color: var(--c-text);
  text-align: center;
}

.report-preview-drawer__state p {
  max-width: 430px;
  color: var(--c-text-sub);
  line-height: 1.65;
}

.report-preview-drawer__state.is-error {
  color: var(--c-danger);
}

.report-preview-drawer__state button {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid var(--c-border-strong);
  border-radius: 9px;
  background: var(--c-surface);
  padding: 8px 13px;
  color: var(--c-text);
  font-weight: var(--weight-semibold);
}

.report-preview-drawer__spinner {
  width: 28px;
  height: 28px;
  border: 3px solid rgba(var(--c-brand-rgb), 0.18);
  border-top-color: var(--c-brand);
  border-radius: 50%;
  animation: report-preview-spin 0.8s linear infinite;
}

.report-preview-drawer__document {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr);
  min-height: 0;
  padding: 14px;
}

.report-preview-drawer__safe-note {
  gap: 6px;
  border: 1px solid rgba(var(--c-brand-rgb), 0.15);
  border-bottom: 0;
  border-radius: 10px 10px 0 0;
  background: var(--c-success-soft);
  padding: 8px 12px;
  color: var(--c-success);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.report-preview-drawer__document iframe {
  width: 100%;
  height: 100%;
  min-height: 0;
  border: 1px solid rgba(var(--c-brand-rgb), 0.15);
  border-radius: 0 0 10px 10px;
  background: var(--c-surface);
}

@keyframes report-preview-spin {
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 720px) {
  .report-preview-drawer {
    width: 100%;
  }

  .report-preview-drawer__header {
    padding: 14px 16px;
  }

  .report-preview-drawer__context {
    padding-inline: 16px;
  }

  .report-preview-drawer__document {
    padding: 8px;
  }
}
</style>
