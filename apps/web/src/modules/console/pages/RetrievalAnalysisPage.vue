<script setup lang="ts">
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import MetricCard from "@/modules/console/components/MetricCard.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

// SKELETON — regions per docs/decisions/console_frontend_plan.md.
// Codex fills: filters+generate, compare/scatter/funnel charts, cluster, failures.
const kpis = [
  { icon: "gauge", label: "Recall@5", value: "0.742", tone: "blue" },
  { icon: "gauge", label: "Recall@10", value: "0.824", tone: "success" },
  { icon: "flask", label: "MRR", value: "0.612", tone: "purple" },
  { icon: "route", label: "nDCG@10", value: "0.703", tone: "warning" },
  { icon: "shield", label: "Citation Correctness", value: "0.876", tone: "success" },
  { icon: "box", label: "平均延迟 (ms)", value: "162", tone: "blue" },
] as const;
</script>

<template>
  <div>
    <ConsolePageHeader crumb="分析与优化" title="检索效果分析">
      <template #actions>
        <StatusBadge tone="info">演示数据</StatusBadge>
        <button type="button" class="primary">生成分析</button>
      </template>
    </ConsolePageHeader>

    <section class="panel filters">
      数据集 / 知识库 / 索引版本 / 检索策略 / Reranker / 模型 / 时间范围 / Query Cluster — 筛选器（Codex 实现，改动不自动请求）
    </section>

    <section class="kpis">
      <MetricCard
        v-for="k in kpis"
        :key="k.label"
        :icon="k.icon"
        :label="k.label"
        :value="k.value"
        :tone="k.tone"
      />
    </section>

    <div class="grid-mid">
      <section class="panel"><h3>不同配置检索效果对比</h3><div class="stub">柱状 Recall + 折线延迟 — Codex</div></section>
      <section class="panel"><h3>准确率 - 延迟权衡</h3><div class="stub">散点图（可点击→配置详情抽屉）— Codex</div></section>
      <section class="panel"><h3>Top 配置排行 / Query Cluster</h3><div class="stub">排行榜 + 聚类失败率 — Codex</div></section>
    </div>

    <div class="grid-bottom">
      <section class="panel"><h3>检索质量漏斗</h3><div class="stub">Query→TopK→Rerank→Cited→Correct 各环节流失 — Codex</div></section>
      <section class="panel"><h3>代表性失败案例</h3><div class="stub">失败案例表 + 查看证据抽屉 — Codex</div></section>
    </div>
  </div>
</template>

<style scoped>
.filters {
  padding: 14px 18px;
  color: var(--console-text-secondary);
  font-size: 13px;
  margin-bottom: var(--console-section-gap);
}
.kpis {
  display: grid;
  grid-template-columns: repeat(6, 1fr);
  gap: 12px;
  margin-bottom: var(--console-section-gap);
}
.grid-mid {
  display: grid;
  grid-template-columns: 1fr 1fr 1fr;
  gap: 12px;
  margin-bottom: var(--console-section-gap);
}
.grid-bottom {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}
.panel {
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  padding: 16px 18px;
}
.panel h3 {
  margin: 0 0 10px;
  font-size: 14px;
  font-weight: 600;
}
.stub {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 200px;
  border: 1px dashed var(--console-border-strong);
  border-radius: 8px;
  color: var(--console-text-muted);
  font-size: 12px;
  text-align: center;
  padding: 12px;
}
.primary {
  height: 34px;
  padding: 0 16px;
  border: 0;
  border-radius: 8px;
  background: var(--console-primary);
  color: #fff;
  font-size: 13px;
}
@media (max-width: 1280px) {
  .kpis {
    grid-template-columns: repeat(3, 1fr);
  }
  .grid-mid {
    grid-template-columns: 1fr;
  }
}
</style>
