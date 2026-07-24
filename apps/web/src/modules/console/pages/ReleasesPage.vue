<script setup lang="ts">
import { computed, ref } from "vue";

import ConsoleIcon from "@/modules/console/components/ConsoleIcon.vue";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

// 展示用静态数据（未接后端）。
type ReleaseStatus = "生效中" | "候选中" | "已发布";

interface ReleaseRow {
  id: string;
  desc: string;
  kbSnapshot: string;
  indexFingerprint: string;
  configHash: string;
  author: string;
  time: string;
  status: ReleaseStatus;
  dataset: string;
}

const heroCards = [
  { icon: "shield", tone: "success", label: "当前生效版本", value: "v2.3.0", badge: "生效中", badgeTone: "success" as const, lines: ["更新时间：2025-05-20 14:32", "发布人：admin"] },
  { icon: "flask", tone: "info", label: "候选版本", value: "v2.3.1-rc.1", badge: "候选中", badgeTone: "info" as const, lines: ["更新时间：2025-05-21 10:18", "发布人：zhangsan"] },
  { icon: "rocket", tone: "purple", label: "最近发布时间", value: "2025-05-21 10:18", badge: "", badgeTone: "neutral" as const, lines: ["版本：v2.3.1-rc.1", "发布人：zhangsan"] },
  { icon: "gauge", tone: "warning", label: "回滚风险", value: "低", badge: "", badgeTone: "neutral" as const, lines: ["与当前差异：3 项", "不兼容变更：0 项"] },
];

const timeline = [
  { version: "v2.3.0", status: "生效中" as ReleaseStatus, date: "2025-05-20 14:32", author: "admin" },
  { version: "v2.3.1-rc.1", status: "候选中" as ReleaseStatus, date: "2025-05-21 10:18", author: "zhangsan" },
  { version: "v2.2.1", status: "已发布" as ReleaseStatus, date: "2025-05-15 09:41", author: "lisi" },
  { version: "v2.2.0", status: "已发布" as ReleaseStatus, date: "2025-05-08 16:20", author: "wangwu" },
  { version: "v2.1.3", status: "已发布" as ReleaseStatus, date: "2025-04-28 11:05", author: "admin" },
];

const rows: ReleaseRow[] = [
  { id: "rel-20250521-001", desc: "优化金融问答检索效果，更新数据集并调整 Rerank 参数", kbSnapshot: "kb-snap-20250521-001", indexFingerprint: "idx-8f3a7d1c", configHash: "cfg-1a2b3c4d", author: "zhangsan", time: "2025-05-21 10:18", status: "候选中", dataset: "ds-v2.3.1" },
  { id: "rel-20250520-003", desc: "合并多源数据，修复权限过滤问题", kbSnapshot: "kb-snap-20250520-003", indexFingerprint: "idx-7c2d9e4b", configHash: "cfg-9f8e7d6c", author: "admin", time: "2025-05-20 14:32", status: "生效中", dataset: "ds-v2.3.0" },
  { id: "rel-20250515-002", desc: "更新知识库与索引，提升长文理解能力", kbSnapshot: "kb-snap-20250515-002", indexFingerprint: "idx-4b1e6a9f", configHash: "cfg-3c2b1a0f", author: "lisi", time: "2025-05-15 09:41", status: "已发布", dataset: "ds-v2.2.1" },
  { id: "rel-20250508-001", desc: "初始上线版本", kbSnapshot: "kb-snap-20250508-001", indexFingerprint: "idx-1a2b3c4d", configHash: "cfg-0a1b2c3d", author: "wangwu", time: "2025-05-08 16:20", status: "已发布", dataset: "ds-v2.2.0" },
  { id: "rel-20250428-002", desc: "修复召回漏斗异常问题", kbSnapshot: "kb-snap-20250428-002", indexFingerprint: "idx-9e8d7c6b", configHash: "cfg-5f4e3d2c", author: "admin", time: "2025-04-28 11:05", status: "已发布", dataset: "ds-v2.1.3" },
];

const selectedId = ref(rows[0].id);
const selected = computed(() => rows.find((row) => row.id === selectedId.value) ?? rows[0]);

const changeSummary = [
  { label: "新增", value: 2, tone: "success" },
  { label: "变更", value: 1, tone: "warning" },
  { label: "修复", value: 1, tone: "info" },
  { label: "删除", value: 0, tone: "danger" },
];

const changeNotes = [
  "新增金融领域数据源「Wind 行业研报」与「上市公司公告」",
  "调整 Rerank 模型参数：top_k=60 → 80，rerank_score_threshold=0.25 → 0.30",
  "优化权限过滤逻辑，修复跨部门数据的异常召回问题",
  "修复长文切分策略在表格场景下的段落丢失问题",
];

function statusTone(status: ReleaseStatus): "success" | "info" | "neutral" {
  if (status === "生效中") return "success";
  if (status === "候选中") return "info";
  return "neutral";
}
</script>

<template>
  <div>
    <ConsolePageHeader crumb="工作台" title="Release 管理" />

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

    <section class="panel">
      <div class="panel-title">
        <h3>版本时间线</h3>
        <button type="button" class="ghost">查看全部版本</button>
      </div>
      <ol class="timeline">
        <li v-for="step in timeline" :key="step.version">
          <div class="node">
            <span class="chip" :class="statusTone(step.status)">{{ step.version }}</span>
            <StatusBadge :tone="statusTone(step.status)">{{ step.status }}</StatusBadge>
          </div>
          <time>{{ step.date }}</time>
          <small>{{ step.author }}</small>
        </li>
      </ol>
    </section>

    <div class="main-grid">
      <section class="panel">
        <div class="panel-title"><h3>Release 记录</h3></div>
        <div class="table-scroll">
          <table>
            <thead>
              <tr>
                <th />
                <th class="left">Release ID</th>
                <th class="left">描述</th>
                <th class="left">知识库快照</th>
                <th class="left">索引指纹</th>
                <th class="left">配置哈希</th>
                <th class="left">发布人</th>
                <th class="left">发布时间</th>
                <th>状态</th>
                <th />
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in rows" :key="row.id" :class="{ active: row.id === selectedId }" @click="selectedId = row.id">
                <td class="radio"><span class="dot" :class="{ on: row.id === selectedId }" /></td>
                <td class="left mono">{{ row.id }}</td>
                <td class="left desc">{{ row.desc }}</td>
                <td class="left mono muted">{{ row.kbSnapshot }}</td>
                <td class="left mono muted">{{ row.indexFingerprint }}</td>
                <td class="left mono muted">{{ row.configHash }}</td>
                <td class="left">{{ row.author }}</td>
                <td class="left nowrap muted">{{ row.time }}</td>
                <td><StatusBadge :tone="statusTone(row.status)">{{ row.status }}</StatusBadge></td>
                <td class="kebab">⋮</td>
              </tr>
            </tbody>
          </table>
        </div>
        <footer class="table-foot">
          <span>共 12 条</span>
          <div class="pager">
            <AppSelect :options="[{ value: 10, label: '10 条/页' }]" size="small" fit aria-label="每页条数" />
            <button type="button" class="pg">‹</button>
            <button type="button" class="pg active">1</button>
            <button type="button" class="pg">2</button>
            <button type="button" class="pg">›</button>
            <span class="goto">前往 <input value="1"> 页</span>
          </div>
        </footer>
      </section>

      <aside class="panel detail-panel">
        <div class="panel-title">
          <h3>Release 详情：{{ selected.id }}</h3>
          <button type="button" class="x">×</button>
        </div>
        <div class="detail-section">
          <h4>基本信息</h4>
          <dl>
            <div><dt>Release ID</dt><dd class="mono">{{ selected.id }}</dd></div>
            <div><dt>状态</dt><dd><StatusBadge :tone="statusTone(selected.status)">{{ selected.status }}</StatusBadge></dd></div>
            <div><dt>发布时间</dt><dd>{{ selected.time }}</dd></div>
            <div><dt>发布人</dt><dd>{{ selected.author }}</dd></div>
            <div><dt>运行环境</dt><dd>生产</dd></div>
          </dl>
        </div>
        <div class="detail-section">
          <h4>关联版本</h4>
          <dl>
            <div><dt>知识库快照</dt><dd class="mono">{{ selected.kbSnapshot }}</dd></div>
            <div><dt>索引指纹</dt><dd class="mono">{{ selected.indexFingerprint }}</dd></div>
            <div><dt>数据集版本</dt><dd class="mono">{{ selected.dataset }}</dd></div>
            <div><dt>配置哈希</dt><dd class="mono">{{ selected.configHash }}</dd></div>
          </dl>
        </div>
        <div class="detail-section">
          <h4>操作</h4>
          <div class="detail-actions">
            <button type="button" class="ghost full">查看清单</button>
            <button type="button" class="ghost full accent">设为候选</button>
            <button type="button" class="ghost full danger">回滚到此版本</button>
          </div>
        </div>
      </aside>
    </div>

    <section class="panel notes-panel">
      <div class="panel-title"><h3>发布说明 / 变更摘要</h3></div>
      <div class="notes-grid">
        <div class="change-overview">
          <span class="ov-title">变更概览</span>
          <ul>
            <li v-for="item in changeSummary" :key="item.label">
              <span class="ov-dot" :class="item.tone" />{{ item.label }}
              <b>{{ item.value }} 项</b>
            </li>
          </ul>
        </div>
        <div class="change-detail">
          <span class="ov-title">详细说明</span>
          <ul>
            <li v-for="note in changeNotes" :key="note">{{ note }}</li>
          </ul>
          <p class="foot-note">更多变更详情可查看右侧「查看清单」。</p>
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
  font-size: 22px;
  font-weight: 780;
}
.hero-body p {
  margin: 2px 0;
  color: var(--console-text-muted);
  font-size: 12px;
}

.panel-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 16px;
}
.panel-title h3 {
  margin: 0;
  font-size: 17px;
  font-weight: 700;
}

.timeline {
  display: flex;
  gap: 8px;
  margin: 0;
  padding: 4px 0 2px;
  list-style: none;
  overflow-x: auto;
}
.timeline li {
  position: relative;
  flex: 1;
  min-width: 160px;
  padding-top: 6px;
}
.timeline li::before {
  content: "";
  position: absolute;
  top: 21px;
  left: 50%;
  right: -8px;
  height: 2px;
  background: var(--console-border-strong);
}
.timeline li:last-child::before {
  display: none;
}
.node {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.chip {
  display: inline-flex;
  align-items: center;
  height: 30px;
  padding: 0 12px;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 700;
  background: #fff;
  border: 1px solid var(--console-border-strong);
  color: var(--console-text-primary);
}
.chip.success {
  background: var(--console-success-soft);
  border-color: transparent;
  color: var(--console-success);
}
.chip.info {
  background: var(--console-info-soft);
  border-color: transparent;
  color: var(--console-info);
}
.timeline time {
  display: block;
  color: var(--console-text-secondary);
  font-size: 12px;
}
.timeline small {
  display: block;
  margin-top: 3px;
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
  text-align: left;
  white-space: nowrap;
  border-bottom: 1px solid var(--console-border);
}
tbody td {
  padding: 12px 10px;
  border-bottom: 1px solid var(--console-border);
  color: var(--console-text-primary);
  vertical-align: middle;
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
.mono {
  font-family: "Cascadia Mono", Consolas, monospace;
  font-size: 12px;
}
.muted {
  color: var(--console-text-secondary);
}
.desc {
  max-width: 220px;
}
.nowrap {
  white-space: nowrap;
}
.radio {
  width: 28px;
}
.dot {
  display: inline-block;
  width: 14px;
  height: 14px;
  border: 2px solid var(--console-border-strong);
  border-radius: 999px;
}
.dot.on {
  border-color: var(--console-primary);
  background:
    radial-gradient(circle, var(--console-primary) 0 4px, transparent 5px);
}
.kebab {
  color: var(--console-text-muted);
  text-align: center;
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
.detail-section {
  padding: 14px 0;
  border-top: 1px solid var(--console-border);
}
.detail-section:first-of-type {
  border-top: 0;
  padding-top: 0;
}
.detail-section h4 {
  margin: 0 0 12px;
  color: var(--console-text-secondary);
  font-size: 13px;
  font-weight: 600;
}
dl {
  display: grid;
  gap: 12px;
  margin: 0;
}
dl div {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
dt {
  color: var(--console-text-muted);
  font-size: 13px;
}
dd {
  margin: 0;
  color: var(--console-text-primary);
  font-size: 13px;
  text-align: right;
  overflow-wrap: anywhere;
}
.detail-actions {
  display: grid;
  gap: 10px;
}

.notes-panel {
  margin-top: var(--console-section-gap);
}
.notes-grid {
  display: grid;
  grid-template-columns: minmax(180px, 220px) minmax(0, 1fr);
  gap: 20px;
}
.ov-title {
  display: block;
  margin-bottom: 12px;
  color: var(--console-text-secondary);
  font-size: 13px;
  font-weight: 600;
}
.change-overview ul {
  display: grid;
  gap: 10px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.change-overview li {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--console-text-secondary);
  font-size: 13px;
}
.change-overview b {
  margin-left: auto;
  color: var(--console-text-primary);
}
.ov-dot {
  width: 8px;
  height: 8px;
  border-radius: 999px;
}
.ov-dot.success {
  background: var(--console-success);
}
.ov-dot.warning {
  background: var(--console-warning);
}
.ov-dot.info {
  background: var(--console-info);
}
.ov-dot.danger {
  background: var(--console-danger);
}
.change-detail ul {
  display: grid;
  gap: 8px;
  margin: 0;
  padding-left: 18px;
}
.change-detail li {
  color: var(--console-text-secondary);
  font-size: 13px;
  line-height: 1.6;
}
.foot-note {
  margin: 12px 0 0;
  color: var(--console-text-muted);
  font-size: 12px;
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
.ghost {
  height: 34px;
  padding: 0 14px;
  border-radius: 8px;
  border: 1px solid var(--console-border-strong);
  background: #fff;
  color: var(--console-text-secondary);
  font-size: 13px;
  font-weight: 650;
  cursor: pointer;
}
.ghost.full {
  width: 100%;
}
.ghost.accent {
  color: var(--console-info);
  border-color: var(--console-info);
  background: var(--console-info-soft);
}
.ghost.danger {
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
  .hero,
  .notes-grid {
    grid-template-columns: 1fr;
  }
}
</style>
