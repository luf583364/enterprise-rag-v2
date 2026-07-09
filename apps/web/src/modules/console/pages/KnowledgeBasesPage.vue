<script setup lang="ts">
import { computed, ref } from "vue";
import type { EChartsCoreOption } from "echarts/core";

import ChartPanel from "@/modules/console/components/ChartPanel.vue";
import ConsoleIcon from "@/modules/console/components/ConsoleIcon.vue";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

// 展示用静态数据（未接后端）。
type KbStatus = "正常" | "索引中" | "停用";

interface Kb {
  id: string;
  name: string;
  category: string;
  status: KbStatus;
  files: number;
  chunks: number;
  updated: string;
  tags: string[];
}

interface DocRow {
  name: string;
  type: string;
  version: string;
  status: string;
  chunks: number;
  updated: string;
  icon: string;
}

const kpis = [
  { icon: "book", tone: "blue", label: "知识库总数", value: "12", sub: "较昨日 ↑ 2", subUp: true },
  { icon: "gauge", tone: "success", label: "正常运行", value: "9", sub: "75%", subUp: null },
  { icon: "user", tone: "info", label: "索引中", value: "2", sub: "16.7%", subUp: null },
  { icon: "file", tone: "danger", label: "待处理文档", value: "156", sub: "较昨日 ↓ 12", subUp: false },
];

const kbs: Kb[] = [
  { id: "kb_68f2a7c5e3b7f", name: "产品文档知识库", category: "产品", status: "正常", files: 128, chunks: 86432, updated: "2025-05-28 14:30", tags: ["产品文档", "用户手册"] },
  { id: "kb_tech_9a2", name: "技术方案知识库", category: "技术", status: "索引中", files: 96, chunks: 45672, updated: "2025-05-28 10:15", tags: ["技术方案", "架构设计"] },
  { id: "kb_svc_3c1", name: "售后服务知识库", category: "服务", status: "正常", files: 62, chunks: 28341, updated: "2025-05-27 16:45", tags: ["售后", "常见问题"] },
  { id: "kb_mkt_7b4", name: "市场资料知识库", category: "市场", status: "停用", files: 38, chunks: 12894, updated: "2025-05-20 09:12", tags: ["市场", "营销"] },
  { id: "kb_rd_5e8", name: "研发规范知识库", category: "研发", status: "索引中", files: 74, chunks: 33210, updated: "2025-05-28 11:05", tags: ["研发", "规范", "流程"] },
];

const selectedId = ref(kbs[0].id);
const selected = computed(() => kbs.find((kb) => kb.id === selectedId.value) ?? kbs[0]);
const search = ref("");
const visibleKbs = computed(() =>
  kbs.filter((kb) => !search.value || kb.name.includes(search.value) || kb.tags.some((t) => t.includes(search.value))),
);

const docs: DocRow[] = [
  { name: "产品用户手册（v2.3）.pdf", type: "PDF", version: "v2.3", status: "已索引", chunks: 3245, updated: "2025-05-28 14:28", icon: "file" },
  { name: "产品功能说明书.docx", type: "Word", version: "v1.8", status: "已索引", chunks: 2156, updated: "2025-05-28 14:20", icon: "file" },
  { name: "产品配置指南.md", type: "Markdown", version: "v1.5", status: "已索引", chunks: 1864, updated: "2025-05-28 13:55", icon: "file" },
  { name: "常见问题 FAQ.xlsx", type: "Excel", version: "v1.2", status: "已索引", chunks: 986, updated: "2025-05-28 13:10", icon: "file" },
  { name: "快速入门指南.pdf", type: "PDF", version: "v1.1", status: "已索引", chunks: 1234, updated: "2025-05-28 12:45", icon: "file" },
];

const activeTab = ref("文档列表");
const tabs = ["文档列表", "索引版本", "检索测试", "变更记录"];

const healthOption = computed<EChartsCoreOption>(() => ({
  grid: { top: 10, right: 10, bottom: 24, left: 34, containLabel: true },
  tooltip: { trigger: "axis", formatter: "{b}<br/>命中率 {c}%" },
  xAxis: { type: "category", boundaryGap: false, data: ["05-22", "05-23", "05-24", "05-25", "05-26", "05-27", "05-28"] },
  yAxis: { type: "value", min: 0, max: 100, axisLabel: { formatter: "{value}%" } },
  series: [
    {
      type: "line",
      smooth: true,
      symbol: "circle",
      symbolSize: 5,
      data: [72, 74, 71, 76, 75, 79, 78.6],
      lineStyle: { width: 2 },
      areaStyle: { color: "rgba(47,109,85,0.12)" },
    },
  ],
}));

function statusTone(status: KbStatus): "success" | "info" | "neutral" {
  if (status === "正常") return "success";
  if (status === "索引中") return "info";
  return "neutral";
}
</script>

<template>
  <div>
    <ConsolePageHeader crumb="工作台" title="知识库">
      <template #actions>
        <button type="button" class="primary"><ConsoleIcon name="book" :size="15" /> 新建知识库</button>
        <button type="button" class="ghost"><ConsoleIcon name="upload" :size="15" /> 导入文档</button>
        <button type="button" class="ghost"><ConsoleIcon name="gauge" :size="15" /> 健康检查</button>
      </template>
    </ConsolePageHeader>

    <section class="kpis">
      <article v-for="item in kpis" :key="item.label" class="kpi" :class="`tone-${item.tone}`">
        <span class="kpi-ic"><ConsoleIcon :name="item.icon" :size="20" /></span>
        <div>
          <div class="kpi-label">{{ item.label }}</div>
          <div class="kpi-value">{{ item.value }}</div>
          <div class="kpi-sub" :class="item.subUp === null ? 'neutral' : item.subUp ? 'up' : 'down'">
            <template v-if="item.subUp !== null">{{ item.subUp ? "↑" : "↓" }} </template>{{ item.sub }}
          </div>
        </div>
      </article>
    </section>

    <div class="main-grid">
      <section class="panel list-panel">
        <div class="panel-title"><h3>知识库列表</h3></div>
        <div class="list-filters">
          <div class="search"><ConsoleIcon name="search" :size="15" /><input v-model="search" placeholder="搜索知识库名称、标签..."></div>
          <select><option>全部状态</option><option>正常</option><option>索引中</option><option>停用</option></select>
        </div>
        <div class="kb-list">
          <button
            v-for="kb in visibleKbs"
            :key="kb.id"
            type="button"
            class="kb-card"
            :class="{ active: kb.id === selectedId }"
            @click="selectedId = kb.id"
          >
            <div class="kb-card-head">
              <ConsoleIcon name="book" :size="16" />
              <strong>{{ kb.name }}</strong>
              <span class="tag">{{ kb.category }}</span>
              <span class="kb-status" :class="statusTone(kb.status)">● {{ kb.status }}</span>
            </div>
            <div class="kb-card-stats">
              <div><span>文件数</span><b>{{ kb.files }}</b></div>
              <div><span>Chunk 数</span><b>{{ kb.chunks.toLocaleString() }}</b></div>
              <div><span>更新时间</span><b>{{ kb.updated.slice(0, 10) }}</b></div>
              <div class="kb-tags"><span>标签</span><b>{{ kb.tags.join("、") }}</b></div>
            </div>
          </button>
        </div>
        <footer class="list-foot">
          <span>共 12 项</span>
          <div class="pager">
            <button type="button" class="pg">‹</button>
            <button type="button" class="pg active">1</button>
            <button type="button" class="pg">2</button>
            <button type="button" class="pg">›</button>
            <select><option>10 条/页</option></select>
          </div>
        </footer>
      </section>

      <section class="panel detail-panel">
        <div class="detail-head">
          <div class="detail-title">
            <h2>{{ selected.name }}</h2>
            <StatusBadge :tone="statusTone(selected.status)">{{ selected.status }}</StatusBadge>
          </div>
          <span class="kb-id">知识库 ID: {{ selected.id }} <ConsoleIcon name="list" :size="13" /></span>
        </div>

        <div class="detail-cols">
          <div class="detail-main">
            <div class="field"><span class="fl">用途</span><p>存储和检索公司产品相关的说明文档、用户手册、操作指南等，支撑智能问答与产品咨询场景。</p></div>
            <div class="meta-grid">
              <div><span>负责人</span><b>👤 张三</b></div>
              <div><span>引用次数</span><b>12,458</b></div>
              <div><span>健康状态</span><b class="ok">♡ 良好</b></div>
              <div><span>创建时间</span><b>2025-04-15 11:20</b></div>
              <div><span>更新时间</span><b>2025-05-28 14:30</b></div>
            </div>
            <div class="field">
              <span class="fl">标签</span>
              <div class="tag-row"><span class="tag soft">产品文档</span><span class="tag soft">用户手册</span><span class="tag soft ghosted">+</span></div>
            </div>
            <div class="field"><span class="fl">描述</span><p>包含产品功能介绍、使用指南、配置说明、FAQ 内容，面向内部与外部用户。</p></div>
            <div class="config-grid">
              <div><span>嵌入模型</span><b>text-embedding-3-large</b></div>
              <div><span>检索配置</span><b>混合检索（向量 + 关键词）</b></div>
              <div><span>索引版本</span><b>v3.2.1 <a>查看详情</a></b></div>
              <div><span>数据源</span><b>产品文档库、Confluence、企业网盘 <a>查看详情</a></b></div>
            </div>
          </div>

          <aside class="health-card">
            <div class="health-head">
              <span>检索健康度（近 7 天）</span>
              <StatusBadge tone="success">良好</StatusBadge>
            </div>
            <div class="health-stat">
              <span>平均 Top-1 命中率</span>
              <div class="health-value">78.6% <em class="up">↑ 5.3%</em></div>
            </div>
            <ChartPanel title="" :option="healthOption" :height="140" class="bare" />
          </aside>
        </div>

        <div class="tabs">
          <button
            v-for="tab in tabs"
            :key="tab"
            type="button"
            :class="{ active: tab === activeTab }"
            @click="activeTab = tab"
          >
            {{ tab }}
          </button>
        </div>

        <div class="doc-filters">
          <div class="search flex1"><ConsoleIcon name="search" :size="15" /><input placeholder="搜索文档名称..."></div>
          <select><option>类型: 全部</option></select>
          <select><option>状态: 全部</option></select>
          <button type="button" class="icon-btn"><ConsoleIcon name="route" :size="15" /></button>
        </div>

        <div class="table-scroll">
          <table>
            <thead>
              <tr><th class="left">文档名</th><th class="left">类型</th><th class="left">版本</th><th class="left">状态</th><th>Chunks</th><th class="left">最后更新</th><th class="left">操作</th></tr>
            </thead>
            <tbody>
              <tr v-for="doc in docs" :key="doc.name">
                <td class="left"><a class="doc-name"><ConsoleIcon name="file" :size="14" /> {{ doc.name }}</a></td>
                <td class="left muted">{{ doc.type }}</td>
                <td class="left"><span class="tag">{{ doc.version }}</span></td>
                <td class="left"><span class="ok-dot">●</span> {{ doc.status }}</td>
                <td class="num">{{ doc.chunks.toLocaleString() }}</td>
                <td class="left muted nowrap">{{ doc.updated }}</td>
                <td class="left ops"><a>预览</a><a>详情</a><a>更多 ▾</a></td>
              </tr>
            </tbody>
          </table>
        </div>
        <footer class="list-foot">
          <span>共 128 项</span>
          <div class="pager">
            <button type="button" class="pg">‹</button>
            <button type="button" class="pg active">1</button>
            <button type="button" class="pg">2</button>
            <button type="button" class="pg">3</button>
            <button type="button" class="pg">…</button>
            <button type="button" class="pg">13</button>
            <button type="button" class="pg">›</button>
            <select><option>10 条/页</option></select>
          </div>
        </footer>
      </section>
    </div>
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

.kpis {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--console-section-gap);
  margin-bottom: var(--console-section-gap);
}
.kpi {
  display: flex;
  gap: 12px;
  padding: 16px 18px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
}
.kpi-ic {
  display: grid;
  flex: none;
  place-items: center;
  width: 40px;
  height: 40px;
  border-radius: 12px;
}
.tone-blue .kpi-ic {
  color: var(--console-primary);
  background: var(--console-primary-soft);
}
.tone-success .kpi-ic {
  color: var(--console-success);
  background: var(--console-success-soft);
}
.tone-info .kpi-ic {
  color: var(--console-info);
  background: var(--console-info-soft);
}
.tone-danger .kpi-ic {
  color: var(--console-danger);
  background: var(--console-danger-soft);
}
.kpi-label {
  color: var(--console-text-secondary);
  font-size: 13px;
}
.kpi-value {
  margin: 6px 0 4px;
  color: var(--console-text-primary);
  font-size: 26px;
  font-weight: 780;
}
.kpi-sub {
  font-size: 12px;
}
.kpi-sub.up {
  color: var(--console-success);
}
.kpi-sub.down {
  color: var(--console-danger);
}
.kpi-sub.neutral {
  color: var(--console-text-muted);
}

.main-grid {
  display: grid;
  grid-template-columns: minmax(320px, 400px) minmax(0, 1fr);
  gap: var(--console-section-gap);
  align-items: start;
}

.panel-title {
  margin-bottom: 14px;
}
.panel-title h3 {
  margin: 0;
  font-size: 17px;
  font-weight: 700;
}
.list-filters,
.doc-filters {
  display: flex;
  gap: 10px;
  margin-bottom: 14px;
}
.search {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1;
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
  color: var(--console-text-primary);
  font-size: 13px;
}
.flex1 {
  flex: 1;
}

.kb-list {
  display: grid;
  gap: 12px;
}
.kb-card {
  width: 100%;
  padding: 13px 14px;
  text-align: left;
  background: #fff;
  border: 1px solid var(--console-border);
  border-radius: 11px;
  cursor: pointer;
  transition: transform 0.18s ease, border-color 0.18s ease, box-shadow 0.18s ease;
}
.kb-card:hover {
  transform: translateY(-3px);
  border-color: rgba(47, 109, 85, 0.38);
  box-shadow: 0 12px 26px rgba(31, 31, 26, 0.09);
}
.kb-card.active {
  border-color: rgba(47, 109, 85, 0.55);
  background: var(--console-primary-soft);
}
.kb-card-head {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--console-primary);
}
.kb-card-head strong {
  color: var(--console-text-primary);
  font-size: 14px;
}
.kb-status {
  margin-left: auto;
  font-size: 12px;
}
.kb-status.success {
  color: var(--console-success);
}
.kb-status.info {
  color: var(--console-info);
}
.kb-status.neutral {
  color: var(--console-text-muted);
}
.kb-card-stats {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px 12px;
  margin-top: 12px;
}
.kb-card-stats > div {
  display: grid;
  gap: 2px;
}
.kb-card-stats span {
  color: var(--console-text-muted);
  font-size: 11px;
}
.kb-card-stats b {
  color: var(--console-text-secondary);
  font-size: 13px;
  font-weight: 600;
}
.kb-tags {
  grid-column: 1 / -1;
}

.detail-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--console-border);
}
.detail-title {
  display: flex;
  align-items: center;
  gap: 10px;
}
.detail-title h2 {
  margin: 0;
  font-size: 20px;
  font-weight: 780;
}
.kb-id {
  color: var(--console-text-muted);
  font-size: 12px;
}

.detail-cols {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(280px, 320px);
  gap: 20px;
  padding: 16px 0;
  border-bottom: 1px solid var(--console-border);
}
.field {
  margin-bottom: 14px;
}
.fl {
  display: block;
  margin-bottom: 6px;
  color: var(--console-text-muted);
  font-size: 12px;
}
.field p {
  margin: 0;
  color: var(--console-text-secondary);
  font-size: 13px;
  line-height: 1.6;
}
.meta-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 14px;
  margin-bottom: 14px;
}
.meta-grid > div {
  display: grid;
  gap: 4px;
}
.meta-grid span {
  color: var(--console-text-muted);
  font-size: 12px;
}
.meta-grid b {
  color: var(--console-text-primary);
  font-size: 13px;
  font-weight: 600;
}
.meta-grid b.ok {
  color: var(--console-success);
}
.tag-row {
  display: flex;
  gap: 8px;
}
.config-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 14px;
}
.config-grid > div {
  display: grid;
  gap: 4px;
}
.config-grid span {
  color: var(--console-text-muted);
  font-size: 12px;
}
.config-grid b {
  color: var(--console-text-primary);
  font-size: 13px;
  font-weight: 600;
}
.config-grid a,
.ops a,
.doc-name {
  color: var(--console-primary);
  cursor: pointer;
}

.health-card {
  padding: 14px;
  background: #fbfaf5;
  border: 1px solid var(--console-border);
  border-radius: 12px;
}
.health-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  color: var(--console-text-secondary);
  font-size: 13px;
  font-weight: 600;
}
.health-stat {
  margin: 12px 0;
}
.health-stat > span {
  color: var(--console-text-muted);
  font-size: 12px;
}
.health-value {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin-top: 4px;
  color: var(--console-text-primary);
  font-size: 24px;
  font-weight: 780;
}
.health-value em {
  font-size: 13px;
  font-weight: 600;
  font-style: normal;
}
.up {
  color: var(--console-success);
}

.tabs {
  display: flex;
  gap: 22px;
  margin: 16px 0 14px;
  border-bottom: 1px solid var(--console-border);
}
.tabs button {
  position: relative;
  padding: 0 0 12px;
  border: 0;
  background: transparent;
  color: var(--console-text-secondary);
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
}
.tabs button.active {
  color: var(--console-primary);
}
.tabs button.active::after {
  content: "";
  position: absolute;
  left: 0;
  right: 0;
  bottom: -1px;
  height: 2px;
  background: var(--console-primary);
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
  padding: 11px 10px;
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
}
tbody td.left {
  text-align: left;
}
tbody tr:hover td {
  background: #fbfaf5;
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
.doc-name {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-weight: 600;
}
.ok-dot {
  color: var(--console-success);
  font-size: 10px;
}
.ops {
  display: flex;
  gap: 12px;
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
.tag.soft {
  background: var(--console-primary-soft);
  color: var(--console-primary);
}
.tag.ghosted {
  background: transparent;
  border: 1px dashed var(--console-border-strong);
  color: var(--console-text-muted);
}

.list-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 14px;
  color: var(--console-text-secondary);
  font-size: 13px;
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
  .kpis {
    grid-template-columns: repeat(2, 1fr);
  }
  .main-grid,
  .detail-cols {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 900px) {
  .meta-grid,
  .config-grid {
    grid-template-columns: 1fr;
  }
}
</style>
