<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import { getPolicies, isConsoleApiError } from "@/modules/console/api";
import type { PageState, PoliciesPayload, PolicyRoleSummary } from "@/modules/console/api/types";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import MetricCard from "@/modules/console/components/MetricCard.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

const payload = ref<PoliciesPayload | null>(null);
const pageState = ref<PageState>("loading");
const errorMessage = ref("");
const selectedRole = ref("");
const roleSearch = ref("");

const roles = computed(() => payload.value?.roles ?? []);
const visibleRoles = computed(() => {
  const keyword = roleSearch.value.trim().toLowerCase();
  if (!keyword) return roles.value;
  return roles.value.filter(
    (role) => role.label.toLowerCase().includes(keyword) || role.role.includes(keyword),
  );
});
const activeRole = computed<PolicyRoleSummary | null>(
  () => roles.value.find((role) => role.role === selectedRole.value) ?? roles.value[0] ?? null,
);

// The enforced model is per-governed-query, not a module x operation grid:
// one row per catalog entry, carrying the row/field rules that actually apply
// to the selected role.
const roleMatrix = computed(() => {
  const current = activeRole.value;
  const data = payload.value;
  if (!current || !data) return [];
  const queryIds = [
    ...new Set([
      ...data.rowFilters.map((item) => item.queryId),
      ...data.fieldPolicies.map((item) => item.queryId),
    ]),
  ];
  return queryIds.map((queryId) => {
    const rowFilter = data.rowFilters.find(
      (item) => item.queryId === queryId && item.column === current.role,
    );
    const restricted = data.fieldPolicies.filter(
      (item) =>
        item.queryId === queryId &&
        item.kind === "role_restricted" &&
        item.roles.includes(current.role),
    );
    const masked = data.fieldPolicies.filter(
      (item) => item.queryId === queryId && item.kind === "masked",
    );
    const datasource =
      data.rowFilters.find((item) => item.queryId === queryId)?.datasource ??
      data.fieldPolicies.find((item) => item.queryId === queryId)?.datasource ??
      "";
    return {
      queryId,
      datasource,
      rowFilter: rowFilter?.expression ?? "",
      restrictedFields: restricted.map((item) => item.field),
      maskedFields: masked.map((item) => item.field),
    };
  });
});

const maskedFields = computed(() =>
  (payload.value?.fieldPolicies ?? []).filter((item) => item.kind === "masked"),
);

onMounted(load);

async function load(): Promise<void> {
  pageState.value = "loading";
  errorMessage.value = "";
  try {
    payload.value = await getPolicies();
    selectedRole.value = payload.value.roles[0]?.role ?? "";
    pageState.value = payload.value.roles.length ? "ready" : "empty";
  } catch (error) {
    pageState.value =
      isConsoleApiError(error) && error.kind === "permission-denied" ? "permission-denied" : "error";
    errorMessage.value = error instanceof Error ? error.message : "加载权限策略失败。";
  }
}
</script>

<template>
  <div class="policies-page">
    <ConsolePageHeader
      crumb="工作台"
      title="权限策略"
      subtitle="通过角色与策略管理数据访问权限，支持细粒度控制到数据行与字段级别，保障数据安全合规。"
    >
      <template #actions>
        <ConsoleRefreshButton :loading="pageState === 'loading'" @refresh="load" />
      </template>
    </ConsolePageHeader>

    <section v-if="pageState === 'loading'" class="state-panel">加载权限策略...</section>
    <section v-else-if="pageState === 'permission-denied'" class="state-panel">
      仅管理员可查看权限策略。
    </section>
    <section v-else-if="pageState === 'error'" class="state-panel error">
      <strong>权限策略接口不可用</strong>
      <span>{{ errorMessage }}</span>
      <ConsoleRefreshButton label="重试" @refresh="load" />
    </section>

    <template v-else-if="payload">
      <section class="metric-grid">
        <MetricCard
          icon="user"
          label="角色数"
          :value="String(payload.overview.roleCount)"
          delta="内置角色，由代码强制"
          tone="success"
        />
        <MetricCard
          icon="file"
          label="策略数"
          :value="String(payload.overview.policyCount)"
          delta="行过滤 + 字段规则"
          tone="blue"
        />
        <MetricCard
          icon="shield"
          label="受保护数据源"
          :value="String(payload.overview.protectedDatasourceCount)"
          delta="受管查询目录覆盖"
          tone="success"
        />
        <MetricCard
          icon="bug"
          label="拒绝次数"
          :value="String(payload.overview.deniedRecentCount)"
          :delta="`近 ${payload.overview.deniedWindowDays} 天审计`"
          tone="danger"
        />
      </section>

      <section class="matrix-layout">
        <aside class="panel role-list">
          <header>
            <strong>角色列表</strong>
          </header>
          <input v-model="roleSearch" placeholder="搜索角色">
          <button
            v-for="role in visibleRoles"
            :key="role.role"
            class="role-item"
            :class="{ active: activeRole?.role === role.role }"
            type="button"
            @click="selectedRole = role.role"
          >
            <span class="avatar">{{ role.label.slice(0, 1) }}</span>
            <span>
              <b>{{ role.label }}</b>
              <small>{{ role.allowedQueryCount }} 个可执行查询 · {{ role.activeUserCount }} 人在用</small>
            </span>
            <StatusBadge tone="success">内置</StatusBadge>
          </button>
          <p v-if="!visibleRoles.length" class="empty-hint">没有匹配的角色。</p>
        </aside>

        <main v-if="activeRole" class="panel matrix-panel">
          <header>
            <div>
              <h3>{{ activeRole.label }} <StatusBadge tone="neutral">内置角色</StatusBadge></h3>
              <p>
                共 {{ activeRole.userCount }} 个账号（{{ activeRole.activeUserCount }} 个启用），
                可执行 {{ activeRole.allowedQueryCount }} 个受管查询，
                受 {{ activeRole.restrictedFieldCount }} 项字段限制。
              </p>
            </div>
          </header>
          <div class="legend">
            角色由代码强制（内置三角色），此处为只读投影；受管查询目录的变更走配置评审。
          </div>
          <div class="table-wrap">
            <table v-if="roleMatrix.length" class="matrix-table">
              <colgroup>
                <col class="query-column">
                <col class="datasource-column">
                <col class="filter-column">
                <col class="field-column">
                <col class="field-column">
              </colgroup>
              <thead>
                <tr>
                  <th>受管查询</th><th>数据源</th><th>行级过滤</th><th>字段限制</th><th>脱敏字段</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in roleMatrix" :key="row.queryId">
                  <td>{{ row.queryId }}</td>
                  <td>{{ row.datasource || "-" }}</td>
                  <td>
                    <code v-if="row.rowFilter">{{ row.rowFilter }}</code>
                    <span v-else class="mark allow">✓ 无限制</span>
                  </td>
                  <td class="field-cell">
                    <div v-if="row.restrictedFields.length" class="restricted-field-list">
                      <span class="field-prefix">仅</span>
                      <ul class="field-list" aria-label="受限字段">
                        <li v-for="field in row.restrictedFields" :key="field" class="field-chip">
                          {{ field }}
                        </li>
                      </ul>
                    </div>
                    <span v-else class="mark allow">✓ 全部字段</span>
                  </td>
                  <td class="field-cell">
                    <ul v-if="row.maskedFields.length" class="field-list" aria-label="脱敏字段">
                      <li v-for="field in row.maskedFields" :key="field" class="field-chip">
                        {{ field }}
                      </li>
                    </ul>
                    <span v-else>-</span>
                  </td>
                </tr>
              </tbody>
            </table>
            <p v-else class="empty-hint">当前受管查询目录未配置行级或字段级策略。</p>
          </div>
        </main>
      </section>

      <section class="policy-cards">
        <article class="panel">
          <header><h3>数据行过滤策略</h3></header>
          <template v-if="payload.rowFilters.length">
            <div
              v-for="item in payload.rowFilters"
              :key="`${item.queryId}-${item.column}`"
              class="filter-item"
            >
              <div class="tag-row">
                <b>{{ item.queryId }}</b>
                <StatusBadge tone="success">生效中</StatusBadge>
                <span>角色 {{ item.column }}</span>
              </div>
              <pre>{{ item.expression }}</pre>
              <p>适用数据源　<span>{{ item.datasource }}</span></p>
            </div>
          </template>
          <p v-else class="empty-hint">受管查询目录当前未启用行过滤策略。</p>
        </article>

        <article class="panel mask-policy-card">
          <header><h3>字段脱敏策略</h3></header>
          <table v-if="maskedFields.length" class="mask-policy-table">
            <caption class="sr-only">字段脱敏策略明细</caption>
            <colgroup>
              <col class="mask-field-column">
              <col class="mask-state-column">
              <col class="mask-query-column">
            </colgroup>
            <tbody>
              <tr v-for="item in maskedFields" :key="`${item.queryId}-${item.field}`">
                <td class="mask-field-cell">
                  <code class="mask-field-name" :title="item.field">{{ item.field }}</code>
                </td>
                <td class="mask-state-cell">
                  <span class="mask-state">结果脱敏</span>
                </td>
                <td class="mask-query-cell">
                  <code class="mask-query-name" :title="item.queryId">{{ item.queryId }}</code>
                </td>
              </tr>
            </tbody>
          </table>
          <p v-else class="empty-hint">受管查询目录当前未标记敏感字段。</p>
        </article>

        <article class="panel">
          <header><h3>受保护数据源</h3></header>
          <p v-for="item in payload.datasources" :key="item.name" class="access">
            <span>✓</span> {{ item.name }} <b>{{ item.dialect }} · {{ item.status }}</b>
          </p>
          <p v-if="!payload.datasources.length" class="empty-hint">未配置受管数据源。</p>
        </article>

        <article class="panel">
          <header><h3>可访问知识库 / 审计范围</h3></header>
          <p class="empty-hint">
            按角色划分知识库访问范围、以及可配置的审计留存与告警，都需要新的后端能力（知识库 ACL
            表、审计保留策略），当前未接入，不展示未生效的配置。
          </p>
          <div class="tag-row">
            <StatusBadge tone="info">接入中</StatusBadge>
          </div>
        </article>
      </section>
    </template>
  </div>
</template>

<style scoped>
.policies-page { display: grid; gap: var(--console-section-gap); }
.metric-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--console-section-gap); }
.panel {
  background: var(--console-card-bg);
  border: var(--border-width) solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
  padding: 16px;
  min-width: 0;
}
.ghost-btn, .primary-btn, .role-list header button, .policy-cards button {
  height: 34px;
  border-radius: 8px;
  padding: 0 13px;
  border: var(--border-width) solid var(--console-border);
  font-weight: var(--weight-semibold);
}
.primary-btn { color: var(--c-on-brand); background: var(--console-primary); border-color: var(--console-primary); }
.ghost-btn, .policy-cards button, .role-list header button { background: var(--c-surface-soft); color: var(--console-text-primary); }
input {
  height: 34px;
}
select {
  height: 34px;
  border: var(--border-width) solid var(--console-border);
  border-radius: 8px;
  padding: 0 10px;
  background: var(--c-surface-soft);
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
  border: var(--border-width) solid var(--console-border);
  border-radius: 8px;
  background: var(--c-surface-soft);
  text-align: left;
}
.role-item.active { border-color: rgba(var(--c-brand-rgb), 0.45); background: var(--console-primary-soft); }
.avatar { display: grid; place-items: center; width: 32px; height: 32px; border-radius: 8px; background: var(--console-primary-soft); color: var(--console-primary-ink); }
.role-item small { display: block; margin-top: 4px; color: var(--console-text-secondary); }
h3 { margin: 0; font-size: var(--text-chat); }
.matrix-panel p { margin: 6px 0 0; color: var(--console-text-secondary); }
.legend { display: flex; justify-content: flex-end; gap: 18px; margin: 12px 0; color: var(--console-text-secondary); }
.mark {
  display: inline-flex;
  align-items: center;
  min-height: 24px;
  padding: 3px 8px;
  border-radius: 999px;
  font-weight: var(--weight-semibold);
  line-height: 1.35;
  white-space: normal;
}
.ok, .mid, .no { display: inline-grid; place-items: center; width: 22px; height: 22px; border-radius: 50%; font-weight: var(--weight-semibold); }
.ok, .allow { background: var(--console-success-soft); color: var(--console-success); }
.mid, .partial { background: var(--console-neutral-soft); color: var(--console-neutral); }
.no, .deny { background: var(--console-danger-soft); color: var(--console-danger); }
.table-wrap { overflow-x: auto; border: var(--border-width) solid var(--console-border); border-radius: 8px; }
table { width: 100%; border-collapse: collapse; font-size: var(--text-label); }
th, td { padding: 12px; border-bottom: var(--border-width) solid var(--console-border); text-align: center; white-space: nowrap; }
th:first-child, td:first-child { text-align: left; font-weight: var(--weight-semibold); }
thead { background: var(--c-surface-2); }
.matrix-table { table-layout: fixed; min-width: 760px; }
.matrix-table .query-column { width: 24%; }
.matrix-table .datasource-column { width: 14%; }
.matrix-table .filter-column { width: 18%; }
.matrix-table .field-column { width: 22%; }
.matrix-table th, .matrix-table td {
  height: 48px;
  vertical-align: middle;
  white-space: normal;
  overflow-wrap: anywhere;
}
.matrix-table code { white-space: normal; overflow-wrap: anywhere; }
.matrix-table .field-cell { text-align: center; }
.restricted-field-list { display: flex; align-items: center; justify-content: center; gap: 6px; }
.field-prefix { flex: 0 0 auto; color: var(--console-text-secondary); font-weight: var(--weight-semibold); }
.field-list {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 6px;
  min-width: 0;
  margin: 0;
  padding: 0;
  list-style: none;
}
.field-chip {
  max-width: 100%;
  padding: 4px 8px;
  border-radius: 6px;
  background: var(--console-neutral-soft);
  color: var(--console-text-secondary);
  font-weight: var(--weight-semibold);
  line-height: 1.35;
  overflow-wrap: anywhere;
}
.policy-cards { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--console-section-gap); }
.mask-policy-card header {
  padding-bottom: 12px;
  border-bottom: var(--border-width) solid var(--console-border);
}
.mask-policy-card h3 {
  color: var(--console-text-primary);
  font-size: 15px;
  font-weight: var(--weight-semibold);
  letter-spacing: 0.01em;
}
.mask-policy-table {
  table-layout: fixed;
  margin-top: 2px;
}
.mask-policy-table .mask-field-column { width: 36%; }
.mask-policy-table .mask-state-column { width: 22%; }
.mask-policy-table .mask-query-column { width: 42%; }
.mask-policy-table td,
.mask-policy-table td:first-child {
  padding: 12px 8px;
  text-align: left;
  vertical-align: middle;
  white-space: normal;
  font-weight: var(--weight-regular);
}
.mask-policy-table tbody tr:last-child td { border-bottom: 0; }
.mask-field-name,
.mask-query-name {
  display: block;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.mask-field-name {
  color: var(--console-text-primary);
  font-family: var(--font-mono);
  font-size: 11.5px;
  font-weight: var(--weight-semibold);
  line-height: 1.45;
  letter-spacing: 0;
}
.mask-state {
  display: inline-flex;
  align-items: center;
  min-height: 24px;
  padding: 3px 6px;
  border: 1px solid rgba(var(--c-brand-rgb), 0.14);
  border-radius: 999px;
  background: var(--console-primary-soft);
  color: var(--console-primary-ink);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  line-height: 1.35;
  white-space: nowrap;
}
.mask-query-name {
  color: var(--console-text-secondary);
  font-family: var(--font-sans);
  font-size: 10.5px;
  font-weight: var(--weight-medium);
  line-height: 1.5;
  letter-spacing: -0.012em;
}
.tag-row { display: flex; align-items: center; gap: 8px; padding: 10px; border: var(--border-width) solid var(--console-border); border-radius: 8px; background: var(--c-surface-soft); }
pre { margin: 12px 0; padding: 12px; border-radius: 8px; background: var(--c-surface-2); color: var(--console-text-secondary); white-space: pre-wrap; }
.policy-cards p { color: var(--console-text-secondary); }
.policy-cards p span, dd span { display: inline-flex; margin-left: 6px; padding: 3px 8px; border-radius: 999px; background: var(--console-neutral-soft); color: var(--console-text-secondary); }
.access { display: flex; justify-content: space-between; border-bottom: var(--border-width) solid var(--console-border); padding: 8px 0; }
.access span { color: var(--console-success); background: transparent; }
dl { display: grid; grid-template-columns: 80px 1fr; gap: 12px; }
dt { color: var(--console-text-secondary); }
dd { margin: 0; font-weight: var(--weight-semibold); }
@media (max-width: 1320px) {
  .metric-grid, .policy-cards, .matrix-layout { grid-template-columns: 1fr; }
}
</style>
