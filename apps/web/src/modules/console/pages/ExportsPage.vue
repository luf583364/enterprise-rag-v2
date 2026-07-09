<script setup lang="ts">
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import MetricCard from "@/modules/console/components/MetricCard.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

const tasks = [
  { id: "EXP-20250521-0001", dataset: "财务报表数据集", format: "CSV", target: "s3://exports/finance/2025-05-21/", owner: "admin", time: "2025-05-21 10:23:45", progress: 68, status: "进行中" },
  { id: "EXP-20250521-0002", dataset: "人力资源数据集", format: "JSONL", target: "s3://exports/hr/2025-05-20/", owner: "admin", time: "2025-05-20 18:41:12", progress: 100, status: "已完成" },
  { id: "EXP-20250520-0005", dataset: "销售合同数据集", format: "XLSX", target: "oss://exports/sales/2025-05-20/", owner: "zhangsan", time: "2025-05-20 15:32:08", progress: 100, status: "已完成" },
  { id: "EXP-20250520-0004", dataset: "客户信息数据集", format: "CSV", target: "s3://exports/customer/2025-05-20/", owner: "lisi", time: "2025-05-20 11:05:27", progress: 100, status: "失败" },
  { id: "EXP-20250519-0003", dataset: "产品文档数据集", format: "JSONL", target: "s3://exports/product/2025-05-19/", owner: "admin", time: "2025-05-19 21:17:09", progress: 100, status: "已完成" },
  { id: "EXP-20250519-0001", dataset: "项目管理数据集", format: "CSV", target: "oss://exports/pm/2025-05-19/", owner: "wangwu", time: "2025-05-19 09:48:56", progress: 100, status: "已完成" },
];
</script>

<template>
  <div class="exports-page">
    <ConsolePageHeader crumb="工作台" title="外部导出" subtitle="按合规策略导出评测、训练与业务数据，支持脱敏、审计与下载追踪。" />

    <section class="metric-grid">
      <MetricCard icon="file" label="导出任务总数" value="128" delta="较昨日 +12" tone="blue" />
      <MetricCard icon="bell" label="进行中" value="3" delta="较昨日 -1" tone="purple" />
      <MetricCard icon="shield" label="已完成" value="112" delta="较昨日 +10" tone="success" />
      <MetricCard icon="bug" label="失败数" value="13" delta="较昨日 +2" :delta-up="false" tone="danger" />
    </section>

    <section class="top-grid">
      <article class="panel create-card">
        <h3>创建导出任务</h3>
        <div class="form-grid">
          <label>数据来源 <select><option>请选择数据集</option></select></label>
          <label>导出格式
            <span class="segmented"><button class="active" type="button">CSV</button><button type="button">JSONL</button><button type="button">XLSX</button></span>
          </label>
          <label>包含字段 <span class="field-pick"><input placeholder="选择要导出的字段"><button type="button">预览字段</button></span></label>
          <label>时间范围 <span class="field-pick"><input placeholder="开始日期"><input placeholder="结束日期"></span></label>
          <label>脱敏级别 <select><option>中度脱敏（推荐）</option></select></label>
          <label>过滤条件（可选）<input placeholder="添加过滤条件，如：doc_type = '报告'"></label>
        </div>
        <footer>
          <button class="plain" type="button">⌄ 高级选项</button>
          <button class="primary-btn" type="button">创建导出任务 ›</button>
        </footer>
      </article>

      <aside class="panel rules">
        <h3>合规说明 / 导出规则</h3>
        <section><b>最小必要原则</b><p>仅导出业务必需的数据，默认不包含向量、嵌入、索引等内部数据。</p></section>
        <section><b>脱敏与权限控制</b><p>导出前进行字段级脱敏处理，并校验数据访问权限。</p></section>
        <section><b>审计可追溯</b><p>导出行为记录审计日志，包含导出内容、操作人、时间与目标。</p></section>
        <section><b>使用限制</b><p>导出文件仅限授权用途，禁止二次分发用于模型训练等场景。</p></section>
        <button class="ghost-btn" type="button">查看详细文档 ↗</button>
      </aside>
    </section>

    <section class="panel table-panel">
      <header>
        <h3>导出任务列表</h3>
        <div><select><option>全部状态</option></select><button type="button">刷新</button><button type="button">导出记录</button></div>
      </header>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>任务ID</th><th>数据集</th><th>导出格式</th><th>目标对象</th><th>创建人</th><th>创建时间</th><th>进度</th><th>状态</th><th>下载</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="task in tasks" :key="task.id">
              <td class="mono">{{ task.id }}</td>
              <td>{{ task.dataset }}</td>
              <td>{{ task.format }}</td>
              <td class="target">{{ task.target }}</td>
              <td>{{ task.owner }}</td>
              <td>{{ task.time }}</td>
              <td><span class="progress"><i :style="{ width: `${task.progress}%` }" /></span> {{ task.progress }}%</td>
              <td>
                <StatusBadge :tone="task.status === '已完成' ? 'success' : task.status === '失败' ? 'danger' : 'info'">
                  {{ task.status }}
                </StatusBadge>
              </td>
              <td class="link">{{ task.status === "已完成" ? "下载" : "—" }}</td>
              <td class="link">{{ task.status === "失败" ? "重试" : task.status === "进行中" ? "取消" : "详情" }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <footer>共 128 条 <span>‹</span><b>1</b><span>2</span><span>3</span><span>4</span><span>5</span><span>...</span><span>13</span><span>›</span><select><option>10 条/页</option></select></footer>
    </section>
  </div>
</template>

<style scoped>
.exports-page { display: grid; gap: var(--console-section-gap); }
.metric-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--console-section-gap); }
.top-grid { display: grid; grid-template-columns: minmax(0, 1fr) 330px; gap: var(--console-section-gap); align-items: start; }
.panel {
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
  padding: 16px;
  min-width: 0;
}
h3 { margin: 0 0 14px; font-size: 17px; }
.form-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 18px 22px; }
label { display: grid; gap: 8px; color: var(--console-text-secondary); font-size: 12px; font-weight: 650; }
input, select {
  height: 36px;
  border: 1px solid var(--console-border);
  border-radius: 8px;
  padding: 0 11px;
  background: #fffefa;
}
.segmented, .field-pick { display: grid; grid-auto-flow: column; grid-auto-columns: 1fr; gap: 0; }
.segmented button, .field-pick button {
  height: 36px;
  border: 1px solid var(--console-border);
  background: #fffefa;
  font-weight: 700;
}
.segmented .active { border-color: var(--console-primary); color: var(--console-primary); box-shadow: inset 0 0 0 1px var(--console-primary); }
.create-card footer { display: flex; justify-content: space-between; align-items: center; margin-top: 22px; padding-top: 16px; border-top: 1px solid var(--console-border); }
.plain { border: 0; background: transparent; color: var(--console-text-primary); }
.primary-btn, .ghost-btn, .table-panel button {
  height: 36px;
  border-radius: 8px;
  padding: 0 14px;
  border: 1px solid var(--console-border);
  font-weight: 750;
}
.primary-btn { color: white; background: var(--console-primary); border-color: var(--console-primary); }
.ghost-btn, .table-panel button { background: #fffefa; color: var(--console-text-primary); }
.rules section { padding: 12px 0; border-bottom: 1px solid var(--console-border); }
.rules p { margin: 5px 0 0; color: var(--console-text-secondary); line-height: 1.55; }
.table-panel header { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
.table-panel header div { display: flex; gap: 8px; }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { padding: 13px 12px; border-bottom: 1px solid var(--console-border); text-align: left; white-space: nowrap; }
thead { background: #faf8f2; color: var(--console-text-secondary); }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
.target { max-width: 260px; overflow: hidden; text-overflow: ellipsis; }
.progress { display: inline-block; width: 76px; height: 6px; margin-right: 8px; border-radius: 999px; background: var(--console-neutral-soft); vertical-align: middle; overflow: hidden; }
.progress i { display: block; height: 100%; border-radius: inherit; background: var(--console-primary); }
.link { color: var(--console-primary); font-weight: 750; }
.table-panel footer { display: flex; align-items: center; gap: 12px; padding-top: 14px; color: var(--console-text-secondary); }
.table-panel footer b, .table-panel footer span { display: grid; place-items: center; min-width: 28px; height: 28px; border: 1px solid var(--console-border); border-radius: 7px; }
.table-panel footer b { color: var(--console-primary); border-color: var(--console-primary); }
@media (max-width: 1320px) {
  .metric-grid, .top-grid, .form-grid { grid-template-columns: 1fr; }
}
</style>
