<script setup lang="ts">
import { onMounted, ref } from "vue";

import { getQueryCatalog, isConsoleApiError } from "@/modules/console/api";
import type { PageState, QueryCatalogEntry } from "@/modules/console/api/types";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";
import DataQueryRulesPanel from "@/modules/console/components/DataQueryRulesPanel.vue";

const entries = ref<QueryCatalogEntry[]>([]);
const pageState = ref<PageState>("loading");
const errorMessage = ref("");

onMounted(() => {
  void loadPage();
});

async function loadPage(): Promise<void> {
  pageState.value = "loading";
  errorMessage.value = "";
  try {
    entries.value = await getQueryCatalog();
    pageState.value = entries.value.length ? "ready" : "empty";
  } catch (error) {
    pageState.value = isConsoleApiError(error) && error.kind === "permission-denied" ? "permission-denied" : "error";
    errorMessage.value = error instanceof Error ? error.message : "加载 Query Catalog 失败。";
  }
}
</script>

<template>
  <div>
    <ConsolePageHeader
      crumb="治理"
      title="Query Catalog"
      subtitle="受管查询白名单：意图识别命中后只能选用这里已审核的查询，参数由槽位绑定，不接受自由拼接的 SQL。"
    >
      <template #actions>
        <StatusBadge tone="info">已发布查询</StatusBadge>
        <ConsoleRefreshButton :loading="pageState === 'loading'" @refresh="loadPage" />
      </template>
    </ConsolePageHeader>

    <DataQueryRulesPanel />

    <section v-if="pageState === 'loading'" class="state-panel">加载 Query Catalog...</section>
    <section v-else-if="pageState === 'permission-denied'" class="state-panel">
      登录会话已失效，请重新登录。
    </section>
    <section v-else-if="pageState === 'error'" class="state-panel error">
      <strong>Query Catalog 接口不可用</strong>
      <span>{{ errorMessage }}</span>
      <ConsoleRefreshButton label="重试" @refresh="loadPage" />
    </section>
    <section v-else-if="pageState === 'empty'" class="state-panel">当前配置未声明任何受管查询。</section>

    <section v-else class="panel">
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Query ID</th>
              <th>Type</th>
              <th>说明</th>
              <th>必填槽位</th>
              <th>允许角色</th>
              <th>数据源</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="entry in entries" :key="entry.queryId">
              <td class="mono">{{ entry.queryId }}</td>
              <td><span class="pill">{{ entry.queryType }}</span></td>
              <td>{{ entry.description || "-" }}</td>
              <td>
                <span v-if="!entry.requiredSlots.length">-</span>
                <span v-for="slot in entry.requiredSlots" :key="slot" class="slot-tag">{{ slot }}</span>
              </td>
              <td>{{ entry.allowedRoles.join(", ") || "-" }}</td>
              <td class="mono">{{ entry.datasource }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<style scoped>
.state-panel {
  display: grid;
  gap: 10px;
  place-items: center;
  min-height: 360px;
  padding: 28px;
  color: var(--console-text-secondary);
  background: var(--console-card-bg);
  border: var(--border-width) solid var(--console-border);
  border-radius: var(--console-card-radius);
}

.state-panel.error {
  color: var(--console-danger);
}

.panel {
  padding: 17px 18px;
  background: var(--console-card-bg);
  border: var(--border-width) solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
}

.table-wrap {
  overflow: auto;
  border: var(--border-width) solid var(--console-border);
  border-radius: 11px;
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--text-label);
  table-layout: fixed;
}

th,
td {
  padding: 11px 12px;
  text-align: left;
  border-bottom: var(--border-width) solid var(--console-border);
  vertical-align: top;
}

th {
  color: var(--console-text-secondary);
  background: var(--c-surface-2);
}

tbody tr:hover {
  background: var(--console-primary-soft);
}

.mono {
  font-family: var(--font-mono);
  word-break: break-all;
}

.pill {
  display: inline-flex;
  padding: 3px 8px;
  color: var(--console-primary-ink);
  background: var(--console-primary-soft);
  border-radius: 999px;
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.slot-tag {
  display: inline-flex;
  margin: 0 4px 4px 0;
  padding: 2px 7px;
  color: var(--console-text-secondary);
  background: var(--c-surface-2);
  border: var(--border-width) solid var(--console-border);
  border-radius: 6px;
  font-size: var(--text-caption);
}

.ghost {
  height: 36px;
  padding: 0 15px;
  color: var(--console-text-secondary);
  background: var(--c-surface);
  border: var(--border-width) solid var(--console-border-strong);
  border-radius: 9px;
  font-size: var(--text-label);
}
</style>
