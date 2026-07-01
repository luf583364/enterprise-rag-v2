<script setup lang="ts">
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

// SKELETON — layout/regions per docs/decisions/console_frontend_plan.md.
// Codex fills: config groups, experiment list, detail, metric compare, failures.
</script>

<template>
  <div>
    <ConsolePageHeader crumb="分析与优化" title="模型参数实验">
      <template #actions><StatusBadge tone="info">演示数据</StatusBadge></template>
    </ConsolePageHeader>

    <div class="grid">
      <section class="panel col-config">
        <h3>实验配置</h3>
        <p class="hint">数据与基线 / Router / Retrieval / Reranker / Generation（分组折叠）</p>
        <div class="stub">配置表单 — Codex 实现</div>
        <div class="actions">
          <button type="button" class="ghost">保存草稿配置</button>
          <button type="button" class="primary">运行实验</button>
        </div>
      </section>

      <section class="panel col-list">
        <h3>实验列表</h3>
        <div class="stub tall">Experiment 列表（ID / Dataset / 模型 / 配置摘要 / 状态 / 结果）— Codex 实现</div>
      </section>

      <section class="panel col-detail">
        <h3>实验详情</h3>
        <div class="stub tall">选中实验的状态 / config hash / commit / 对比选择 — Codex 实现</div>
      </section>
    </div>

    <div class="grid-bottom">
      <section class="panel">
        <h3>指标对比</h3>
        <div class="stub">Route Acc / Recall@5·10 / MRR / nDCG / Citation / Unsupported / P95 — Codex 实现</div>
      </section>
      <section class="panel">
        <h3>关键指标趋势</h3>
        <div class="stub">趋势图（ECharts）— Codex 实现</div>
      </section>
      <section class="panel">
        <h3>失败样本 (Top 5)</h3>
        <div class="stub">失败样本表 + 查看证据抽屉 — Codex 实现</div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.grid {
  display: grid;
  grid-template-columns: 25% 48% 1fr;
  gap: 12px;
  margin-bottom: var(--console-section-gap);
}
.grid-bottom {
  display: grid;
  grid-template-columns: 1fr 1fr 1fr;
  gap: 12px;
}
.panel {
  display: flex;
  flex-direction: column;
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
.hint {
  margin: 0 0 10px;
  color: var(--console-text-secondary);
  font-size: 12px;
}
.stub {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 120px;
  border: 1px dashed var(--console-border-strong);
  border-radius: 8px;
  color: var(--console-text-muted);
  font-size: 12px;
  text-align: center;
  padding: 12px;
}
.stub.tall {
  min-height: 280px;
}
.actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 12px;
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
.ghost {
  height: 34px;
  padding: 0 14px;
  border: 1px solid var(--console-border-strong);
  border-radius: 8px;
  background: #fff;
  color: var(--console-text-secondary);
  font-size: 13px;
}
</style>
