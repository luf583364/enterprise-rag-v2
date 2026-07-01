<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";

import AuditTable from "@/components/console/AuditTable.vue";
import BadCasePanel from "@/components/console/BadCasePanel.vue";
import ConsoleStubPanel from "@/components/console/ConsoleStubPanel.vue";
import OverviewPanel from "@/components/console/OverviewPanel.vue";
import RequestLogTable from "@/components/console/RequestLogTable.vue";
import { useAuthStore } from "@/stores/auth";
import { TRACK_B_STUBS, useConsoleStore } from "@/stores/console";
import type { ConsoleSection } from "@/types/observability";

const auth = useAuthStore();
const router = useRouter();
const store = useConsoleStore();
const sidebarCollapsed = ref(false);
const timeRange = ref("全部");
const defaultSplit = ref("train");

const workspaceTabs: { key: ConsoleSection; label: string; enabled: boolean }[] = [
  { key: "badcases", label: "Bad Case 工作台", enabled: true },
  { key: "queries", label: "全量日志", enabled: true },
  { key: "audit", label: "DB Audit", enabled: true },
  { key: "track-b", label: "Router / Retrieval 评估", enabled: false },
  { key: "releases", label: "Releases", enabled: false },
  { key: "experiments", label: "Experiments", enabled: false },
  { key: "datasets", label: "Datasets", enabled: false },
  { key: "query-catalog", label: "Query Catalog", enabled: false },
  { key: "policy", label: "Policy", enabled: false },
  { key: "data-sources", label: "DataSource", enabled: false },
  { key: "index-tree", label: "Index Tree", enabled: false },
];

const navGroups: {
  title: string;
  items: { key: ConsoleSection; label: string; count: number; enabled: boolean }[];
}[] = [
  {
    title: "总览",
    items: [{ key: "overview", label: "Overview", count: 0, enabled: true }],
  },
  {
    title: "飞轮",
    items: [
      { key: "badcases", label: "Bad Case", count: store.pendingBadcases.length, enabled: true },
      { key: "queries", label: "Request Log", count: store.queries.length, enabled: true },
      { key: "audit", label: "DB Audit", count: store.audit.length, enabled: true },
      { key: "track-b", label: "Track B", count: 0, enabled: false },
    ],
  },
  {
    title: "P6-P10",
    items: TRACK_B_STUBS.filter((stub) => stub.id !== "track-b").map((stub) => ({
      key: stub.id,
      label: stub.title,
      count: 0,
      enabled: false,
    })),
  },
];

const activeStub = computed(() => store.activeStub);
const activeWorkspaceTab = computed(() =>
  store.section === "overview" ? "badcases" : store.section,
);

onMounted(() => {
  if (auth.hasUsableApiKey) {
    store.refresh();
  }
});

function setSection(section: ConsoleSection): void {
  store.section = section;
}

function openWorkbench(): void {
  store.section = "badcases";
}

function openLogs(): void {
  store.section = "queries";
}
</script>

<template>
  <div class="obs-shell" :class="{ 'sidebar-collapsed': sidebarCollapsed }">
    <aside class="obs-sidebar" :class="{ collapsed: sidebarCollapsed }">
      <div class="brand">
        <div class="brand-main">
          <span class="brand-logo">AI</span>
          <div class="brand-text">
            <strong>AI RAG</strong>
            <small>观测与数据飞轮</small>
          </div>
        </div>
        <button
          type="button"
          class="sidebar-toggle"
          :title="sidebarCollapsed ? '展开侧边栏' : '收起侧边栏'"
          @click="sidebarCollapsed = !sidebarCollapsed"
        >
          {{ sidebarCollapsed ? "›" : "‹" }}
        </button>
      </div>

      <nav class="nav">
        <div v-for="group in navGroups" :key="group.title" class="nav-section">
          <p class="nav-group">{{ group.title }}</p>
          <div class="nav-list">
            <button
              v-for="item in group.items"
              :key="item.key"
              type="button"
              class="nav-item"
              :class="{ active: store.section === item.key, disabled: !item.enabled }"
              :title="sidebarCollapsed ? item.label : ''"
              @click="setSection(item.key)"
            >
              <span class="nav-icon">{{ item.enabled ? "●" : "○" }}</span>
              <span class="nav-label">{{ item.label }}</span>
              <span v-if="item.count" class="nav-badge">{{ item.count }}</span>
            </button>
          </div>
        </div>
      </nav>

      <div class="sidebar-foot">
        <button type="button" class="back-chat" @click="router.push('/')">
          <span class="nav-icon">□</span>
          <span class="back-chat-label">返回聊天</span>
        </button>
        <div class="user-row">
          <span class="avatar">{{ auth.hasUsableApiKey ? "A" : "D" }}</span>
          <div class="user-meta">
            <strong>{{ auth.hasUsableApiKey ? "Admin" : "未配置 Key" }}</strong>
            <small>管理员</small>
          </div>
        </div>
      </div>
    </aside>

    <div class="obs-content">
      <header class="topbar">
        <div class="topbar-title">
          <h1>AI RAG 观测与数据飞轮</h1>
          <p>构建可观测、可审核、可迭代的企业 RAG 数据闭环。</p>
        </div>
        <div class="topbar-actions">
          <select v-model="timeRange" class="range-select" title="展示筛选，不改后端语义">
            <option>近 24 小时</option>
            <option>近 7 天</option>
            <option>全部</option>
          </select>
          <label class="split-config" title="Track B 后端未就绪，当前仅保留入口">
            <span>默认 split</span>
            <select v-model="defaultSplit" class="range-select split-select" disabled>
              <option>train</option>
              <option>eval</option>
              <option>holdout</option>
            </select>
          </label>
          <button type="button" class="btn-ghost" :disabled="!auth.hasUsableApiKey || store.loading" @click="store.refresh">
            {{ store.loading ? "刷新中" : "刷新" }}
          </button>
        </div>
      </header>

      <p v-if="!auth.hasUsableApiKey" class="notice">请先在左侧全局栏填写 X-API-Key，再打开观测数据。</p>
      <p v-else-if="store.error" class="notice">{{ store.error }}</p>

      <main class="obs-main view-area">
        <OverviewPanel
          :metrics="store.overviewMetrics"
          :route-donut="store.routeDonut"
          :latency-donut="store.latencyDonut"
          :top-issues="store.topIssues"
          @open-workbench="openWorkbench"
          @open-logs="openLogs"
        />

        <section class="workspace-card">
          <div class="workspace-tabs">
            <button
              v-for="tab in workspaceTabs"
              :key="tab.key"
              type="button"
              class="workspace-tab"
              :class="{ active: activeWorkspaceTab === tab.key, disabled: !tab.enabled }"
              @click="setSection(tab.key)"
            >
              {{ tab.label }}
            </button>
          </div>

          <div class="workspace-body">
            <BadCasePanel
              v-if="store.section === 'overview' || store.section === 'badcases'"
              :pending="store.pendingBadcases"
              :promoted="store.promotedBadcases"
              :promoting="store.promoting"
              @promote="store.promote($event)"
            />
            <RequestLogTable v-else-if="store.section === 'queries'" :records="store.queries" />
            <AuditTable v-else-if="store.section === 'audit'" :records="store.audit" />
            <ConsoleStubPanel v-else-if="activeStub" :stub="activeStub" />
          </div>
        </section>
      </main>
    </div>
  </div>
</template>

<style scoped>
.obs-shell {
  --obs-bg: #f5f7fb;
  --obs-card-bg: #ffffff;
  --obs-border: #e5eaf3;
  --obs-border-light: #eef2f7;
  --obs-text-main: #172033;
  --obs-text-sub: #64748b;
  --obs-text-muted: #94a3b8;
  --obs-primary: #2563eb;
  --obs-primary-light: #eff6ff;
  --obs-success: #16a34a;
  --obs-warning: #f59e0b;
  --obs-danger: #dc2626;
  --obs-radius-lg: 14px;
  --obs-radius-md: 10px;
  --obs-shadow-card: 0 6px 18px rgba(15, 23, 42, 0.05);
  --obs-sidebar-expanded: 220px;
  --obs-sidebar-collapsed: 72px;

  display: grid;
  grid-template-columns: var(--obs-sidebar-expanded) minmax(0, 1fr);
  min-height: 100vh;
  background: var(--obs-bg);
  color: var(--obs-text-main);
  transition: grid-template-columns 0.2s ease;
}

.obs-shell.sidebar-collapsed {
  grid-template-columns: var(--obs-sidebar-collapsed) minmax(0, 1fr);
}

.obs-sidebar {
  position: sticky;
  top: 0;
  display: flex;
  flex-direction: column;
  height: 100vh;
  border-right: 1px solid var(--obs-border);
  background: var(--obs-card-bg);
  overflow: hidden;
}

.brand {
  position: relative;
  display: flex;
  align-items: center;
  min-height: 96px;
  border-bottom: 1px solid var(--obs-border-light);
  padding: 16px 18px;
}

.brand-main {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.brand-logo {
  display: grid;
  flex: none;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: var(--obs-radius-md);
  background: linear-gradient(135deg, #2563eb 0%, #1d4ed8 100%);
  color: #fff;
  font-size: 12px;
  font-weight: 800;
}

.brand-text {
  display: grid;
  min-width: 0;
  line-height: 1.25;
}

.brand-text strong {
  font-size: 15px;
}

.brand-text small {
  color: var(--obs-text-muted);
  font-size: 11px;
}

.sidebar-toggle {
  position: absolute;
  top: 50%;
  right: 16px;
  transform: translateY(-50%);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border: 0;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.92);
  box-shadow: 0 8px 20px rgba(15, 23, 42, 0.12);
  color: var(--obs-text-sub);
}

.nav {
  flex: 1;
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 12px;
}

.nav-section {
  display: grid;
  gap: 6px;
}

.nav-group {
  margin: 0 8px 2px;
  color: var(--obs-text-muted);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.04em;
}

.nav-list {
  display: grid;
  gap: 2px;
}

.nav-item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 38px;
  border: 0;
  border-radius: var(--obs-radius-md);
  background: transparent;
  color: var(--obs-text-sub);
  padding: 0 12px;
  text-align: left;
  font-size: 13px;
  font-weight: 600;
}

.nav-item:hover {
  background: var(--obs-border-light);
  color: var(--obs-text-main);
}

.nav-item.active {
  background: var(--obs-primary-light);
  color: var(--obs-primary);
}

.nav-icon {
  flex: none;
  width: 20px;
  text-align: center;
}

.nav-label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.nav-badge {
  min-width: 20px;
  border-radius: 999px;
  background: #fef2f2;
  color: var(--obs-danger);
  padding: 1px 6px;
  font-size: 11px;
  font-weight: 700;
  text-align: center;
}

.sidebar-foot {
  display: grid;
  gap: 10px;
  border-top: 1px solid var(--obs-border-light);
  padding: 12px;
}

.back-chat,
.btn-ghost {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 38px;
  border: 1px solid var(--obs-border);
  border-radius: var(--obs-radius-md);
  background: var(--obs-card-bg);
  color: var(--obs-text-sub);
  padding: 0 14px;
  font-size: 14px;
  font-weight: 600;
}

.back-chat:hover,
.btn-ghost:hover {
  border-color: var(--obs-primary);
  color: var(--obs-primary);
}

.user-row {
  display: flex;
  align-items: center;
  gap: 9px;
}

.avatar {
  display: grid;
  place-items: center;
  width: 30px;
  height: 30px;
  border-radius: 999px;
  background: var(--obs-primary);
  color: #fff;
  font-size: 13px;
  font-weight: 700;
}

.user-meta {
  display: grid;
  line-height: 1.25;
}

.user-meta small {
  color: var(--obs-text-muted);
  font-size: 11px;
}

.obs-sidebar.collapsed .brand-text,
.obs-sidebar.collapsed .nav-group,
.obs-sidebar.collapsed .nav-label,
.obs-sidebar.collapsed .back-chat-label,
.obs-sidebar.collapsed .user-meta {
  display: none;
}

.obs-sidebar.collapsed .nav-item,
.obs-sidebar.collapsed .back-chat {
  justify-content: center;
  width: 48px;
  height: 48px;
  margin: 0 auto;
  padding: 0;
  border-radius: 14px;
}

.obs-content {
  min-width: 0;
  display: flex;
  flex-direction: column;
  height: 100vh;
}

.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  height: 56px;
  border-bottom: 1px solid var(--obs-border);
  background: var(--obs-card-bg);
  padding: 0 22px;
}

.topbar-title h1 {
  margin: 0;
  font-size: 28px;
  font-weight: 700;
  line-height: 1.05;
}

.topbar-title p {
  margin: 2px 0 0;
  color: var(--obs-text-sub);
  font-size: 13px;
}

.topbar-actions {
  display: flex;
  align-items: center;
  gap: 9px;
  justify-content: flex-end;
}

.range-select {
  height: 38px;
  border: 1px solid var(--obs-border);
  border-radius: var(--obs-radius-md);
  background: var(--obs-card-bg);
  color: var(--obs-text-sub);
  padding: 0 12px;
  font-size: 13px;
}

.split-config {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-height: 38px;
  border: 1px solid var(--obs-border);
  border-radius: var(--obs-radius-md);
  background: linear-gradient(180deg, #ffffff 0%, #f8fbff 100%);
  color: var(--obs-text-sub);
  padding: 0 12px;
  font-size: 12px;
  font-weight: 600;
}

.split-select {
  min-width: 88px;
  border: 0;
  background: transparent;
  padding: 0;
}

.notice {
  margin: 16px 22px 0;
  border-radius: var(--obs-radius-md);
  background: #fef2f2;
  color: var(--obs-danger);
  padding: 11px 14px;
  font-size: 13px;
}

.view-area {
  flex: 1;
  min-height: 0;
  overflow: auto;
  max-width: none;
  padding: 20px 24px 28px;
}

.workspace-card {
  min-height: 420px;
  margin-top: 14px;
  border: 1px solid var(--obs-border);
  border-radius: var(--obs-radius-lg);
  background: #fff;
  box-shadow: var(--obs-shadow-card);
  overflow: hidden;
}

.workspace-tabs {
  display: flex;
  align-items: center;
  gap: 24px;
  height: 48px;
  border-bottom: 1px solid var(--obs-border);
  background: linear-gradient(180deg, #ffffff 0%, #fcfdff 100%);
  padding: 0 20px;
  overflow-x: auto;
}

.workspace-tab {
  position: relative;
  height: 48px;
  border: 0;
  background: transparent;
  color: var(--obs-text-sub);
  padding: 0;
  white-space: nowrap;
  font-size: 14px;
  font-weight: 700;
}

.workspace-tab.active {
  color: var(--obs-primary);
}

.workspace-tab.active::after {
  content: "";
  position: absolute;
  right: 0;
  bottom: -1px;
  left: 0;
  height: 3px;
  border-radius: 999px;
  background: var(--obs-primary);
}

.workspace-tab.disabled {
  color: var(--obs-text-muted);
}

.workspace-body {
  min-height: 420px;
  padding: 14px;
}

@media (max-width: 900px) {
  .obs-shell {
    grid-template-columns: 1fr;
  }

  .obs-sidebar {
    display: none;
  }

  .topbar {
    align-items: flex-start;
    flex-direction: column;
    height: auto;
    padding: 14px;
  }
}
</style>
