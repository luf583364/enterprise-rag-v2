<script setup lang="ts">
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import MetricCard from "@/modules/console/components/MetricCard.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

interface DictionaryGroup {
  name: string;
  count: number;
}

interface DictionaryEntry {
  code: string;
  name: string;
  type: string;
  summary: string;
  source: string;
  updatedAt: string;
  status: "published" | "review";
}

const groups: DictionaryGroup[] = [
  { name: "全部分组", count: 156 },
  { name: "客户与组织", count: 24 },
  { name: "产品与物料", count: 18 },
  { name: "销售与订单", count: 19 },
  { name: "财务与结算", count: 15 },
  { name: "人力资源", count: 10 },
  { name: "项目与合同", count: 12 },
  { name: "设备与资产", count: 9 },
  { name: "质量与检测", count: 6 },
  { name: "供应链与采购", count: 11 },
  { name: "通用基础", count: 8 },
  { name: "其他", count: 4 },
];

const entries: DictionaryEntry[] = [
  { code: "CUST_TYPE", name: "客户类型", type: "枚举型", summary: "5 个枚举值", source: "CRM", updatedAt: "2026-07-08 10:24:31", status: "published" },
  { code: "ORDER_STATUS", name: "订单状态", type: "枚举型", summary: "7 个枚举值", source: "OMS", updatedAt: "2026-07-08 09:15:22", status: "published" },
  { code: "PAY_METHOD", name: "支付方式", type: "枚举型", summary: "6 个枚举值", source: "FMS", updatedAt: "2026-07-07 16:44:08", status: "published" },
  { code: "PRODUCT_CATEGORY", name: "产品大类", type: "树形字典", summary: "12 个节点", source: "PDM", updatedAt: "2026-07-07 14:12:33", status: "published" },
  { code: "YES_NO", name: "是/否标识", type: "枚举型", summary: "2 个枚举值", source: "通用基础", updatedAt: "2026-07-07 11:05:18", status: "published" },
  { code: "GENDER", name: "性别", type: "枚举型", summary: "3 个枚举值", source: "HR", updatedAt: "2026-07-06 17:32:09", status: "published" },
  { code: "INVOICE_TYPE", name: "发票类型", type: "枚举型", summary: "4 个枚举值", source: "FMS", updatedAt: "2026-07-06 15:20:41", status: "review" },
  { code: "DELIVERY_METHOD", name: "配送方式", type: "枚举型", summary: "5 个枚举值", source: "WMS", updatedAt: "2026-07-06 10:08:55", status: "published" },
];

const enumValues = [
  ["01", "个人客户", "以自然人身份进行交易", "启用", "1"],
  ["02", "企业客户", "具备营业执照的企业客户", "启用", "2"],
  ["03", "政府客户", "各级政府及事业单位客户", "启用", "3"],
  ["04", "渠道客户", "代理商、分销商等渠道合作方", "启用", "4"],
  ["05", "其他客户", "其他特殊类型客户", "启用", "5"],
];
</script>

<template>
  <div class="dict-page">
    <ConsolePageHeader
      title="数字字典"
      subtitle="统一管理企业业务数据的标准定义，保障数据一致性与语义准确性。"
    >
      <template #actions>
        <button class="primary-btn" type="button">新建字典 +</button>
      </template>
    </ConsolePageHeader>

    <section class="filter-row" aria-label="字典筛选">
      <input value="" placeholder="搜索字段编码/名称/说明">
      <AppSelect :options="[{ value: 'all', label: '全部分类' }]" size="small" aria-label="分类" />
      <AppSelect :options="[{ value: 'all', label: '全部状态' }]" size="small" aria-label="状态" />
      <button type="button" class="ghost-btn">重置</button>
    </section>

    <section class="metric-grid">
      <MetricCard icon="dictionary" label="字典总数" value="156" delta="较昨日 3" tone="success" />
      <MetricCard icon="layers" label="条目总数" value="8,742" delta="较昨日 128" tone="blue" />
      <MetricCard icon="bell" label="最近更新" value="2026-07-08" delta="更新人：admin" tone="warning" />
      <MetricCard icon="shield" label="待审核" value="12" delta="较昨日 2" tone="purple" />
    </section>

    <section class="workspace-grid">
      <aside class="group-card">
        <header>
          <strong>字典分组</strong>
          <span>＋</span>
        </header>
        <input placeholder="搜索分组名称">
        <button
          v-for="(group, index) in groups"
          :key="group.name"
          class="group-item"
          :class="{ active: index === 0 }"
          type="button"
        >
          <span>{{ group.name }}</span>
          <b>{{ group.count }}</b>
        </button>
      </aside>

      <main class="dict-main">
        <section class="list-card">
          <header class="card-head">
            <strong>字典列表 <span>（共 156 项）</span></strong>
            <div class="card-tools">
              <button type="button">刷新</button>
              <button type="button">设置</button>
            </div>
          </header>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th />
                  <th>字段编码</th>
                  <th>显示名称</th>
                  <th>字典类型</th>
                  <th>枚举值/说明</th>
                  <th>来源系统</th>
                  <th>更新时间</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(entry, index) in entries" :key="entry.code" :class="{ selected: index === 0 }">
                  <td><input type="checkbox" :checked="index === 0"></td>
                  <td class="mono">{{ entry.code }}</td>
                  <td>{{ entry.name }}</td>
                  <td>{{ entry.type }}</td>
                  <td>{{ entry.summary }}</td>
                  <td>{{ entry.source }}</td>
                  <td>{{ entry.updatedAt }}</td>
                  <td>
                    <StatusBadge :tone="entry.status === 'published' ? 'success' : 'warning'">
                      {{ entry.status === "published" ? "已发布" : "待审核" }}
                    </StatusBadge>
                  </td>
                  <td class="actions">查看　编辑　...</td>
                </tr>
              </tbody>
            </table>
          </div>
          <footer class="pager">共 156 条　20 条/页　‹　1　2　3　4　5　...　8　›　前往 1 页</footer>
        </section>

        <section class="detail-grid">
          <article class="detail-card">
            <h3>CUST_TYPE（客户类型）</h3>
            <dl class="meta-grid">
              <div><dt>字段编码</dt><dd>CUST_TYPE</dd></div>
              <div><dt>状态</dt><dd class="ok">已启用</dd></div>
              <div><dt>显示名称</dt><dd>客户类型</dd></div>
              <div><dt>更新时间</dt><dd>2026-07-08 10:24:31</dd></div>
              <div><dt>所属分组</dt><dd>客户与组织</dd></div>
              <div><dt>版本</dt><dd>v1.3</dd></div>
              <div><dt>来源系统</dt><dd>CRM</dd></div>
              <div><dt>标签</dt><dd>客户、分类、CRM</dd></div>
            </dl>
            <p>用于区分客户在企业中的业务角色与类型，支持客户分层与精细化运营。</p>
          </article>

          <article class="values-card">
            <h3>枚举值（5）</h3>
            <table>
              <thead><tr><th>编码</th><th>名称</th><th>说明</th><th>启用状态</th><th>排序</th></tr></thead>
              <tbody>
                <tr v-for="row in enumValues" :key="row[0]">
                  <td>{{ row[0] }}</td>
                  <td>{{ row[1] }}</td>
                  <td>{{ row[2] }}</td>
                  <td class="ok">启用</td>
                  <td>{{ row[4] }}</td>
                </tr>
              </tbody>
            </table>
          </article>

          <article class="usage-card">
            <h3>使用说明</h3>
            <p>本字典用于客户主数据、订单、合同、发票等业务场景，请在新增或维护客户信息时使用标准枚举值。</p>
            <h3>引用情况</h3>
            <dl>
              <div><dt>引用表</dt><dd>23 个</dd></div>
              <div><dt>引用字段</dt><dd>47 个</dd></div>
              <div><dt>最近引用</dt><dd>2026-07-08 09:59:12</dd></div>
            </dl>
          </article>
        </section>
      </main>
    </section>
  </div>
</template>

<style scoped>
.dict-page {
  display: grid;
  gap: var(--console-section-gap);
}

.filter-row,
.metric-grid,
.workspace-grid,
.detail-grid {
  display: grid;
  gap: var(--console-section-gap);
}

.filter-row {
  grid-template-columns: minmax(280px, 1fr) 160px 150px auto;
  align-items: center;
}

input,
select,
button {
  height: 36px;
  border: 1px solid var(--console-border-strong);
  border-radius: 8px;
  background: #fff;
  color: var(--console-text-primary);
  padding: 0 12px;
  font: inherit;
}

.primary-btn {
  border: 0;
  background: var(--console-primary);
  color: #fff;
  font-weight: 750;
}

.ghost-btn {
  background: #fff;
  color: var(--console-text-secondary);
}

.metric-grid {
  grid-template-columns: repeat(4, minmax(0, 1fr));
}

.workspace-grid {
  grid-template-columns: 260px minmax(0, 1fr);
  align-items: start;
}

.group-card,
.list-card,
.detail-card,
.values-card,
.usage-card {
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  background: var(--console-card-bg);
  box-shadow: var(--console-card-shadow-soft);
}

.group-card {
  display: grid;
  gap: 6px;
  padding: 14px;
}

.group-card header,
.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.group-card header {
  margin-bottom: 6px;
}

.group-item {
  display: flex;
  justify-content: space-between;
  border: 0;
  background: transparent;
  color: var(--console-text-secondary);
  text-align: left;
}

.group-item.active {
  background: var(--console-primary-soft);
  color: var(--console-primary);
  font-weight: 750;
  box-shadow: inset 3px 0 0 var(--console-primary);
}

.dict-main {
  display: grid;
  gap: var(--console-section-gap);
  min-width: 0;
}

.list-card {
  overflow: hidden;
}

.card-head {
  min-height: 48px;
  padding: 0 16px;
  border-bottom: 1px solid var(--console-border);
}

.card-head span {
  color: var(--console-text-muted);
  font-weight: 500;
}

.card-tools {
  display: flex;
  gap: 8px;
}

.card-tools button {
  width: 36px;
  padding: 0;
  color: var(--console-text-secondary);
}

.table-wrap {
  overflow: auto;
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

th,
td {
  border-bottom: 1px solid var(--console-border);
  padding: 11px 12px;
  text-align: left;
  white-space: nowrap;
}

th {
  color: var(--console-text-secondary);
  background: #fbfaf5;
  font-weight: 650;
}

tbody tr.selected,
tbody tr:hover {
  background: #f1f7f4;
}

.mono {
  font-family: "Cascadia Mono", Consolas, monospace;
}

.actions {
  color: var(--console-primary);
  font-weight: 650;
}

.pager {
  min-height: 46px;
  color: var(--console-text-secondary);
  padding: 13px 16px;
  text-align: right;
}

.detail-grid {
  grid-template-columns: 1fr 1.25fr 0.7fr;
}

.detail-card,
.values-card,
.usage-card {
  padding: 18px;
}

h3 {
  margin: 0 0 14px;
  color: var(--console-text-primary);
  font-size: 16px;
}

.meta-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px 18px;
  margin: 0 0 14px;
}

dt {
  color: var(--console-text-muted);
  font-size: 12px;
}

dd {
  margin: 3px 0 0;
  color: var(--console-text-primary);
  font-weight: 650;
}

.ok {
  color: var(--console-success);
}

.detail-card p,
.usage-card p {
  margin: 0;
  color: var(--console-text-secondary);
  line-height: 1.7;
}

.usage-card dl {
  display: grid;
  gap: 12px;
  margin: 18px 0 0;
}

.usage-card dl div {
  display: flex;
  justify-content: space-between;
  gap: 12px;
}

@media (max-width: 1280px) {
  .metric-grid,
  .detail-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .workspace-grid {
    grid-template-columns: 220px minmax(0, 1fr);
  }
}
</style>
