<script setup lang="ts">
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import MetricCard from "@/modules/console/components/MetricCard.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

const roles = [
  { name: "管理员", type: "内置", count: "4 个策略" },
  { name: "业务用户", type: "内置", count: "3 个策略" },
  { name: "访客", type: "内置", count: "2 个策略" },
  { name: "审计员", type: "内置", count: "3 个策略" },
];

const modules = ["知识库", "数据源", "数据集", "文档与版本", "查询服务", "导出", "系统管理"];
const permissions = [
  { name: "权限说明", cells: ["查看/管理知识库", "连接/管理数据源", "查看/创建数据集", "查看/管理版本", "发起/查看查询", "导出数据", "平台配置管理"] },
  { name: "查看", cells: ["allow", "allow", "allow", "allow", "allow", "allow", "allow"] },
  { name: "创建", cells: ["allow", "allow", "allow", "allow", "allow", "allow", "deny"] },
  { name: "编辑", cells: ["allow", "allow", "allow", "allow", "allow", "allow", "deny"] },
  { name: "删除", cells: ["partial", "partial", "partial", "partial", "deny", "deny", "deny"] },
  { name: "导出", cells: ["allow", "allow", "partial", "partial", "partial", "partial", "deny"] },
  { name: "管理权限", cells: ["partial", "partial", "partial", "partial", "partial", "partial", "allow"] },
];
</script>

<template>
  <div class="policies-page">
    <ConsolePageHeader
      crumb="工作台"
      title="权限策略"
      subtitle="通过角色与策略管理数据访问权限，支持细粒度控制到数据行与字段级别，保障数据安全合规。"
    >
      <template #actions>
        <button class="ghost-btn" type="button">查看审计</button>
        <button class="primary-btn" type="button">新增策略 +</button>
      </template>
    </ConsolePageHeader>

    <section class="metric-grid">
      <MetricCard icon="user" label="角色数" value="4" delta="较上周 1" tone="success" />
      <MetricCard icon="file" label="策略数" value="12" delta="较上周 2" tone="blue" />
      <MetricCard icon="shield" label="受保护数据源" value="8" delta="较上月 1" tone="success" />
      <MetricCard icon="bug" label="本周拒绝次数" value="23" delta="较上周 -18.9%" tone="danger" />
    </section>

    <section class="matrix-layout">
      <aside class="panel role-list">
        <header>
          <strong>角色列表</strong>
          <button type="button">＋</button>
        </header>
        <input placeholder="搜索角色">
        <button
          v-for="(role, index) in roles"
          :key="role.name"
          class="role-item"
          :class="{ active: index === 0 }"
          type="button"
        >
          <span class="avatar">♙</span>
          <span><b>{{ role.name }}</b><small>{{ role.count }}</small></span>
          <StatusBadge tone="success">{{ role.type }}</StatusBadge>
        </button>
      </aside>

      <main class="panel matrix-panel">
        <header>
          <div>
            <h3>管理员 <StatusBadge tone="neutral">内置角色</StatusBadge></h3>
            <p>拥有平台全部权限，可管理角色、数据源、知识库及系统配置。</p>
          </div>
          <div class="actions">
            <button class="ghost-btn" type="button">编辑角色</button>
            <button class="primary-btn" type="button">保存修改</button>
          </div>
        </header>
        <div class="legend"><span class="ok">✓</span> 全部允许 <span class="mid">−</span> 部分允许 <span class="no">×</span> 全部拒绝</div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>模块</th><th v-for="module in modules" :key="module">{{ module }}</th></tr>
            </thead>
            <tbody>
              <tr v-for="row in permissions" :key="row.name">
                <td>{{ row.name }}</td>
                <td v-for="(cell, index) in row.cells" :key="`${row.name}-${index}`">
                  <template v-if="row.name === '权限说明'">{{ cell }}</template>
                  <span v-else class="mark" :class="cell">{{ cell === "allow" ? "✓" : cell === "partial" ? "−" : "×" }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </main>
    </section>

    <section class="policy-cards">
      <article class="panel">
        <header><h3>数据行过滤策略</h3><button type="button">＋ 新增</button></header>
        <div class="tag-row"><b>默认策略</b><StatusBadge tone="success">生效中</StatusBadge><span>优先级 1</span></div>
        <pre>region IN ('华东', '华南')
AND tenant_id = CURRENT_USER_TENANT()</pre>
        <p>适用数据源　<span>客户数据源</span><span>销售数据源</span><span>+3</span></p>
      </article>

      <article class="panel">
        <header><h3>字段脱敏策略</h3><button type="button">＋ 新增</button></header>
        <table>
          <tbody>
            <tr><td>mobile</td><td>手机号脱敏</td><td>138****5678</td></tr>
            <tr><td>email</td><td>邮箱脱敏</td><td>a***@example.com</td></tr>
            <tr><td>id_card</td><td>身份证脱敏</td><td>370***********1234</td></tr>
            <tr><td>salary</td><td>数值区间化</td><td>10K~20K</td></tr>
          </tbody>
        </table>
      </article>

      <article class="panel">
        <header><h3>可访问知识库</h3><button type="button">＋ 添加</button></header>
        <p class="access"><span>✓</span> 产品知识库 <b>完整访问</b></p>
        <p class="access"><span>✓</span> 销售知识库 <b>完整访问</b></p>
        <p class="access"><span>✓</span> 财务知识库 <b>只读</b></p>
        <p class="access"><span>✓</span> 人事知识库 <b>只读</b></p>
        <select><option>未授权知识库 (2)</option></select>
      </article>

      <article class="panel">
        <header><h3>审计范围</h3><button type="button">＋ 编辑</button></header>
        <dl>
          <dt>操作类型</dt><dd>全部操作</dd>
          <dt>数据范围</dt><dd>所有可访问数据源</dd>
          <dt>保留时长</dt><dd>180 天</dd>
          <dt>实时告警</dt><dd>已启用</dd>
          <dt>接收人</dt><dd><span>A</span><span>L</span><span>+2</span></dd>
        </dl>
      </article>
    </section>
  </div>
</template>

<style scoped>
.policies-page { display: grid; gap: var(--console-section-gap); }
.metric-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--console-section-gap); }
.panel {
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
  padding: 16px;
  min-width: 0;
}
.ghost-btn, .primary-btn, .role-list header button, .policy-cards button {
  height: 34px;
  border-radius: 8px;
  padding: 0 13px;
  border: 1px solid var(--console-border);
  font-weight: 700;
}
.primary-btn { color: white; background: var(--console-primary); border-color: var(--console-primary); }
.ghost-btn, .policy-cards button, .role-list header button { background: #fffefa; color: var(--console-text-primary); }
input, select {
  height: 34px;
  border: 1px solid var(--console-border);
  border-radius: 8px;
  padding: 0 10px;
  background: #fffefa;
}
.matrix-layout { display: grid; grid-template-columns: 280px minmax(0, 1fr); gap: var(--console-section-gap); }
.role-list { display: grid; align-content: start; gap: 10px; }
.role-list header, .matrix-panel header, .policy-cards header { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
.role-item {
  display: grid;
  grid-template-columns: 36px 1fr auto;
  gap: 10px;
  align-items: center;
  padding: 12px;
  border: 1px solid var(--console-border);
  border-radius: 8px;
  background: #fffefa;
  text-align: left;
}
.role-item.active { border-color: rgba(47, 109, 85, 0.45); background: linear-gradient(90deg, var(--console-primary-soft), #fffefa); }
.avatar { display: grid; place-items: center; width: 32px; height: 32px; border-radius: 8px; background: var(--console-primary-soft); color: var(--console-primary); }
.role-item small { display: block; margin-top: 4px; color: var(--console-text-secondary); }
h3 { margin: 0; font-size: 16px; }
.matrix-panel p { margin: 6px 0 0; color: var(--console-text-secondary); }
.legend { display: flex; justify-content: flex-end; gap: 18px; margin: 12px 0; color: var(--console-text-secondary); }
.ok, .mid, .no, .mark { display: inline-grid; place-items: center; width: 22px; height: 22px; border-radius: 50%; font-weight: 800; }
.ok, .allow { background: var(--console-success-soft); color: var(--console-success); }
.mid, .partial { background: var(--console-neutral-soft); color: var(--console-neutral); }
.no, .deny { background: var(--console-danger-soft); color: var(--console-danger); }
.table-wrap { overflow-x: auto; border: 1px solid var(--console-border); border-radius: 8px; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { padding: 12px; border-bottom: 1px solid var(--console-border); text-align: center; white-space: nowrap; }
th:first-child, td:first-child { text-align: left; font-weight: 700; }
thead { background: #faf8f2; }
.policy-cards { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--console-section-gap); }
.tag-row { display: flex; align-items: center; gap: 8px; padding: 10px; border: 1px solid var(--console-border); border-radius: 8px; background: #fffefa; }
pre { margin: 12px 0; padding: 12px; border-radius: 8px; background: #f8f5ed; color: var(--console-text-secondary); white-space: pre-wrap; }
.policy-cards p { color: var(--console-text-secondary); }
.policy-cards p span, dd span { display: inline-flex; margin-left: 6px; padding: 3px 8px; border-radius: 999px; background: var(--console-neutral-soft); color: var(--console-text-secondary); }
.access { display: flex; justify-content: space-between; border-bottom: 1px solid var(--console-border); padding: 8px 0; }
.access span { color: var(--console-success); background: transparent; }
dl { display: grid; grid-template-columns: 80px 1fr; gap: 12px; }
dt { color: var(--console-text-secondary); }
dd { margin: 0; font-weight: 650; }
@media (max-width: 1320px) {
  .metric-grid, .policy-cards, .matrix-layout { grid-template-columns: 1fr; }
}
</style>
