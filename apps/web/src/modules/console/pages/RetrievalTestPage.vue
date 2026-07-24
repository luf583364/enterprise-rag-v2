<script setup lang="ts">
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import MetricCard from "@/modules/console/components/MetricCard.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

const results = [
  { rank: 1, score: "0.873", text: "企业用户可通过我们的官网提交试用申请，试用申请需填写企业基本信息、联系人信息及使用场景。", source: "docs_001", chunk: "af3a...c12d", page: "12", section: "2.1" },
  { rank: 2, score: "0.812", text: "试用申请需满足以下条件：企业完成实名认证，提供有效的企业邮箱，明确试用目标。", source: "docs_001", chunk: "aa91...e33b", page: "12", section: "2.2" },
  { rank: 3, score: "0.781", text: "审核通过后，系统默认开通 14 天试用权益，可申请延长试用周期。", source: "docs_002", chunk: "f71b...a98c", page: "7", section: "3.1" },
  { rank: 4, score: "0.736", text: "试用过程中如需技术支持，可通过工单系统或企业微信联系售后团队。", source: "docs_003", chunk: "1c92...d77a", page: "5", section: "1.4" },
  { rank: 5, score: "0.692", text: "常见问题包含试用相关、权限开通、计费方式与续期说明。", source: "docs_004", chunk: "b38e...9f21", page: "2", section: "Q3" },
];

const metrics = [
  { label: "Recall@5", value: "0.782", delta: "较上次 +0.041", icon: "gauge" },
  { label: "MRR", value: "0.614", delta: "较上次 +0.028", icon: "route" },
  { label: "nDCG@5", value: "0.668", delta: "较上次 +0.033", icon: "layers" },
  { label: "覆盖率", value: "78.2%", delta: "较上次 +4.2%", icon: "shield" },
  { label: "平均耗时", value: "128 ms", delta: "较上次 -12 ms", icon: "bell" },
  { label: "查询数", value: "120", delta: "较上次 +20", icon: "search" },
];

const checks = [
  ["相关性", "命中申请流程、条件、审核时效等关键内容", "通过"],
  ["完整性", "未明确命中“可申请延长”相关说明，需补强覆盖", "部分通过"],
  ["正确性", "内容准确，无冲突信息", "通过"],
  ["综合结论", "命中核心要点，但证据说明的召回不足", "部分通过"],
];
</script>

<template>
  <div class="retrieval-test-page">
    <ConsolePageHeader
      crumb="工作台"
      title="检索测试"
      subtitle="在相同查询下测试不同检索配置，评估召回效果与排序质量，优化检索参数与策略。"
    >
      <template #actions>
        <button class="ghost-btn" type="button">使用指南</button>
      </template>
    </ConsolePageHeader>

    <section class="query-card">
      <label>知识库选择 <AppSelect :options="[{ value: 'prod', label: '企业产品知识库（prod）' }]" aria-label="知识库选择" /></label>
      <label class="wide">查询输入 <input value="如何申请产品试用？需要哪些条件？"></label>
      <label>Top-K <AppSelect :options="[{ value: 10, label: '10' }]" aria-label="Top-K" /></label>
      <label class="switch-field">重排（Rerank）<span class="switch on" /></label>
      <div class="mode">
        <span class="active">向量</span><span>BM25</span><span>混合</span>
      </div>
      <button class="primary-btn" type="button">开始测试</button>
    </section>

    <section class="result-grid">
      <article class="panel results">
        <header>
          <nav><b>检索结果（向量）</b><span>原始结果</span><span>重排结果（Rerank）</span></nav>
          <p>查询向量模型：text-embedding-3-large　检索时间：2025-05-14 14:32:18　耗时：128 ms</p>
        </header>
        <div v-for="item in results" :key="item.rank" class="result-row">
          <b class="rank">{{ item.rank }}</b>
          <div class="score">
            <span>{{ item.score }}</span>
            <i :style="{ width: `${Number(item.score) * 100}%` }" />
          </div>
          <p>{{ item.text }}</p>
          <div class="chips">
            <span>source: {{ item.source }}</span>
            <span>chunk_id: {{ item.chunk }}</span>
            <span>page: {{ item.page }}</span>
            <span>section: {{ item.section }}</span>
          </div>
        </div>
        <footer>显示 Top 5 / 10 条结果 <button type="button">查看全部结果</button></footer>
      </article>

      <article class="panel metrics">
        <header>
          <strong>检索效果指标</strong>
          <AppSelect :options="[{ value: 'qa-trial-2025-05-10', label: 'QA_试用申请（2025-05-10）' }]" size="small" fit aria-label="评测集" />
        </header>
        <div class="metric-mini-grid">
          <MetricCard
            v-for="metric in metrics"
            :key="metric.label"
            :icon="metric.icon"
            :label="metric.label"
            :value="metric.value"
            :delta="metric.delta"
            tone="success"
          />
        </div>
        <section class="chart">
          <div class="legend"><span class="green" /> 当前配置（向量） <span class="blue" /> BM25 <span class="orange" /> 混合</div>
          <svg viewBox="0 0 640 180" role="img" aria-label="排序质量趋势">
            <polyline points="18,30 160,48 300,52 446,64 610,76" class="line green-line" />
            <polyline points="18,62 160,82 300,100 446,112 610,122" class="line blue-line" />
            <polyline points="18,96 160,118 300,134 446,140 610,148" class="line orange-line" />
            <g v-for="x in [18,160,300,446,610]" :key="x"><circle :cx="x" cy="30" r="3" /></g>
          </svg>
        </section>
      </article>
    </section>

    <section class="review-panel panel">
      <article>
        <h3>问题-答案验证</h3>
        <dl>
          <dt>问题</dt><dd>如何申请产品试用？需要哪些条件？</dd>
          <dt>标准答案</dt><dd>通过官网提交试用申请，填写企业基本信息、联系人与试用目标。审核通过后默认 14 天，可申请延长。</dd>
          <dt>评估维度</dt><dd>相关性、完整性、正确性</dd>
          <dt>标注人</dt><dd>admin</dd>
        </dl>
      </article>
      <article>
        <h3>验证结果</h3>
        <div v-for="check in checks" :key="check[0]" class="check-row">
          <span>{{ check[0] }}</span>
          <p>{{ check[1] }}</p>
          <StatusBadge :tone="check[2] === '通过' ? 'success' : 'warning'">{{ check[2] }}</StatusBadge>
        </div>
      </article>
      <article class="suggestions">
        <h3>改进建议</h3>
        <p>增加“试用期限延长”相关问法作为召回用例。</p>
        <p>提升与 FAQ 文档的问题覆盖，并托管相似问法。</p>
        <p>尝试启用 Hybrid 检索以提升长尾问题召回。</p>
        <button class="ghost-btn" type="button">创建为回归用例</button>
      </article>
    </section>
  </div>
</template>

<style scoped>
.retrieval-test-page { display: grid; gap: var(--console-section-gap); }
.query-card,
.panel {
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
}
.query-card {
  display: grid;
  grid-template-columns: 1.35fr 2.6fr 0.7fr 0.8fr 1.15fr auto;
  gap: 14px;
  align-items: end;
  padding: 16px;
}
label { display: grid; gap: 8px; color: var(--console-text-secondary); font-size: 12px; font-weight: 650; }
input, select {
  height: 36px;
  border: 1px solid var(--console-border);
  border-radius: 8px;
  padding: 0 12px;
  background: #fffefa;
  color: var(--console-text-primary);
}
.switch-field { align-content: center; }
.switch { width: 34px; height: 18px; border-radius: 999px; background: #d9d2c1; position: relative; }
.switch::after { content: ""; position: absolute; top: 3px; left: 3px; width: 12px; height: 12px; border-radius: 50%; background: #fff; transition: transform 0.2s; }
.switch.on { background: var(--console-primary); }
.switch.on::after { transform: translateX(16px); }
.mode { display: grid; grid-template-columns: repeat(3, 1fr); height: 36px; border: 1px solid var(--console-border); border-radius: 8px; overflow: hidden; }
.mode span { display: grid; place-items: center; color: var(--console-text-secondary); }
.mode .active { background: var(--console-primary-soft); color: var(--console-primary); font-weight: 750; }
.primary-btn, .ghost-btn {
  height: 36px;
  border: 1px solid var(--console-border);
  border-radius: 8px;
  padding: 0 16px;
  font-weight: 750;
}
.primary-btn { color: white; background: var(--console-primary); border-color: var(--console-primary); }
.ghost-btn { background: #fffefa; color: var(--console-text-primary); }
.result-grid { display: grid; grid-template-columns: minmax(0, 1.25fr) minmax(420px, 0.9fr); gap: var(--console-section-gap); }
.panel { padding: 16px; min-width: 0; }
.results header nav { display: flex; gap: 28px; border-bottom: 1px solid var(--console-border); padding-bottom: 12px; }
.results header span { color: var(--console-text-secondary); }
.results header p { color: var(--console-text-secondary); font-size: 12px; }
.result-row { display: grid; grid-template-columns: 28px 90px minmax(0, 1fr) 170px; gap: 12px; align-items: center; padding: 13px 0; border-bottom: 1px solid var(--console-border); }
.rank { color: #c44134; text-align: center; }
.score span { font-variant-numeric: tabular-nums; }
.score i { display: block; height: 5px; margin-top: 7px; border-radius: 999px; background: var(--console-primary); }
.result-row p { margin: 0; line-height: 1.5; }
.chips { display: flex; flex-wrap: wrap; gap: 5px; justify-content: flex-end; }
.chips span { padding: 4px 7px; border: 1px solid var(--console-border); border-radius: 6px; color: var(--console-text-secondary); font-size: 12px; }
.results footer { display: flex; justify-content: space-between; align-items: center; padding-top: 12px; color: var(--console-text-secondary); }
.results footer button { border: 1px solid var(--console-border); border-radius: 7px; background: #fffefa; padding: 7px 12px; }
.metrics header { display: flex; justify-content: space-between; gap: 12px; align-items: center; }
.metric-mini-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin-top: 14px; }
.chart { margin-top: 16px; border-top: 1px solid var(--console-border); padding-top: 12px; }
.legend { display: flex; justify-content: flex-end; gap: 12px; font-size: 12px; color: var(--console-text-secondary); }
.legend span { width: 8px; height: 8px; border-radius: 50%; margin-top: 4px; }
.green, .green-line { color: var(--console-primary); stroke: var(--console-primary); background: var(--console-primary); }
.blue, .blue-line { color: #6c8eae; stroke: #6c8eae; background: #6c8eae; }
.orange, .orange-line { color: #d89a32; stroke: #d89a32; background: #d89a32; }
svg { width: 100%; height: 190px; }
.line { fill: none; stroke-width: 3; }
.review-panel { display: grid; grid-template-columns: 1fr 1.25fr 0.85fr; gap: 18px; }
h3 { margin: 0 0 12px; font-size: 16px; }
dl { display: grid; grid-template-columns: 76px 1fr; gap: 10px; margin: 0; }
dt { color: var(--console-text-secondary); }
dd { margin: 0; line-height: 1.55; }
.check-row { display: grid; grid-template-columns: 80px 1fr auto; gap: 10px; align-items: center; padding: 10px 0; border-bottom: 1px solid var(--console-border); }
.check-row p, .suggestions p { margin: 0; color: var(--console-text-secondary); line-height: 1.55; }
.suggestions { display: grid; align-content: start; gap: 10px; }
@media (max-width: 1320px) {
  .query-card, .result-grid, .review-panel { grid-template-columns: 1fr; }
  .metric-mini-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
</style>
