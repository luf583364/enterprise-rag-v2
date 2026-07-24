<script setup lang="ts">
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";

interface FeatureToggle {
  name: string;
  enabled: boolean;
}

const featureGroups: FeatureToggle[] = [
  { name: "知识库问答", enabled: true },
  { name: "智能对话", enabled: true },
  { name: "多轮对话", enabled: true },
  { name: "文件上传解析", enabled: true },
  { name: "联网搜索增强", enabled: false },
  { name: "用户反馈收集", enabled: true },
  { name: "实验功能（Beta）", enabled: false },
  { name: "自动摘要", enabled: true },
];
</script>

<template>
  <div class="settings-page">
    <ConsolePageHeader
      crumb="工作台"
      title="系统设置"
      subtitle="配置平台基础参数、模型与检索策略、安全与存储选项，以及功能开关。"
    >
      <template #actions>
        <span class="saved">上次保存：2025-06-01 14:32:18</span>
        <button class="primary-btn" type="button">保存设置</button>
      </template>
    </ConsolePageHeader>

    <section class="top-grid">
      <article class="panel basic">
        <h3>基础设置</h3>
        <p>配置平台的基本运行环境与日志级别。</p>
        <div class="form-grid">
          <label>环境 <AppSelect :options="[{ value: 'production', label: '生产环境' }]" aria-label="环境" /></label>
          <label>时区 <AppSelect :options="[{ value: 'Asia/Shanghai', label: '(GMT+08:00) Asia/Shanghai' }]" aria-label="时区" /></label>
          <label>日志级别 <AppSelect :options="[{ value: 'info', label: 'INFO' }]" aria-label="日志级别" /><small>建议生产环境使用 INFO 级别。</small></label>
        </div>
      </article>

      <aside class="panel health">
        <h3>系统健康 <span>● 运行正常</span></h3>
        <dl>
          <dt>版本</dt><dd>v1.6.3</dd>
          <dt>启动时间</dt><dd>2025-06-01 10:15:22</dd>
          <dt>运行时长</dt><dd>4天 04:16:30</dd>
        </dl>
        <div class="bar"><span>CPU 使用率</span><i><b style="width: 23%" /></i><em>23%</em></div>
        <div class="bar"><span>内存使用率</span><i><b style="width: 46%" /></i><em>46%</em></div>
        <div class="bar"><span>磁盘使用率</span><i><b style="width: 31%" /></i><em>31%</em></div>
        <button class="ghost-btn" type="button">查看健康详情 ›</button>
      </aside>
    </section>

    <section class="two-col">
      <article class="panel">
        <h3>模型配置</h3>
        <p>配置大语言模型及相关参数，影响生成与理解能力。</p>
        <div class="form-grid two">
          <label>主模型 <AppSelect :options="[{ value: 'gpt-4o', label: 'gpt-4o' }]" aria-label="主模型" /></label>
          <label>超时时间（秒）<input value="60"></label>
          <label>重排模型 <AppSelect :options="[{ value: 'bge-reranker-large', label: 'bge-reranker-large' }]" aria-label="重排模型" /></label>
          <label>重试次数 <input value="2"></label>
          <label>Embedding 模型 <AppSelect :options="[{ value: 'text-embedding-3-large', label: 'text-embedding-3-large' }]" aria-label="Embedding 模型" /></label>
        </div>
      </article>

      <article class="panel">
        <h3>检索配置</h3>
        <p>配置检索策略与参数，影响召回效果。</p>
        <div class="form-grid two">
          <label>Top-K <input value="5"><small>最终返回的结果数量</small></label>
          <label class="switch-line">是否启用混合检索 <span class="switch on" /></label>
          <label>Chunk 大小 <input value="512"><small>文档切片大小（tokens）</small></label>
          <label>相似度阈值 <input value="0.35"><small>低于该阈值的结果将被过滤</small></label>
        </div>
      </article>
    </section>

    <section class="two-col">
      <article class="panel">
        <h3>安全设置</h3>
        <div class="form-grid two">
          <label>API Key <span class="key-input"><input value="sk-****************edc1"><button type="button">重置</button></span></label>
          <label>脱敏策略 <AppSelect :options="[{ value: 'standard', label: '标准脱敏' }]" aria-label="脱敏策略" /><small>对敏感信息进行脱敏处理与展示</small></label>
          <label class="switch-line">审计日志开关 <span class="switch on" /><small>记录用户操作与系统事件</small></label>
        </div>
      </article>

      <article class="panel">
        <h3>存储与路径</h3>
        <p>配置数据库路径与文件路径。</p>
        <div class="form-grid two">
          <label>数据库路径 <span class="path-input"><input value="/data/ai_platform/data.db"><button type="button">📁</button></span></label>
          <label>导出目录 <span class="path-input"><input value="/data/ai_platform/exports"><button type="button">📁</button></span></label>
          <label>日志目录 <span class="path-input"><input value="/data/ai_platform/logs"><button type="button">📁</button></span></label>
        </div>
      </article>
    </section>

    <section class="panel features">
      <h3>功能开关</h3>
      <p>控制平台功能模块的启用状态。</p>
      <div class="feature-grid">
        <label v-for="feature in featureGroups" :key="feature.name" class="feature-item">
          <span>{{ feature.name }}</span>
          <span class="switch" :class="{ on: feature.enabled }" />
        </label>
      </div>
      <footer><button class="primary-btn" type="button">保存设置</button><button class="ghost-btn" type="button">重置</button><span>提示：修改设置后请点击保存，部分设置可能需要重启服务后生效。</span></footer>
    </section>
  </div>
</template>

<style scoped>
.settings-page { display: grid; gap: var(--console-section-gap); }
.top-grid { display: grid; grid-template-columns: minmax(0, 1fr) 360px; gap: var(--console-section-gap); }
.two-col { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--console-section-gap); }
.panel {
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
  padding: 18px;
  min-width: 0;
}
h3 { margin: 0; font-size: 17px; }
p, small, .saved { color: var(--console-text-secondary); }
p { margin: 7px 0 16px; }
.form-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 18px 28px; }
.form-grid.two { grid-template-columns: repeat(2, minmax(0, 1fr)); }
label { display: grid; gap: 8px; color: var(--console-text-primary); font-weight: 650; }
input, select {
  height: 36px;
  border: 1px solid var(--console-border);
  border-radius: 8px;
  padding: 0 11px;
  background: #fffefa;
  color: var(--console-text-primary);
}
.primary-btn, .ghost-btn, .key-input button, .path-input button {
  height: 34px;
  border-radius: 8px;
  padding: 0 14px;
  border: 1px solid var(--console-border);
  font-weight: 750;
}
.primary-btn { color: #fff; background: var(--console-primary); border-color: var(--console-primary); }
.ghost-btn, .key-input button, .path-input button { background: #fffefa; color: var(--console-text-primary); }
.health h3 { display: flex; justify-content: space-between; align-items: center; }
.health h3 span { color: var(--console-success); font-size: 13px; }
dl { display: grid; grid-template-columns: 92px 1fr; gap: 10px; margin: 16px 0; }
dt { color: var(--console-text-secondary); }
dd { margin: 0; font-weight: 650; }
.bar { display: grid; grid-template-columns: 96px 1fr 42px; gap: 10px; align-items: center; margin: 10px 0; color: var(--console-text-secondary); }
.bar i { height: 7px; border-radius: 999px; background: var(--console-neutral-soft); overflow: hidden; }
.bar b { display: block; height: 100%; border-radius: inherit; background: var(--console-primary); }
.switch-line { grid-template-columns: 1fr auto; align-items: center; }
.switch-line small { grid-column: 1 / -1; }
.switch {
  width: 34px;
  height: 18px;
  border-radius: 999px;
  background: #d9d2c1;
  position: relative;
}
.switch::after {
  content: "";
  position: absolute;
  top: 3px;
  left: 3px;
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: #fff;
  transition: transform 0.2s;
}
.switch.on { background: var(--console-primary); }
.switch.on::after { transform: translateX(16px); }
.key-input, .path-input { display: grid; grid-template-columns: 1fr auto; gap: 8px; }
.feature-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px 36px; margin-top: 14px; }
.feature-item { display: flex; flex-direction: row; justify-content: space-between; align-items: center; padding: 4px 0; }
.features footer { display: flex; align-items: center; gap: 12px; margin-top: 18px; padding-top: 16px; border-top: 1px solid var(--console-border); }
.features footer span { color: var(--console-text-secondary); }
@media (max-width: 1320px) {
  .top-grid, .two-col, .form-grid, .form-grid.two, .feature-grid { grid-template-columns: 1fr; }
}
</style>
