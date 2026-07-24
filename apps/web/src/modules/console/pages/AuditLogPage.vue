<script setup lang="ts">
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import MetricCard from "@/modules/console/components/MetricCard.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

type ResultTone = "success" | "danger" | "warning";

interface AuditRow {
  time: string;
  user: string;
  module: string;
  action: string;
  requestId: string;
  result: string;
  tone: ResultTone;
  latency: string;
  level: string;
}

const rows: AuditRow[] = [
  { time: "2025-05-17 14:32:58", user: "admin / 超级管理员", module: "知识库", action: "查询知识库", requestId: "req_01JY4Z8F3V6K2Q9T8E5N", result: "成功", tone: "success", latency: "356 ms", level: "L2-中" },
  { time: "2025-05-17 14:31:42", user: "alice / 知识工程师", module: "文档", action: "上传文档", requestId: "req_01JY4VY7F2J1A856D3QW", result: "成功", tone: "success", latency: "812 ms", level: "L1-低" },
  { time: "2025-05-17 14:30:11", user: "bob / 业务分析师", module: "智能问答", action: "发起对话", requestId: "req_01JY4X7S9H3N6P1M2BZ", result: "成功", tone: "success", latency: "1.24 s", level: "L2-中" },
  { time: "2025-05-17 14:29:05", user: "bob / 业务分析师", module: "知识库", action: "删除文档", requestId: "req_01JY4WQ0R8E5T7U9C1LM", result: "拒绝", tone: "danger", latency: "234 ms", level: "L2-中" },
  { time: "2025-05-17 14:28:33", user: "charlie / 访客", module: "智能问答", action: "发起对话", requestId: "req_01JY4VT2G6M1K9Z3Q2NX", result: "成功", tone: "success", latency: "985 ms", level: "L1-低" },
  { time: "2025-05-17 14:27:19", user: "david / 知识工程师", module: "数据集", action: "查询数据集", requestId: "req_01JY4U1B3PSR8F6J4WHD", result: "成功", tone: "success", latency: "423 ms", level: "L3-高" },
  { time: "2025-05-17 14:26:02", user: "eve / 业务分析师", module: "外部导出", action: "导出数据", requestId: "req_01JY4T0M6C2X9A7S8LPE", result: "错误", tone: "warning", latency: "2.31 s", level: "L3-高" },
  { time: "2025-05-17 14:25:18", user: "admin / 超级管理员", module: "系统设置", action: "更新配置", requestId: "req_01JY4S6H8D4V1Z9N6QXR", result: "成功", tone: "success", latency: "178 ms", level: "L3-高" },
];

const requestMeta = `{
  "method": "POST",
  "path": "/api/v1/knowledge/search",
  "ip": "10.8.0.12",
  "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
  "request_id": "req_01JY4Z8F3V6K2Q9T8E5N",
  "trace_id": "trc_01JY4Z8F3V6K2Q9T8E5N",
  "timestamp": "2025-05-17T06:32:58.123Z"
}`;

const requestBody = `{
  "query": "财务报表合并的会计处理原则",
  "knowledge_base_id": "kb_01JH6K3P9D2M7N6Q1E4",
  "top_k": 10,
  "filters": {
    "doc_type": "policy",
    "language": "zh"
  }
}`;
</script>

<template>
  <div class="audit-page">
    <ConsolePageHeader crumb="工作台" title="审计日志" subtitle="记录关键操作与访问行为，支持按用户、角色、模块和请求 ID 追溯。">
      <template #actions>
        <button class="ghost-btn" type="button">重置</button>
        <button class="primary-btn" type="button">导出筛选结果</button>
      </template>
    </ConsolePageHeader>

    <section class="filter-card">
      <label>时间范围 <input value="2025-05-17 00:00:00  ~  2025-05-17 23:59:59"></label>
      <label>模块 <AppSelect :options="[{ value: 'all', label: '全部' }]" size="small" aria-label="模块" /></label>
      <label>角色 <AppSelect :options="[{ value: 'all', label: '全部' }]" size="small" aria-label="角色" /></label>
      <label>结果 <AppSelect :options="[{ value: 'all', label: '全部' }]" size="small" aria-label="结果" /></label>
      <label>搜索 <input placeholder="搜索 request_id"></label>
    </section>

    <section class="metric-grid">
      <MetricCard icon="scroll" label="今日审计条数" value="1,842" delta="较昨日 +12.34%" tone="success" />
      <MetricCard icon="shield" label="拒绝请求" value="126" delta="6.84%" :delta-up="false" tone="danger" />
      <MetricCard icon="bug" label="错误请求" value="27" delta="1.47%" :delta-up="false" tone="warning" />
      <MetricCard icon="gauge" label="平均响应时间" value="412 ms" delta="较昨日 -8.21%" tone="blue" />
    </section>

    <section class="audit-layout">
      <main class="panel table-panel">
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th><input type="checkbox"></th><th>时间</th><th>用户 / 角色</th><th>模块</th><th>动作</th><th>请求ID</th><th>结果</th><th>延迟</th><th>脱敏级别</th><th>操作</th></tr>
            </thead>
            <tbody>
              <tr v-for="(row, index) in rows" :key="row.requestId" :class="{ selected: index === 0 }">
                <td><input type="checkbox" :checked="index === 0"></td>
                <td>{{ row.time }}</td>
                <td>{{ row.user }}</td>
                <td>{{ row.module }}</td>
                <td>{{ row.action }}</td>
                <td class="mono">{{ row.requestId }}</td>
                <td><StatusBadge :tone="row.tone">{{ row.result }}</StatusBadge></td>
                <td>{{ row.latency }}</td>
                <td>{{ row.level }}</td>
                <td class="link">详情</td>
              </tr>
            </tbody>
          </table>
        </div>
        <footer>共 1,842 条 <span>‹</span><b>1</b><span>2</span><span>3</span><span>4</span><span>5</span><span>...</span><span>185</span><span>›</span><AppSelect :options="[{ value: 10, label: '10 条/页' }]" size="small" fit aria-label="每页条数" /></footer>
      </main>

      <aside class="detail-panel">
        <header>
          <h3>审计事件详情</h3>
          <button type="button">×</button>
        </header>
        <section class="summary">
          <StatusBadge tone="success">成功</StatusBadge>
          <span>→</span>
          <b>2025-05-17 14:32:58</b>
        </section>
        <dl>
          <dt>请求ID</dt><dd class="mono">req_01JY4Z8F3V6K2Q9T8E5N</dd>
          <dt>用户</dt><dd>admin（超级管理员）</dd>
          <dt>模块</dt><dd>知识库</dd>
          <dt>动作</dt><dd>查询知识库</dd>
          <dt>延迟</dt><dd>356 ms</dd>
          <dt>脱敏级别</dt><dd>L2-中</dd>
        </dl>
        <nav><b>请求详情</b><span>响应摘要</span><span>Trace 步骤</span></nav>
        <article>
          <h4>请求元数据 <button type="button">复制</button></h4>
          <pre>{{ requestMeta }}</pre>
        </article>
        <article>
          <h4>请求体（脱敏后） <button type="button">复制</button></h4>
          <pre>{{ requestBody }}</pre>
        </article>
        <article>
          <h4>请求头（脱敏后） <button type="button">复制</button></h4>
          <pre>{
  "Authorization": "Bearer ****",
  "Content-Type": "application/json",
  "X-Request-ID": "req_01JY4Z8F3V6K2Q9T8E5N"
}</pre>
        </article>
      </aside>
    </section>
  </div>
</template>

<style scoped>
.audit-page { display: grid; gap: var(--console-section-gap); }
.filter-card, .panel, .detail-panel {
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
}
.filter-card {
  display: grid;
  grid-template-columns: 2fr repeat(4, 1fr);
  gap: 12px;
  padding: 16px;
}
label { display: grid; gap: 7px; color: var(--console-text-secondary); font-size: 12px; font-weight: 650; }
input, select {
  height: 34px;
  border: 1px solid var(--console-border);
  border-radius: 8px;
  padding: 0 10px;
  background: #fffefa;
}
.ghost-btn, .primary-btn {
  height: 34px;
  border-radius: 8px;
  padding: 0 14px;
  font-weight: 750;
  border: 1px solid var(--console-border);
}
.primary-btn { color: white; background: var(--console-primary); border-color: var(--console-primary); }
.ghost-btn { background: #fffefa; }
.metric-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--console-section-gap); }
.audit-layout { display: grid; grid-template-columns: minmax(0, 1fr) 390px; gap: var(--console-section-gap); align-items: start; }
.panel { padding: 14px; min-width: 0; }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { padding: 13px 12px; border-bottom: 1px solid var(--console-border); white-space: nowrap; text-align: left; }
thead { background: #faf8f2; color: var(--console-text-secondary); }
tr.selected { background: linear-gradient(90deg, var(--console-primary-soft), #fffefa); }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
.link { color: var(--console-primary); font-weight: 750; }
footer { display: flex; align-items: center; gap: 12px; padding: 14px 0 2px; color: var(--console-text-secondary); }
footer b, footer span { display: grid; place-items: center; min-width: 28px; height: 28px; border: 1px solid var(--console-border); border-radius: 7px; }
footer b { color: var(--console-primary); border-color: var(--console-primary); }
.detail-panel {
  padding: 16px;
  position: sticky;
  top: 82px;
}
.detail-panel header { display: flex; justify-content: space-between; align-items: center; }
.detail-panel header button, article button { border: 0; background: transparent; color: var(--console-text-secondary); }
h3, h4 { margin: 0; }
.summary { display: flex; align-items: center; gap: 10px; padding: 12px 0; border-bottom: 1px solid var(--console-border); }
dl { display: grid; grid-template-columns: 84px 1fr; gap: 11px; margin: 14px 0; }
dt { color: var(--console-text-secondary); }
dd { margin: 0; font-weight: 650; }
nav { display: flex; gap: 18px; border-bottom: 1px solid var(--console-border); margin-bottom: 14px; }
nav b, nav span { padding: 10px 0; }
nav b { color: var(--console-primary); border-bottom: 2px solid var(--console-primary); }
nav span { color: var(--console-text-secondary); }
article { margin-top: 12px; }
article h4 { display: flex; justify-content: space-between; font-size: 13px; }
pre {
  max-height: 190px;
  overflow: auto;
  margin: 8px 0 0;
  padding: 12px;
  border: 1px solid var(--console-border);
  border-radius: 8px;
  background: #fbf8f0;
  color: #7b453f;
  font-size: 12px;
  line-height: 1.55;
}
@media (max-width: 1320px) {
  .filter-card, .metric-grid, .audit-layout { grid-template-columns: 1fr; }
  .detail-panel { position: static; }
}
</style>
