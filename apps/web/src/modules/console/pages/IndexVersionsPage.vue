<script setup lang="ts">
import { computed, ref } from "vue";
import type { EChartsCoreOption } from "echarts/core";

import ChartPanel from "@/modules/console/components/ChartPanel.vue";
import ConsoleIcon from "@/modules/console/components/ConsoleIcon.vue";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

// 展示用静态数据（未接后端）。
type BuildStatus = "就绪" | "构建中" | "失败";
type ActiveStatus = "已激活" | "未激活" | "已退役";

interface IndexRow {
  version: string;
  kb: string;
  collection: string;
  chunks: number;
  build: BuildStatus;
  check: "通过" | "失败" | "-";
  active: ActiveStatus;
  created: string;
}

const heroCards = [
  { icon: "box", tone: "success", label: "当前激活版本", value: "v2025.05.18-01", badge: "已激活", badgeTone: "success" as const, lines: ["知识库：产品知识库", "创建时间：2025-05-18 14:20:33"] },
  { icon: "route", tone: "info", label: "构建中", value: "1", badge: "", badgeTone: "neutral" as const, lines: ["知识库：产品知识库", "预计完成：00:12:34"] },
  { icon: "shield", tone: "purple", label: "最近重建成功率", value: "98.6%", badge: "↑ 2.1%", badgeTone: "success" as const, lines: ["近 7 天（成功 72 / 失败 1）"] },
  { icon: "gauge", tone: "warning", label: "平均索引耗时", value: "18 分 42 秒", badge: "↓ 6.3%", badgeTone: "success" as const, lines: ["近 7 天平均值"] },
];

const rows: IndexRow[] = [
  { version: "v2025.05.18-01", kb: "产品知识库", collection: "product_docs_v3", chunks: 2815432, build: "就绪", check: "通过", active: "已激活", created: "2025-05-18 14:20:33" },
  { version: "v2025.05.17-03", kb: "产品知识库", collection: "product_docs_v3", chunks: 2803119, build: "就绪", check: "通过", active: "未激活", created: "2025-05-17 21:11:06" },
  { version: "v2025.05.17-02", kb: "产品知识库", collection: "product_docs_v3", chunks: 2799884, build: "构建中", check: "-", active: "未激活", created: "2025-05-17 19:48:22" },
  { version: "v2025.05.16-04", kb: "产品知识库", collection: "product_docs_v3", chunks: 2776501, build: "就绪", check: "通过", active: "未激活", created: "2025-05-16 23:07:15" },
  { version: "v2025.05.16-02", kb: "产品知识库", collection: "product_docs_v3", chunks: 2712334, build: "就绪", check: "通过", active: "已退役", created: "2025-05-16 11:22:41" },
  { version: "v2025.05.15-01", kb: "产品知识库", collection: "product_docs_v3", chunks: 2689910, build: "就绪", check: "通过", active: "已退役", created: "2025-05-15 09:33:18" },
  { version: "v2025.05.14-03", kb: "产品知识库", collection: "product_docs_v3", chunks: 2642118, build: "失败", check: "失败", active: "已退役", created: "2025-05-14 17:54:02" },
];

const selectedVersion = ref(rows[0].version);
const selected = computed(() => rows.find((row) => row.version === selectedVersion.value) ?? rows[0]);

const fingerprint = [
  { label: "指纹 (Fingerprint)", value: "a3f7c9b2…8d91e7f1" },
  { label: "Chunk 数", value: "2,815,432" },
  { label: "文档数", value: "1,243" },
  { label: "向量维度", value: "1536" },
  { label: "向量模型", value: "text-embedding-3-large" },
  { label: "构建策略", value: "增量构建" },
  { label: "创建时间", value: "2025-05-18 14:20:33" },
  { label: "构建耗时", value: "17 分 34 秒" },
];

const validation = [
  { label: "检索命中率", value: "92.6%", delta: "↑ 2.8%", up: true },
  { label: "Top-3 命中率", value: "97.1%", delta: "↑ 1.9%", up: true },
  { label: "平均相似度", value: "0.842", delta: "↑ 0.016", up: true },
  { label: "低相关率 (<0.6)", value: "4.2%", delta: "↓ 1.1%", up: true },
];

const miniOption = computed<EChartsCoreOption>(() => ({
  grid: { top: 8, right: 8, bottom: 8, left: 8 },
  xAxis: { type: "category", show: false, data: ["1", "2", "3", "4", "5", "6", "7"] },
  yAxis: { type: "value", show: false, min: 88, max: 96 },
  series: [{ type: "line", smooth: true, symbol: "none", data: [90, 91, 89, 93, 91, 92, 92.6], lineStyle: { width: 2 } }],
}));

const buildTrendMode = ref<"day" | "week">("day");
const buildTrendOption = computed<EChartsCoreOption>(() => ({
  grid: { top: 20, right: 24, bottom: 30, left: 40, containLabel: true },
  legend: { data: ["平均耗时（分钟）"], bottom: 0 },
  tooltip: { trigger: "axis", formatter: "{b}<br/>平均耗时（分钟）{c}" },
  xAxis: { type: "category", boundaryGap: false, data: ["05-04", "05-05", "05-06", "05-07", "05-08", "05-09", "05-10", "05-11", "05-12", "05-13", "05-14", "05-15", "05-16", "05-17", "05-18"] },
  yAxis: { type: "value", min: 0, max: 50 },
  series: [
    {
      name: "平均耗时（分钟）",
      type: "line",
      smooth: true,
      symbol: "circle",
      symbolSize: 5,
      data: [26, 28, 30, 22, 25, 27, 30, 24, 21.7, 26, 29, 34, 31, 26, 25],
    },
  ],
}));

function buildTone(status: BuildStatus): "success" | "info" | "danger" {
  if (status === "就绪") return "success";
  if (status === "构建中") return "info";
  return "danger";
}
function activeTone(status: ActiveStatus): "success" | "warning" | "neutral" {
  if (status === "已激活") return "success";
  if (status === "未激活") return "warning";
  return "neutral";
}
function checkTone(check: string): "success" | "danger" | "neutral" {
  if (check === "通过") return "success";
  if (check === "失败") return "danger";
  return "neutral";
}
</script>

<template>
  <div>
    <ConsolePageHeader crumb="工作台" title="索引版本" />

    <section class="hero">
      <article v-for="card in heroCards" :key="card.label" class="hero-card" :class="`tone-${card.tone}`">
        <span class="hero-ic"><ConsoleIcon :name="card.icon" :size="20" /></span>
        <div class="hero-body">
          <div class="hero-label">{{ card.label }}</div>
          <div class="hero-value">
            {{ card.value }}
            <StatusBadge v-if="card.badge" :tone="card.badgeTone">{{ card.badge }}</StatusBadge>
          </div>
          <p v-for="line in card.lines" :key="line">{{ line }}</p>
        </div>
      </article>
    </section>

    <div class="main-grid">
      <section class="panel">
        <div class="panel-title">
          <h3>索引版本列表</h3>
          <div class="filters">
            <div class="labeled"><span>知识库：</span><AppSelect :options="[{ value: 'all', label: '全部' }]" size="small" aria-label="知识库" /></div>
            <div class="labeled"><span>构建状态：</span><AppSelect :options="[{ value: 'all', label: '全部' }]" size="small" aria-label="构建状态" /></div>
            <div class="search"><ConsoleIcon name="search" :size="14" /><input placeholder="搜索版本号"></div>
            <button type="button" class="icon-btn"><ConsoleIcon name="route" :size="15" /></button>
          </div>
        </div>
        <div class="table-scroll">
          <table>
            <thead>
              <tr>
                <th class="left">版本号</th>
                <th class="left">知识库</th>
                <th class="left">Collection</th>
                <th>Chunk 数</th>
                <th class="left">构建状态</th>
                <th class="left">校验结果</th>
                <th class="left">激活状态</th>
                <th class="left">创建时间</th>
                <th class="left">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in rows" :key="row.version" :class="{ active: row.version === selectedVersion }" @click="selectedVersion = row.version">
                <td class="left name">{{ row.version }}</td>
                <td class="left muted">{{ row.kb }}</td>
                <td class="left mono">{{ row.collection }}</td>
                <td class="num">{{ row.chunks.toLocaleString() }}</td>
                <td class="left"><span class="pill" :class="buildTone(row.build)">✓ {{ row.build }}</span></td>
                <td class="left"><span class="pill" :class="checkTone(row.check)">{{ row.check }}</span></td>
                <td class="left"><span class="pill" :class="activeTone(row.active)">{{ row.active }}</span></td>
                <td class="left muted nowrap">{{ row.created }}</td>
                <td class="left ops">
                  <template v-if="row.build === '构建中'"><a>取消</a></template>
                  <template v-else><ConsoleIcon name="upload" :size="15" /></template>
                  <span>⋮</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <footer class="table-foot">
          <span>共 26 条</span>
          <div class="pager">
            <AppSelect :options="[{ value: 10, label: '10 条/页' }]" size="small" fit aria-label="每页条数" />
            <button type="button" class="pg">‹</button>
            <button type="button" class="pg active">1</button>
            <button type="button" class="pg">2</button>
            <button type="button" class="pg">3</button>
            <button type="button" class="pg">›</button>
            <span class="goto">前往 <input value="1"> 页</span>
          </div>
        </footer>
      </section>

      <aside class="panel detail-panel">
        <div class="panel-title"><h3>版本详情</h3><button type="button" class="x">×</button></div>
        <div class="detail-head">
          <div class="dh-title">{{ selected.version }}<StatusBadge :tone="activeTone(selected.active)">{{ selected.active }}</StatusBadge></div>
          <span class="dh-sub">{{ selected.kb }} / {{ selected.collection }}</span>
        </div>

        <h4>指纹摘要</h4>
        <dl class="fp">
          <div v-for="item in fingerprint" :key="item.label"><dt>{{ item.label }}</dt><dd>{{ item.value }}</dd></div>
        </dl>

        <h4>样本校验对比 <span class="soft">(与上一版本)</span></h4>
        <ul class="valid">
          <li v-for="item in validation" :key="item.label">
            <span>{{ item.label }}</span>
            <b>{{ item.value }}</b>
            <em :class="item.up ? 'up' : 'down'">{{ item.delta }}</em>
          </li>
        </ul>

        <div class="trend-mini">
          <div class="tm-head"><span>命中率变化趋势<small>（近 7 天）</small></span><a>查看详情</a></div>
          <ChartPanel title="" :option="miniOption" :height="70" class="bare" />
        </div>

        <h4>操作</h4>
        <div class="detail-actions">
          <button type="button" class="primary full">激活版本</button>
          <button type="button" class="ghost full">查看差异</button>
          <button type="button" class="ghost full">重新校验</button>
          <button type="button" class="ghost full danger">退役版本</button>
        </div>
      </aside>
    </div>

    <section class="panel">
      <div class="panel-title">
        <h3>索引构建耗时趋势 <span class="soft">(近 14 天)</span></h3>
        <div class="trend-controls">
          <div class="seg">
            <button type="button" :class="{ on: buildTrendMode === 'day' }" @click="buildTrendMode = 'day'">按天</button>
            <button type="button" :class="{ on: buildTrendMode === 'week' }" @click="buildTrendMode = 'week'">按周</button>
          </div>
          <button type="button" class="ghost">查看详情</button>
        </div>
      </div>
      <ChartPanel title="" unit="耗时（分钟）" :option="buildTrendOption" :height="260" class="bare" />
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
  margin-bottom: var(--console-section-gap);
}

.hero {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--console-section-gap);
  margin-bottom: var(--console-section-gap);
}
.hero-card {
  display: flex;
  gap: 12px;
  min-height: 104px;
  padding: 16px 18px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
}
.hero-ic {
  display: grid;
  flex: none;
  place-items: center;
  width: 38px;
  height: 38px;
  border-radius: 10px;
}
.tone-success .hero-ic {
  color: var(--console-success);
  background: var(--console-success-soft);
}
.tone-info .hero-ic {
  color: var(--console-info);
  background: var(--console-info-soft);
}
.tone-purple .hero-ic {
  color: var(--console-purple);
  background: var(--console-purple-soft);
}
.tone-warning .hero-ic {
  color: var(--console-warning);
  background: var(--console-warning-soft);
}
.hero-label {
  color: var(--console-text-secondary);
  font-size: 13px;
}
.hero-value {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 6px 0 8px;
  color: var(--console-text-primary);
  font-size: 20px;
  font-weight: 780;
}
.hero-body p {
  margin: 2px 0;
  color: var(--console-text-muted);
  font-size: 12px;
}

.main-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(300px, 340px);
  gap: var(--console-section-gap);
  align-items: start;
}
.main-grid .panel {
  margin-bottom: 0;
}

.panel-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 16px;
}
.panel-title h3 {
  margin: 0;
  font-size: 17px;
  font-weight: 700;
}
.soft {
  color: var(--console-text-muted);
  font-weight: 500;
  font-size: 13px;
}

.filters {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.labeled {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--console-text-secondary);
  font-size: 13px;
}
.search {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 34px;
  padding: 0 10px;
  border: 1px solid var(--console-border-strong);
  border-radius: 8px;
  background: #fff;
  color: var(--console-text-muted);
}
.search input {
  border: 0;
  outline: none;
  background: transparent;
  font-size: 13px;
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
.name {
  font-weight: 650;
}
.num {
  font-variant-numeric: tabular-nums;
}
.mono {
  font-family: "Cascadia Mono", Consolas, monospace;
  font-size: 12px;
  color: var(--console-text-secondary);
}
.muted {
  color: var(--console-text-secondary);
}
.nowrap {
  white-space: nowrap;
}
.pill {
  display: inline-flex;
  align-items: center;
  height: 22px;
  padding: 0 9px;
  border-radius: 6px;
  font-size: 12px;
}
.pill.success {
  background: var(--console-success-soft);
  color: var(--console-success);
}
.pill.info {
  background: var(--console-info-soft);
  color: var(--console-info);
}
.pill.warning {
  background: var(--console-warning-soft);
  color: var(--console-warning);
}
.pill.danger {
  background: var(--console-danger-soft);
  color: var(--console-danger);
}
.pill.neutral {
  background: var(--console-neutral-soft);
  color: var(--console-text-secondary);
}
.ops {
  display: flex;
  gap: 10px;
  align-items: center;
  color: var(--console-text-muted);
}
.ops a {
  color: var(--console-primary);
  cursor: pointer;
}

.table-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 14px 10px 2px;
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

.detail-panel {
  position: sticky;
  top: 12px;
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
.detail-head {
  padding-bottom: 14px;
  border-bottom: 1px solid var(--console-border);
}
.dh-title {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 18px;
  font-weight: 780;
}
.dh-sub {
  display: block;
  margin-top: 6px;
  color: var(--console-text-muted);
  font-size: 12px;
}
.detail-panel h4 {
  margin: 16px 0 12px;
  color: var(--console-text-secondary);
  font-size: 13px;
  font-weight: 600;
}
.fp {
  display: grid;
  gap: 10px;
  margin: 0;
}
.fp div {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
}
.fp dt {
  color: var(--console-text-muted);
  font-size: 12px;
}
.fp dd {
  margin: 0;
  color: var(--console-text-primary);
  font-size: 13px;
  text-align: right;
  overflow-wrap: anywhere;
}
.valid {
  display: grid;
  gap: 10px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.valid li {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
}
.valid span {
  color: var(--console-text-secondary);
}
.valid b {
  margin-left: auto;
  color: var(--console-text-primary);
  font-variant-numeric: tabular-nums;
}
.valid em {
  font-style: normal;
  font-size: 12px;
  min-width: 44px;
  text-align: right;
}
.up {
  color: var(--console-success);
}
.down {
  color: var(--console-danger);
}
.trend-mini {
  margin: 14px 0;
  padding: 12px;
  background: #fbfaf5;
  border: 1px solid var(--console-border);
  border-radius: 10px;
}
.tm-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  color: var(--console-text-secondary);
  font-size: 13px;
}
.tm-head a {
  color: var(--console-primary);
  cursor: pointer;
}
.tm-head small {
  color: var(--console-text-muted);
}
.detail-actions {
  display: grid;
  gap: 10px;
}

.trend-controls {
  display: flex;
  align-items: center;
  gap: 10px;
}
.seg {
  display: inline-flex;
  border: 1px solid var(--console-border-strong);
  border-radius: 8px;
  overflow: hidden;
}
.seg button {
  height: 32px;
  padding: 0 14px;
  border: 0;
  background: #fff;
  color: var(--console-text-secondary);
  font-size: 13px;
  cursor: pointer;
}
.seg button.on {
  background: var(--console-primary-soft);
  color: var(--console-primary);
  font-weight: 650;
}

.icon-btn {
  display: inline-grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border: 1px solid var(--console-border-strong);
  border-radius: 8px;
  background: #fff;
  color: var(--console-text-secondary);
  cursor: pointer;
}
select {
  height: 34px;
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
  height: 36px;
  padding: 0 15px;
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
.full {
  width: 100%;
}
.danger {
  color: var(--console-danger);
  border-color: var(--console-danger);
  background: var(--console-danger-soft);
}

@media (max-width: 1400px) {
  .hero {
    grid-template-columns: repeat(2, 1fr);
  }
  .main-grid {
    grid-template-columns: 1fr;
  }
  .detail-panel {
    position: static;
  }
}
@media (max-width: 900px) {
  .hero {
    grid-template-columns: 1fr;
  }
}
</style>
