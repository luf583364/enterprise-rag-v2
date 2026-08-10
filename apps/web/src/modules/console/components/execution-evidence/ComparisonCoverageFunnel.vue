<script setup lang="ts">
import type {
  ComparisonCoverageResponse,
  ComparisonCoverageStageCode,
} from "@/modules/console/api/types";

defineProps<{ coverage: ComparisonCoverageResponse }>();

const labels: Record<ComparisonCoverageStageCode, { title: string; note: string }> = {
  received: { title: "收到请求", note: "统一终态日志窗口" },
  routed: { title: "完成路由", note: "含继续、澄清与拒绝" },
  authorized: { title: "授权通过", note: "完整或受限授权" },
  executed: { title: "进入执行", note: "实际调用执行能力" },
  retrieved: { title: "发生检索", note: "文档、业务或混合检索" },
  compared: { title: "进入对比", note: "命中 Shadow 能力白名单" },
};
</script>

<template>
  <section class="coverage-card" aria-labelledby="coverage-title">
    <header>
      <div>
        <h3 id="coverage-title">链路覆盖漏斗</h3>
        <p>展示请求为什么进入或没有进入执行链路对比；计数来自真实终态日志与 Comparison Store。</p>
      </div>
      <small>日志窗口 {{ coverage.query_log_window }} 条 · Store 累计 {{ coverage.comparison_records_total }} 条</small>
    </header>
    <ol class="coverage-steps">
      <li v-for="(stage, index) in coverage.stages" :key="stage.code">
        <span class="step-index" aria-hidden="true">{{ index + 1 }}</span>
        <div>
          <span>{{ labels[stage.code].title }}</span>
          <strong>{{ stage.count }}</strong>
          <small>{{ labels[stage.code].note }}</small>
        </div>
      </li>
    </ol>
    <p class="coverage-note">
      只有已授权、已执行且属于 Shadow 白名单的能力才会生成对比记录；澄清、合法拒绝和普通对话不会伪造对比数据。
    </p>
  </section>
</template>

<style scoped>
.coverage-card {
  margin-bottom: var(--console-section-gap);
  padding: 16px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
}
header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 14px;
}
h3,
p {
  margin: 0;
}
header h3 {
  font-size: 15px;
}
header p,
header small,
.coverage-note,
li small {
  color: var(--console-text-secondary);
  font-size: 12px;
}
header p {
  margin-top: 4px;
}
.coverage-steps {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 12px 24px;
  margin: 0;
  padding: 0;
  list-style: none;
}
li {
  position: relative;
  display: flex;
  min-width: 0;
  gap: 10px;
  padding: 12px;
  background: #fbfaf5;
  border: 1px solid var(--console-border);
  border-radius: 9px;
}
li:not(:last-child)::before,
li:not(:last-child)::after {
  position: absolute;
  top: 50%;
  z-index: 2;
  content: "";
  pointer-events: none;
}
li:not(:last-child)::before {
  right: -18px;
  width: 18px;
  height: 3px;
  background: linear-gradient(90deg, rgb(47 109 85 / 42%), var(--console-primary));
  border-radius: 999px;
  transform: translateY(-50%);
}
li:not(:last-child)::after {
  right: -22px;
  width: 10px;
  height: 12px;
  background: var(--console-primary);
  clip-path: polygon(0 0, 100% 50%, 0 100%);
  filter: drop-shadow(0 1px 1px rgb(24 74 57 / 22%));
  transform: translateY(-50%);
}
.step-index {
  display: grid;
  flex: 0 0 24px;
  height: 24px;
  place-items: center;
  color: var(--console-primary);
  background: var(--console-primary-soft);
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
}
li div,
li div > span,
li strong,
li small {
  display: block;
  min-width: 0;
}
li div > span {
  font-size: 12px;
  font-weight: 700;
}
li strong {
  margin: 3px 0;
  font-size: 22px;
  font-variant-numeric: tabular-nums;
}
.coverage-note {
  margin-top: 12px;
}
@media (max-width: 1440px) {
  .coverage-steps {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  li:nth-child(3n)::before,
  li:nth-child(3n)::after {
    display: none;
  }
}
@media (max-width: 900px) {
  header {
    flex-direction: column;
  }
  .coverage-steps {
    grid-template-columns: 1fr;
    row-gap: 28px;
  }
  .coverage-steps li:not(:last-child)::before {
    display: block;
    top: auto;
    right: auto;
    bottom: -20px;
    left: 50%;
    width: 3px;
    height: 20px;
    background: linear-gradient(180deg, rgb(47 109 85 / 42%), var(--console-primary));
    transform: translateX(-50%);
  }
  .coverage-steps li:not(:last-child)::after {
    display: block;
    top: auto;
    right: auto;
    bottom: -24px;
    left: 50%;
    width: 12px;
    height: 10px;
    clip-path: polygon(0 0, 100% 0, 50% 100%);
    transform: translateX(-50%);
  }
}
</style>
