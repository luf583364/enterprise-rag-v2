<script setup lang="ts">
import { onMounted, ref } from "vue";

import { getDatasources, isConsoleApiError } from "@/modules/console/api";
import type { DatasourceInfo, DatasourceStatus, PageState } from "@/modules/console/api/types";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";
import DatabaseAccessPanel from "@/modules/console/components/DatabaseAccessPanel.vue";

const sources = ref<DatasourceInfo[]>([]);
const pageState = ref<PageState>("loading");
const errorMessage = ref("");

onMounted(() => {
  void loadPage();
});

async function loadPage(): Promise<void> {
  pageState.value = "loading";
  errorMessage.value = "";
  try {
    sources.value = await getDatasources();
    pageState.value = sources.value.length ? "ready" : "empty";
  } catch (error) {
    pageState.value = isConsoleApiError(error) && error.kind === "permission-denied" ? "permission-denied" : "error";
    errorMessage.value = error instanceof Error ? error.message : "加载数据源失败。";
  }
}

function statusTone(status: DatasourceStatus): "success" | "warning" | "neutral" {
  if (status === "configured") return "success";
  if (status === "unreachable") return "warning";
  return "neutral";
}

function statusLabel(status: DatasourceStatus): string {
  if (status === "configured") return "已配置";
  if (status === "unreachable") return "配置不完整";
  return "已禁用";
}
</script>

<template>
  <div>
    <ConsolePageHeader
      crumb="知识与资源"
      title="数据源"
      subtitle="查看已接入的数据来源，并管理人员和部门的查询权限。"
    >
      <template #actions>
        <ConsoleRefreshButton :loading="pageState === 'loading'" @refresh="loadPage" />
      </template>
    </ConsolePageHeader>

    <section v-if="pageState === 'loading'" class="state-panel">加载数据源...</section>
    <section v-else-if="pageState === 'permission-denied'" class="state-panel">
      登录会话已失效，请重新登录。
    </section>
    <section v-else-if="pageState === 'error'" class="state-panel error">
      <strong>数据源接口不可用</strong>
      <span>{{ errorMessage }}</span>
      <ConsoleRefreshButton label="重试" @refresh="loadPage" />
    </section>
    <section v-else-if="pageState === 'empty'" class="state-panel">当前配置未声明任何数据源。</section>

    <section v-else class="panel">
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>名称</th>
              <th>方言</th>
              <th>主机（脱敏）</th>
              <th>状态</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="source in sources" :key="source.name">
              <td class="mono">{{ source.name }}</td>
              <td>{{ source.dialect }}</td>
              <td class="mono">{{ source.hostMasked || "-" }}</td>
              <td><StatusBadge :tone="statusTone(source.status)">{{ statusLabel(source.status) }}</StatusBadge></td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
    <DatabaseAccessPanel />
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
