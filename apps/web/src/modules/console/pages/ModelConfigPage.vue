<script setup lang="ts">
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import MetricCard from "@/modules/console/components/MetricCard.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

const models = [
  ["gpt-4o", "OpenAI", "生成模型", "v2024-06-20", "128K · temp0.2", "在线", "2026-07-08 10:24"],
  ["claude-3.5-sonnet", "Anthropic", "生成模型", "v20240620", "200K · temp0.2", "在线", "2026-07-08 10:24"],
  ["qwen-max", "通义千问", "生成模型", "v1.7.1", "32K · temp0.3", "在线", "2026-07-08 10:20"],
  ["text-embedding-3-large", "OpenAI", "向量模型", "v3", "3072 dims", "在线", "2026-07-08 10:18"],
  ["bge-m3", "智源研究院", "向量模型", "v1.5", "1024 dims", "在线", "2026-07-08 10:17"],
  ["bge-reranker-v2-m3", "智源研究院", "重排模型", "v1.0", "top_k:100", "在线", "2026-07-08 10:15"],
  ["qwen-reranker", "通义千问", "重排模型", "v1.0", "top_k:100", "降级", "2026-07-08 09:58"],
  ["gpt-4o-mini", "OpenAI", "路由模型", "v2024-06-20", "128K · temp0.1", "在线", "2026-07-08 10:14"],
  ["glm-4-flash", "智谱AI", "问题拆解模型", "v1.1", "128K · temp0.1", "在线", "2026-07-08 10:13"],
  ["deepseek-chat", "深度求索", "生成模型", "v2.1", "32K · temp0.3", "离线", "2026-07-08 09:12"],
];

const strategies = [
  ["文档问答", "基于知识库检索的回答", "gpt-4o → claude-3.5-sonnet → qwen-max", "60"],
  ["数据库问答", "基于数据库/SQL 的问答", "gpt-4o → qwen-max → deepseek-chat", "60"],
  ["智能对话", "通用闲聊与多轮对话", "gpt-4o-mini → qwen-max → claude-3.5-sonnet", "45"],
  ["问题拆解", "将复杂问题拆解为子问题", "glm-4-flash → gpt-4o-mini → qwen-max", "45"],
];
</script>

<template>
  <div class="model-page">
    <ConsolePageHeader
      title="模型配置"
      subtitle="集中管理企业内容各类模型配置、检测与策略，保障模型可用性与统一调用规范。"
    >
      <template #actions>
        <label>环境 <AppSelect :options="[{ value: 'production', label: '生产环境' }]" size="small" fit aria-label="环境" /></label>
        <label>提供方 <AppSelect :options="[{ value: 'all', label: '全部' }]" size="small" fit aria-label="提供方" /></label>
        <label>状态 <AppSelect :options="[{ value: 'all', label: '全部' }]" size="small" fit aria-label="状态" /></label>
        <button class="ghost-btn" type="button">刷新</button>
        <button class="primary-btn" type="button">新配置 +</button>
      </template>
    </ConsolePageHeader>

    <section class="metric-grid">
      <MetricCard icon="dictionary" label="在线模型数" value="18" delta="较昨日 2" tone="success" />
      <MetricCard icon="shield" label="健康检查通过率" value="98.3%" delta="较昨日 1.2%" tone="blue" />
      <MetricCard icon="bell" label="默认生成模型" value="gpt-4o" delta="OpenAI · v2024-06-20" tone="warning" />
      <MetricCard icon="box" label="默认向量模型" value="text-embedding-3-large" delta="OpenAI · v3" tone="purple" />
    </section>

    <section class="main-grid">
      <div class="left-stack">
        <article class="panel model-list">
          <header>
            <strong>模型配置列表 <span>（共 18 项）</span></strong>
            <input placeholder="搜索模型名称/用途/提供方">
          </header>
          <table>
            <thead>
              <tr><th /><th>模型名称</th><th>提供方</th><th>用途</th><th>版本</th><th>参数摘要</th><th>状态</th><th>最近检测</th><th>操作</th></tr>
            </thead>
            <tbody>
              <tr v-for="(model, index) in models" :key="model[0]" :class="{ selected: index === 0 }">
                <td><input type="checkbox" :checked="index === 0"></td>
                <td class="mono">{{ model[0] }}</td>
                <td>{{ model[1] }}</td>
                <td>{{ model[2] }}</td>
                <td>{{ model[3] }}</td>
                <td>{{ model[4] }}</td>
                <td>
                  <StatusBadge :tone="model[5] === '在线' ? 'success' : model[5] === '降级' ? 'warning' : 'danger'">
                    {{ model[5] }}
                  </StatusBadge>
                </td>
                <td>{{ model[6] }}</td>
                <td class="actions">编辑　...</td>
              </tr>
            </tbody>
          </table>
          <footer>共 18 条　20 条/页　‹　1　2　3　4　5　...　›　前往 1 页</footer>
        </article>

        <article class="panel strategy-panel">
          <h3>模型调用策略（路由与映射）</h3>
          <p>定义不同场景下优先使用的模型与降级顺序，系统将按此策略进行模型选择与切换。</p>
          <table>
            <thead><tr><th>场景/任务</th><th>说明</th><th>优先模型（主 → 备）</th><th>自动降级</th><th>超时时间（s）</th><th>操作</th></tr></thead>
            <tbody>
              <tr v-for="row in strategies" :key="row[0]">
                <td>{{ row[0] }}</td>
                <td>{{ row[1] }}</td>
                <td class="mono">{{ row[2] }}</td>
                <td><span class="switch on" /></td>
                <td>{{ row[3] }}</td>
                <td class="actions">编辑　...</td>
              </tr>
            </tbody>
          </table>
        </article>
      </div>

      <aside class="panel detail-panel">
        <header class="detail-head">
          <strong>模型详情 · gpt-4o <StatusBadge tone="success">在线</StatusBadge></strong>
          <button class="ghost-btn" type="button">立即保存</button>
        </header>

        <section>
          <h3>基本信息</h3>
          <div class="form-grid">
            <label>模型名称 <input value="gpt-4o"></label>
            <label>用途 <AppSelect :options="[{ value: 'generation', label: '生成模型' }]" aria-label="用途" /></label>
            <label>提供方 <AppSelect :options="[{ value: 'openai', label: 'OpenAI' }]" aria-label="提供方" /></label>
            <label>版本 <AppSelect :options="[{ value: 'v2024-06-20', label: 'v2024-06-20' }]" aria-label="版本" /></label>
          </div>
          <p>OpenAI 最新旗舰模型，支持文本与多模态输入，128K 上下文。</p>
        </section>

        <section>
          <h3>连接配置</h3>
          <div class="form-grid">
            <label>API Key <input value="sk-***************ay9K"></label>
            <label>温度 (temperature) <input value="0.2"></label>
            <label>Base URL <input value="https://api.openai.com/v1"></label>
            <label>最大输出 Token <input value="4096"></label>
            <label>超时时间 (s) <input value="60"></label>
            <label>Top_P <input value="1.0"></label>
          </div>
        </section>

        <section>
          <h3>降级与容错</h3>
          <div class="form-grid">
            <label>降级模型 <AppSelect :options="[{ value: 'gpt-4o-mini', label: 'gpt-4o-mini' }]" aria-label="降级模型" /></label>
            <label>重试策略 <input value="最多重试 2 次，间隔 1 秒"></label>
          </div>
        </section>

        <section class="test-box">
          <header>
            <h3>连通性测试</h3>
            <button class="ghost-btn" type="button">再次测试</button>
          </header>
          <dl>
            <div><dt>上次检测时间</dt><dd>2026-07-08 10:24:32</dd></div>
            <div><dt>检测结果</dt><dd class="ok">通过（延迟 812 ms）</dd></div>
            <div><dt>测试方法</dt><dd>发送简单对话请求</dd></div>
          </dl>
        </section>
      </aside>
    </section>
  </div>
</template>

<style scoped>
.model-page,
.left-stack {
  display: grid;
  gap: var(--console-section-gap);
}

.model-page :deep(.actions) {
  gap: 12px;
}

.model-page :deep(.actions) label {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  color: var(--console-text-secondary);
  font-size: 13px;
}

.metric-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--console-section-gap);
}

.main-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(420px, 0.85fr);
  gap: var(--console-section-gap);
  align-items: start;
}

.panel {
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  background: var(--console-card-bg);
  box-shadow: var(--console-card-shadow-soft);
  overflow: hidden;
}

.model-list header,
.detail-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: 52px;
  padding: 0 16px;
  border-bottom: 1px solid var(--console-border);
}

.model-list header span {
  color: var(--console-text-muted);
  font-weight: 500;
}

input,
select,
button {
  height: 34px;
  border: 1px solid var(--console-border-strong);
  border-radius: 8px;
  background: #fff;
  color: var(--console-text-primary);
  padding: 0 10px;
  font: inherit;
}

.model-list header input {
  width: 330px;
}

.primary-btn {
  border: 0;
  background: var(--console-primary);
  color: #fff;
  font-weight: 750;
}

.ghost-btn {
  color: var(--console-text-secondary);
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

th,
td {
  border-bottom: 1px solid var(--console-border);
  padding: 10px 12px;
  text-align: left;
  white-space: nowrap;
}

th {
  color: var(--console-text-secondary);
  background: #fbfaf5;
}

tbody tr:hover,
tbody tr.selected {
  background: #f1f7f4;
}

.mono {
  font-family: "Cascadia Mono", Consolas, monospace;
}

.actions {
  color: var(--console-primary);
  font-weight: 650;
}

footer {
  min-height: 44px;
  color: var(--console-text-secondary);
  padding: 12px 16px;
  text-align: right;
}

.strategy-panel {
  padding: 18px;
}

h3 {
  margin: 0 0 10px;
  color: var(--console-text-primary);
  font-size: 16px;
}

.strategy-panel p,
.detail-panel p {
  margin: 0 0 14px;
  color: var(--console-text-secondary);
  line-height: 1.7;
}

.switch {
  display: inline-block;
  width: 34px;
  height: 18px;
  border-radius: 999px;
  background: var(--console-border-strong);
}

.switch.on {
  background: var(--console-primary);
  box-shadow: inset 18px 0 0 #fff, inset 0 0 0 2px var(--console-primary);
}

.detail-panel {
  padding-bottom: 18px;
}

.detail-panel section {
  padding: 18px;
}

.detail-panel section + section {
  border-top: 1px solid var(--console-border);
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px 16px;
}

.form-grid label {
  display: grid;
  gap: 7px;
  color: var(--console-text-secondary);
  font-size: 12px;
}

.test-box header {
  display: flex;
  justify-content: space-between;
  gap: 12px;
}

.test-box dl {
  display: grid;
  gap: 12px;
  margin: 14px 0 0;
}

.test-box div {
  display: grid;
  grid-template-columns: 120px minmax(0, 1fr);
}

dt {
  color: var(--console-text-secondary);
}

dd {
  margin: 0;
}

.ok {
  color: var(--console-success);
  font-weight: 750;
}

@media (max-width: 1400px) {
  .main-grid,
  .metric-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
