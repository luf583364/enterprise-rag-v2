<script setup lang="ts">
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";
</script>

<template>
  <div class="dict-page">
    <ConsolePageHeader
      title="数据字典"
      subtitle="统一的数据定义治理入口将在完成运行时合同和权限边界后开放。"
    >
      <template #actions>
        <StatusBadge tone="warning">规划中</StatusBadge>
      </template>
    </ConsolePageHeader>

    <section
      class="capability-state"
      role="status"
      aria-live="polite"
      aria-labelledby="dictionary-capability-title"
    >
      <header class="state-intro">
        <span class="state-kicker">PLANNED CAPABILITY</span>
        <h2 id="dictionary-capability-title">数据字典尚未接入运行时</h2>
        <p>
          当前页面未连接真实的数据字典服务。为避免把示例条目误认为企业生产数据，
          字典统计、分组、详情和维护操作暂不展示。
        </p>
      </header>

      <dl class="state-facts" aria-label="当前接入状态">
        <div>
          <dt>数据来源</dt>
          <dd>未连接字典 API</dd>
        </div>
        <div>
          <dt>运行时状态</dt>
          <dd>本页面不读取或修改运行时数据</dd>
        </div>
        <div>
          <dt>可用操作</dt>
          <dd>暂无</dd>
        </div>
      </dl>

      <section class="readiness" aria-labelledby="dictionary-readiness-title">
        <div>
          <span>接入边界</span>
          <h3 id="dictionary-readiness-title">满足以下条件后再开放管理能力</h3>
        </div>
        <ul>
          <li>确定版本化的数据字典读取与维护合同</li>
          <li>接入权限校验、变更审计与失败回滚</li>
          <li>补齐加载、空数据、错误和权限不足状态</li>
        </ul>
      </section>
    </section>
  </div>
</template>

<style scoped>
.dict-page {
  display: grid;
  gap: var(--console-section-gap);
}

.capability-state {
  min-height: 520px;
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  background:
    radial-gradient(circle at 92% 8%, rgba(47, 109, 85, 0.09), transparent 28%),
    var(--console-card-bg);
  box-shadow: var(--console-card-shadow-soft);
  overflow: hidden;
}

.state-intro {
  max-width: 820px;
  padding: clamp(34px, 5vw, 64px);
}

.state-kicker {
  display: block;
  margin-bottom: 14px;
  color: var(--console-primary);
  font-size: 11px;
  font-weight: 800;
  letter-spacing: 0.13em;
}

h2,
h3,
p,
dl {
  margin: 0;
}

h2 {
  color: var(--console-text-primary);
  font-size: clamp(26px, 3vw, 38px);
  line-height: 1.2;
}

.state-intro p {
  max-width: 720px;
  margin-top: 18px;
  color: var(--console-text-secondary);
  font-size: 15px;
  line-height: 1.8;
}

.state-facts {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  border-top: 1px solid var(--console-border);
  border-bottom: 1px solid var(--console-border);
  background: rgba(248, 247, 242, 0.68);
}

.state-facts div {
  min-height: 112px;
  padding: 24px clamp(22px, 3vw, 36px);
}

.state-facts div + div {
  border-left: 1px solid var(--console-border);
}

dt,
.readiness span {
  color: var(--console-text-muted);
  font-size: 12px;
  font-weight: 650;
}

dd {
  margin: 8px 0 0;
  color: var(--console-text-primary);
  font-weight: 700;
  line-height: 1.55;
}

.readiness {
  display: grid;
  grid-template-columns: minmax(220px, 0.72fr) minmax(0, 1.28fr);
  gap: 36px;
  align-items: start;
  padding: 30px clamp(22px, 4vw, 48px) 36px;
}

.readiness h3 {
  margin-top: 7px;
  color: var(--console-text-primary);
  font-size: 17px;
  line-height: 1.45;
}

.readiness ul {
  display: grid;
  gap: 11px;
  margin: 0;
  color: var(--console-text-secondary);
  padding-left: 20px;
  line-height: 1.65;
}

@media (max-width: 880px) {
  .state-facts,
  .readiness {
    grid-template-columns: 1fr;
  }

  .state-facts div + div {
    border-top: 1px solid var(--console-border);
    border-left: 0;
  }
}
</style>
