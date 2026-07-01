<script setup lang="ts">
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import MetricCard from "@/modules/console/components/MetricCard.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

// Static sample figures — replaced by /api/observability aggregation later.
const metrics = [
  { icon: "route", label: "今日请求", value: "1,284", delta: "8.2%", up: true, tone: "blue" },
  { icon: "gauge", label: "成功率", value: "98.2%", delta: "0.6%", up: true, tone: "success" },
  { icon: "flask", label: "p95 延迟", value: "1.9s", delta: "3.2%", up: false, tone: "purple" },
  { icon: "bug", label: "待处理 Bad Case", value: "132", delta: "12", up: false, tone: "warning" },
  { icon: "shield", label: "权限拒绝", value: "3", delta: "1", up: false, tone: "danger" },
] as const;
</script>

<template>
  <div>
    <ConsolePageHeader crumb="工作台" title="总览">
      <template #actions><StatusBadge tone="info">演示数据</StatusBadge></template>
    </ConsolePageHeader>

    <section class="kpis">
      <MetricCard
        v-for="m in metrics"
        :key="m.label"
        :icon="m.icon"
        :label="m.label"
        :value="m.value"
        :delta="`较昨日 ${m.delta}`"
        :delta-up="m.up"
        :tone="m.tone"
      />
    </section>

    <section class="row-2">
      <article class="panel"><h3>请求趋势</h3><div class="chart-stub">图表接入中（ECharts）</div></article>
      <article class="panel"><h3>Route 分布</h3><div class="chart-stub">图表接入中（ECharts）</div></article>
    </section>

    <section class="row-3">
      <article class="panel">
        <h3>异常 Trace</h3>
        <p class="muted">接入 /api/observability/queries 后展示最近异常请求。</p>
      </article>
      <article class="panel">
        <h3>待处理 Bad Case</h3>
        <p class="muted">接入 /api/observability/badcases 后展示待复核队列。</p>
      </article>
      <article class="panel">
        <h3>知识库健康度</h3>
        <p class="muted">接入 /api/admin/summary 后展示 KB / 索引状态。</p>
      </article>
    </section>
  </div>
</template>

<style scoped>
.kpis {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 12px;
  margin-bottom: var(--console-section-gap);
}
.row-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
  margin-bottom: var(--console-section-gap);
}
.row-3 {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 12px;
}
.panel {
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  padding: 16px 18px;
}
.panel h3 {
  margin: 0 0 12px;
  font-size: 14px;
  font-weight: 600;
  color: var(--console-text-primary);
}
.chart-stub {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 220px;
  border: 1px dashed var(--console-border-strong);
  border-radius: 8px;
  color: var(--console-text-muted);
  font-size: 13px;
}
.muted {
  margin: 0;
  color: var(--console-text-secondary);
  font-size: 13px;
  line-height: 1.7;
}
@media (max-width: 1200px) {
  .kpis {
    grid-template-columns: repeat(2, 1fr);
  }
}
</style>
