<script setup lang="ts">
import { computed, ref } from "vue";
import type { EChartsCoreOption } from "echarts/core";

import ChartPanel from "@/modules/console/components/ChartPanel.vue";
import ConsoleIcon from "@/modules/console/components/ConsoleIcon.vue";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

// 展示用静态数据（未接后端）。
type ParseStatus = "解析成功" | "解析中" | "解析失败" | "待解析";

interface DocRow {
  name: string;
  kb: string;
  version: string;
  type: string;
  chunks: number;
  status: ParseStatus;
  indexed: string;
  owner: string;
}

const rows: DocRow[] = [
  { name: "产品使用手册（2024）.pdf", kb: "产品知识库", version: "v3", type: "PDF", chunks: 12345, status: "解析成功", indexed: "2024-05-28 14:32", owner: "张三" },
  { name: "企业差旅报销政策.docx", kb: "制度知识库", version: "v2", type: "DOCX", chunks: 8765, status: "解析成功", indexed: "2024-05-27 10:15", owner: "李四" },
  { name: "API 接口文档（v2.1）.md", kb: "技术文档库", version: "v5", type: "Markdown", chunks: 15210, status: "解析成功", indexed: "2024-05-26 18:42", owner: "王五" },
  { name: "安全合规要求说明.pdf", kb: "合规知识库", version: "v1", type: "PDF", chunks: 4321, status: "解析中", indexed: "2024-05-28 09:11", owner: "赵六" },
  { name: "年度财务报告（2023）.pdf", kb: "财务知识库", version: "v2", type: "PDF", chunks: 9876, status: "解析失败", indexed: "2024-05-27 16:05", owner: "孙七" },
  { name: "员工入职指引.pptx", kb: "HR 知识库", version: "v1", type: "PPTX", chunks: 3210, status: "待解析", indexed: "—", owner: "周八" },
  { name: "供应商管理流程.xlsx", kb: "运营知识库", version: "v4", type: "XLSX", chunks: 6543, status: "解析成功", indexed: "2024-05-25 11:22", owner: "吴九" },
  { name: "数据安全分级指南.pdf", kb: "安全知识库", version: "v2", type: "PDF", chunks: 5678, status: "解析成功", indexed: "2024-05-24 15:33", owner: "郑十" },
];

const selectedName = ref(rows[0].name);
const selected = computed(() => rows.find((row) => row.name === selectedName.value) ?? rows[0]);

const versions = [
  { version: "v3", note: "更新第 4 章：高级功能与配置说明，补充常见问题 Q&A。", created: "2024-05-28 14:25", diff: "新增 2,134 字，修改 12 处，删除 3 段", status: "已发布", owner: "张三" },
  { version: "v2", note: "更新第 2 章：安装与部署流程，修正截图与描述。", created: "2024-05-20 10:18", diff: "新增 856 字，修改 8 处", status: "已发布", owner: "李四" },
  { version: "v1", note: "初始版本：产品功能与使用说明。", created: "2024-04-15 16:05", diff: "—", status: "草稿", owner: "张三" },
];

const parseOption = computed<EChartsCoreOption>(() => ({
  color: ["#2f8f6b", "#5f7e9a", "#c85c4a", "#9c978d"],
  tooltip: { trigger: "item", formatter: "{b}：{c} ({d}%)" },
  legend: { show: false },
  series: [
    {
      type: "pie",
      radius: ["58%", "82%"],
      center: ["50%", "50%"],
      itemStyle: { borderColor: "#fff", borderWidth: 2 },
      label: { show: false },
      data: [
        { name: "解析成功", value: 98 },
        { name: "解析中", value: 8 },
        { name: "解析失败", value: 6 },
        { name: "待解析", value: 16 },
      ],
    },
  ],
}));

const parseLegend = [
  { label: "解析成功", value: "98 (76.6%)", tone: "success" },
  { label: "解析中", value: "8 (6.3%)", tone: "info" },
  { label: "解析失败", value: "6 (4.7%)", tone: "danger" },
  { label: "待解析", value: "16 (12.5%)", tone: "neutral" },
];

function statusTone(status: ParseStatus | string): "success" | "info" | "danger" | "neutral" {
  if (status === "解析成功" || status === "已发布") return "success";
  if (status === "解析中") return "info";
  if (status === "解析失败") return "danger";
  return "neutral";
}
</script>

<template>
  <div>
    <ConsolePageHeader crumb="工作台" title="文档与版本">
      <template #actions>
        <button type="button" class="ghost"><ConsoleIcon name="layers" :size="15" /> 批量重建</button>
        <button type="button" class="ghost"><ConsoleIcon name="upload" :size="15" /> 上传文档</button>
        <button type="button" class="primary"><ConsoleIcon name="file" :size="15" /> 新建版本 ▾</button>
      </template>
    </ConsolePageHeader>

    <div class="main-grid">
      <aside class="left-col">
        <section class="panel">
          <div class="ov-head"><h3>文档总览</h3><ConsoleIcon name="help" :size="14" /></div>
          <div class="ov-stats">
            <div><span>文档总数</span><b>128</b><small class="up">较昨日 +6</small></div>
            <div><span>活跃版本</span><b>96</b><small>占比 75.0%</small></div>
          </div>
          <div class="ov-rebuild">
            <span>待重建</span>
            <b class="danger">12</b>
            <small class="down">较昨日 -2</small>
          </div>
          <div class="ov-parse">
            <span class="ov-label">解析状态分布</span>
            <div class="parse-row">
              <ChartPanel title="" :option="parseOption" :height="120" class="bare parse-chart" />
              <ul class="parse-legend">
                <li v-for="item in parseLegend" :key="item.label">
                  <span class="dot" :class="item.tone" />{{ item.label }}
                  <b>{{ item.value }}</b>
                </li>
              </ul>
            </div>
          </div>
        </section>

        <section class="panel quick">
          <h4>快捷入口</h4>
          <button type="button"><ConsoleIcon name="book" :size="15" /> 前往知识库</button>
          <button type="button"><ConsoleIcon name="box" :size="15" /> 索引版本管理</button>
          <button type="button"><ConsoleIcon name="gauge" :size="15" /> 检索效果分析</button>
        </section>
      </aside>

      <section class="right-col">
        <div class="filters">
          <div class="search"><ConsoleIcon name="search" :size="15" /><input placeholder="搜索文档名称"></div>
          <div class="labeled"><span>知识库</span><AppSelect :options="[{ value: 'all', label: '全部' }]" size="small" aria-label="知识库" /></div>
          <div class="labeled"><span>文件类型</span><AppSelect :options="[{ value: 'all', label: '全部' }]" size="small" aria-label="文件类型" /></div>
          <div class="labeled"><span>解析状态</span><AppSelect :options="[{ value: 'all', label: '全部' }]" size="small" aria-label="解析状态" /></div>
          <div class="labeled"><span>负责人</span><AppSelect :options="[{ value: 'all', label: '全部' }]" size="small" aria-label="负责人" /></div>
          <button type="button" class="icon-btn"><ConsoleIcon name="route" :size="15" /></button>
        </div>

        <section class="panel table-panel">
          <div class="table-scroll">
            <table>
              <thead>
                <tr>
                  <th class="left"><input type="checkbox"> 文档名称</th>
                  <th class="left">知识库</th>
                  <th class="left">当前版本</th>
                  <th class="left">文件类型</th>
                  <th>Chunk 数</th>
                  <th class="left">解析状态</th>
                  <th class="left">最近索引时间</th>
                  <th class="left">负责人</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in rows" :key="row.name" :class="{ active: row.name === selectedName }" @click="selectedName = row.name">
                  <td class="left"><input type="checkbox" :checked="row.name === selectedName"> <ConsoleIcon name="file" :size="14" /> {{ row.name }}</td>
                  <td class="left muted">{{ row.kb }}</td>
                  <td class="left"><span class="tag">{{ row.version }}</span></td>
                  <td class="left muted">{{ row.type }}</td>
                  <td class="num">{{ row.chunks.toLocaleString() }}</td>
                  <td class="left"><StatusBadge :tone="statusTone(row.status)">{{ row.status }}</StatusBadge></td>
                  <td class="left muted nowrap">{{ row.indexed }}</td>
                  <td class="left">{{ row.owner }}</td>
                  <td class="ops"><ConsoleIcon name="search" :size="15" /><ConsoleIcon name="scroll" :size="15" /><span>⋮</span></td>
                </tr>
              </tbody>
            </table>
          </div>
          <footer class="table-foot">
            <span>共 128 条</span>
            <div class="pager">
              <AppSelect :options="[{ value: 10, label: '10 条/页' }]" size="small" fit aria-label="每页条数" />
              <button type="button" class="pg">‹</button>
              <button type="button" class="pg active">1</button>
              <button type="button" class="pg">2</button>
              <button type="button" class="pg">3</button>
              <button type="button" class="pg">…</button>
              <button type="button" class="pg">13</button>
              <button type="button" class="pg">›</button>
              <span class="goto">跳至 <input value="1"> 页</span>
            </div>
          </footer>
        </section>
      </section>
    </div>

    <section class="panel version-panel">
      <div class="ver-head">
        <div class="ver-title">
          <span class="pdf-ic">PDF</span>
          <h3>{{ selected.name }}</h3>
          <StatusBadge :tone="statusTone(selected.status)">{{ selected.status }}</StatusBadge>
        </div>
        <button type="button" class="x">×</button>
      </div>
      <div class="ver-body">
        <dl class="ver-meta">
          <div><dt>所属知识库</dt><dd>{{ selected.kb }}</dd></div>
          <div><dt>当前版本</dt><dd>{{ selected.version }}</dd></div>
          <div><dt>文件大小</dt><dd>3.24 MB</dd></div>
          <div><dt>上传时间</dt><dd>2024-05-28 14:25</dd></div>
          <div><dt>上传人</dt><dd>张三</dd></div>
          <div><dt>描述</dt><dd>2024 年产品使用手册最新版，含新增说明与最佳实践。</dd></div>
        </dl>
        <div class="ver-table-wrap">
          <table class="ver-table">
            <thead>
              <tr><th>版本</th><th class="left">发布说明</th><th class="left">建立时间</th><th class="left">差异摘要</th><th>状态</th><th class="left">建立人</th><th>操作</th></tr>
            </thead>
            <tbody>
              <tr v-for="ver in versions" :key="ver.version">
                <td><span class="tag">{{ ver.version }}</span></td>
                <td class="left">{{ ver.note }}</td>
                <td class="left muted nowrap">{{ ver.created }}</td>
                <td class="left muted">{{ ver.diff }}</td>
                <td><StatusBadge :tone="statusTone(ver.status)">{{ ver.status }}</StatusBadge></td>
                <td class="left">{{ ver.owner }}</td>
                <td class="ops"><ConsoleIcon name="search" :size="15" /><ConsoleIcon name="upload" :size="15" /><span>⋮</span></td>
              </tr>
            </tbody>
          </table>
          <div class="ver-foot">共 3 条</div>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.panel {
  min-width: 0;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
  padding: 16px 18px;
}

.main-grid {
  display: grid;
  grid-template-columns: minmax(240px, 300px) minmax(0, 1fr);
  gap: var(--console-section-gap);
  align-items: start;
  margin-bottom: var(--console-section-gap);
}
.left-col {
  display: grid;
  gap: var(--console-section-gap);
}

.ov-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 14px;
  color: var(--console-text-muted);
}
.ov-head h3 {
  margin: 0;
  color: var(--console-text-primary);
  font-size: 15px;
  font-weight: 700;
}
.ov-stats {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--console-border);
}
.ov-stats > div,
.ov-rebuild {
  display: grid;
  gap: 3px;
}
.ov-stats span,
.ov-rebuild span,
.ov-label {
  color: var(--console-text-muted);
  font-size: 12px;
}
.ov-stats b,
.ov-rebuild b {
  color: var(--console-text-primary);
  font-size: 26px;
  font-weight: 780;
}
.ov-stats small,
.ov-rebuild small {
  font-size: 12px;
  color: var(--console-text-muted);
}
.ov-rebuild {
  padding: 14px 0;
  border-bottom: 1px solid var(--console-border);
}
.ov-rebuild b.danger {
  color: var(--console-danger);
}
.up {
  color: var(--console-success) !important;
}
.down {
  color: var(--console-danger) !important;
}
.ov-parse {
  padding-top: 14px;
}
.ov-label {
  display: block;
  margin-bottom: 8px;
}
.parse-row {
  display: grid;
  grid-template-columns: 108px minmax(0, 1fr);
  gap: 10px;
  align-items: center;
}
.parse-chart {
  width: 108px;
}
.parse-legend {
  display: grid;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.parse-legend li {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--console-text-secondary);
  font-size: 12px;
}
.parse-legend b {
  margin-left: auto;
  color: var(--console-text-primary);
}
.dot {
  width: 8px;
  height: 8px;
  border-radius: 999px;
}
.dot.success {
  background: var(--console-success);
}
.dot.info {
  background: var(--console-info);
}
.dot.danger {
  background: var(--console-danger);
}
.dot.neutral {
  background: var(--console-text-muted);
}

.quick h4 {
  margin: 0 0 12px;
  color: var(--console-text-secondary);
  font-size: 13px;
  font-weight: 600;
}
.quick button {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  height: 38px;
  margin-bottom: 8px;
  padding: 0 12px;
  border: 1px solid var(--console-border);
  border-radius: 9px;
  background: #fff;
  color: var(--console-text-secondary);
  font-size: 13px;
  cursor: pointer;
}
.quick button:hover {
  border-color: rgba(47, 109, 85, 0.38);
  color: var(--console-primary);
}

.right-col {
  min-width: 0;
}
.filters {
  display: flex;
  align-items: flex-end;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: var(--console-section-gap);
}
.search {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 200px;
  height: 36px;
  padding: 0 10px;
  border: 1px solid var(--console-border-strong);
  border-radius: 8px;
  background: #fff;
  color: var(--console-text-muted);
}
.search input {
  flex: 1;
  border: 0;
  outline: none;
  background: transparent;
  font-size: 13px;
}
.labeled {
  display: grid;
  gap: 4px;
}
.labeled span {
  color: var(--console-text-muted);
  font-size: 12px;
}

.table-panel {
  padding: 6px 6px 12px;
}
.table-scroll {
  overflow-x: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
thead th {
  padding: 12px 10px;
  color: var(--console-text-secondary);
  font-weight: 600;
  text-align: right;
  white-space: nowrap;
  border-bottom: 1px solid var(--console-border);
}
thead th.left {
  text-align: left;
}
tbody td {
  padding: 12px 10px;
  text-align: right;
  border-bottom: 1px solid var(--console-border);
  color: var(--console-text-primary);
  vertical-align: middle;
}
tbody td.left {
  text-align: left;
}
tbody tr {
  cursor: pointer;
}
tbody tr:hover td {
  background: #fbfaf5;
}
tbody tr.active td {
  background: var(--console-primary-soft);
}
tbody tr:last-child td {
  border-bottom: 0;
}
.num {
  font-variant-numeric: tabular-nums;
}
.muted {
  color: var(--console-text-secondary);
}
.nowrap {
  white-space: nowrap;
}
.tag {
  display: inline-flex;
  align-items: center;
  height: 22px;
  padding: 0 9px;
  border-radius: 6px;
  background: var(--console-neutral-soft);
  color: var(--console-text-secondary);
  font-size: 12px;
}
.ops {
  display: flex;
  gap: 12px;
  justify-content: flex-end;
  align-items: center;
  color: var(--console-text-muted);
}
.ops :deep(svg) {
  cursor: pointer;
}

.table-foot,
.ver-foot {
  color: var(--console-text-secondary);
  font-size: 13px;
}
.table-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 14px 10px 2px;
}
.pager {
  display: flex;
  align-items: center;
  gap: 6px;
}
.pg {
  min-width: 30px;
  height: 30px;
  padding: 0 8px;
  border: 1px solid var(--console-border);
  border-radius: 7px;
  background: #fff;
  color: var(--console-text-secondary);
  cursor: pointer;
}
.pg.active {
  border-color: var(--console-primary);
  background: var(--console-primary-soft);
  color: var(--console-primary);
  font-weight: 700;
}
.goto {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.goto input {
  width: 42px;
  height: 30px;
  text-align: center;
  border: 1px solid var(--console-border-strong);
  border-radius: 7px;
}

.version-panel {
  padding: 0;
  overflow: hidden;
}
.ver-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 18px;
  border-bottom: 1px solid var(--console-border);
}
.ver-title {
  display: flex;
  align-items: center;
  gap: 10px;
}
.ver-title h3 {
  margin: 0;
  font-size: 16px;
  font-weight: 700;
}
.pdf-ic {
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: 8px;
  background: var(--console-danger-soft);
  color: var(--console-danger);
  font-size: 11px;
  font-weight: 700;
}
.x {
  width: 26px;
  height: 26px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--console-text-muted);
  font-size: 18px;
  cursor: pointer;
}
.ver-body {
  display: grid;
  grid-template-columns: minmax(220px, 280px) minmax(0, 1fr);
  gap: 20px;
  padding: 18px;
}
.ver-meta {
  display: grid;
  gap: 14px;
  margin: 0;
  align-content: start;
}
.ver-meta div {
  display: grid;
  grid-template-columns: 84px 1fr;
  gap: 10px;
}
.ver-meta dt {
  color: var(--console-text-muted);
  font-size: 13px;
}
.ver-meta dd {
  margin: 0;
  color: var(--console-text-primary);
  font-size: 13px;
  line-height: 1.5;
}
.ver-table-wrap {
  border: 1px solid var(--console-border);
  border-radius: 10px;
  overflow: hidden;
}
.ver-table thead th {
  background: #fbfaf5;
}
.ver-table td,
.ver-table th {
  padding: 12px 12px;
}
.ver-foot {
  padding: 12px;
  text-align: right;
}

.icon-btn {
  display: inline-grid;
  place-items: center;
  width: 36px;
  height: 36px;
  border: 1px solid var(--console-border-strong);
  border-radius: 8px;
  background: #fff;
  color: var(--console-text-secondary);
  cursor: pointer;
}
select {
  height: 36px;
  padding: 0 10px;
  border: 1px solid var(--console-border-strong);
  border-radius: 8px;
  background: #fff;
  color: var(--console-text-primary);
  font-size: 13px;
}
.bare {
  border: 0;
  box-shadow: none;
  padding: 0;
  background: transparent;
}
:deep(.bare .chart-head) {
  display: none;
}
.primary,
.ghost {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 34px;
  padding: 0 14px;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 650;
  cursor: pointer;
}
.primary {
  color: #fff;
  background: var(--console-primary);
  border: 0;
}
.ghost {
  color: var(--console-text-secondary);
  background: #fff;
  border: 1px solid var(--console-border-strong);
}

@media (max-width: 1400px) {
  .main-grid,
  .ver-body {
    grid-template-columns: 1fr;
  }
}
</style>
