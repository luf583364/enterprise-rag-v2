<script setup lang="ts">
import { computed, onMounted } from "vue";

import AuditTable from "@/components/console/AuditTable.vue";
import BadCasePanel from "@/components/console/BadCasePanel.vue";
import ConsoleStubPanel from "@/components/console/ConsoleStubPanel.vue";
import OverviewPanel from "@/components/console/OverviewPanel.vue";
import RequestLogTable from "@/components/console/RequestLogTable.vue";
import { useAuthStore } from "@/stores/auth";
import { TRACK_B_STUBS, useConsoleStore } from "@/stores/console";
import type { ConsoleSection } from "@/types/observability";

const auth = useAuthStore();
const store = useConsoleStore();

const navGroups: {
  title: string;
  items: { id: ConsoleSection; label: string; enabled: boolean }[];
}[] = [
  {
    title: "Track A",
    items: [
      { id: "overview", label: "Overview", enabled: true },
      { id: "queries", label: "Query Log", enabled: true },
      { id: "audit", label: "DB Audit", enabled: true },
      { id: "badcases", label: "Bad Cases", enabled: true },
    ],
  },
  {
    title: "Track B",
    items: [{ id: "track-b", label: "Attribution / Eval", enabled: false }],
  },
  {
    title: "P6-P10",
    items: TRACK_B_STUBS.filter((stub) => stub.id !== "track-b").map((stub) => ({
      id: stub.id,
      label: stub.title,
      enabled: false,
    })),
  },
];

const activeTitle = computed(() => {
  for (const group of navGroups) {
    const item = group.items.find((entry) => entry.id === store.section);
    if (item) {
      return item.label;
    }
  }
  return "Console";
});

onMounted(() => {
  if (auth.hasUsableApiKey) {
    store.refresh();
  }
});
</script>

<template>
  <section class="console-view">
    <aside class="console-nav">
      <div class="console-brand">
        <strong>Data Console</strong>
        <span>Observability + flywheel</span>
      </div>
      <nav>
        <section v-for="group in navGroups" :key="group.title">
          <h2>{{ group.title }}</h2>
          <button
            v-for="item in group.items"
            :key="item.id"
            type="button"
            :class="{ active: store.section === item.id, disabled: !item.enabled }"
            @click="store.section = item.id"
          >
            <span>{{ item.label }}</span>
            <small>{{ item.enabled ? "live" : "stub" }}</small>
          </button>
        </section>
      </nav>
    </aside>

    <main class="console-main">
      <header class="page-head">
        <div>
          <h1>{{ activeTitle }}</h1>
          <p>V1 ObservabilityConsole layout, rebuilt in TypeScript on V2 contracts.</p>
        </div>
        <button type="button" :disabled="!auth.hasUsableApiKey || store.loading" @click="store.refresh">
          {{ store.loading ? "Refreshing" : "Refresh" }}
        </button>
      </header>

      <p v-if="!auth.hasUsableApiKey" class="gate">
        Paste a valid X-API-Key in the left sidebar to open the observability console.
      </p>
      <p v-else-if="store.error" class="error">{{ store.error }}</p>

      <template v-if="auth.hasUsableApiKey">
        <OverviewPanel
          v-if="store.section === 'overview'"
          :metrics="store.overviewMetrics"
          :route-donut="store.routeDonut"
          :latency-donut="store.latencyDonut"
          :top-issues="store.topIssues"
        />
        <RequestLogTable v-else-if="store.section === 'queries'" :records="store.queries" />
        <AuditTable v-else-if="store.section === 'audit'" :records="store.audit" />
        <BadCasePanel
          v-else-if="store.section === 'badcases'"
          :pending="store.pendingBadcases"
          :promoted="store.promotedBadcases"
          :promoting="store.promoting"
          @promote="store.promote($event)"
        />
        <ConsoleStubPanel v-else-if="store.activeStub" :stub="store.activeStub" />
      </template>
    </main>
  </section>
</template>

<style scoped>
.console-view {
  display: grid;
  grid-template-columns: 220px minmax(0, 1fr);
  min-height: 100vh;
  background: var(--c-bg);
}

.console-nav {
  position: sticky;
  top: 0;
  display: grid;
  grid-template-rows: auto minmax(0, 1fr);
  gap: var(--sp-4);
  height: 100vh;
  border-right: 1px solid var(--c-border);
  background: var(--c-surface);
  padding: var(--sp-4);
}

.console-brand {
  display: grid;
  gap: 3px;
  min-height: 54px;
  align-content: center;
}

.console-brand strong {
  color: var(--c-brand);
  font-size: 16px;
}

.console-brand span {
  color: var(--c-text-subtle);
  font-size: 12px;
}

nav {
  display: grid;
  align-content: start;
  gap: var(--sp-4);
  min-height: 0;
  overflow: auto;
}

nav section {
  display: grid;
  gap: 6px;
}

nav h2 {
  margin: 0 0 2px;
  color: var(--c-text-subtle);
  font-size: 11px;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}

nav button {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-2);
  min-height: 40px;
  border: 1px solid transparent;
  border-radius: var(--r-md);
  background: transparent;
  color: var(--c-text-muted);
  padding: 0 9px;
  text-align: left;
}

nav button.active {
  border-color: #bdd0eb;
  background: var(--c-brand-soft);
  color: var(--c-brand);
}

nav button.disabled small {
  color: var(--c-warning);
}

nav button span {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
  font-weight: 700;
}

nav button small {
  flex: 0 0 auto;
  color: var(--c-text-subtle);
  font-size: 11px;
}

.console-main {
  display: grid;
  grid-template-rows: auto auto minmax(0, 1fr);
  align-content: start;
  gap: var(--sp-4);
  min-width: 0;
  padding: var(--sp-5);
}

.page-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-4);
}

.page-head h1 {
  margin: 0;
  font-size: 24px;
}

.page-head p {
  margin: 3px 0 0;
  color: var(--c-text-muted);
  font-size: 13px;
}

.page-head button {
  min-height: 36px;
  border: 1px solid var(--c-brand);
  border-radius: var(--r-sm);
  background: var(--c-brand);
  color: #fff;
  padding: 0 14px;
  font-weight: 700;
}

.page-head button:disabled {
  border-color: var(--c-border-strong);
  background: #b8c1cc;
}

.gate,
.error {
  border-radius: var(--r-md);
  padding: var(--sp-3);
  font-size: 13px;
}

.gate {
  border: 1px solid var(--c-border);
  background: var(--c-surface);
  color: var(--c-text-muted);
}

.error {
  border: 1px solid #e3b5ae;
  background: var(--c-danger-soft);
  color: var(--c-danger);
}

@media (max-width: 960px) {
  .console-view {
    grid-template-columns: 1fr;
  }

  .console-nav {
    position: static;
    height: auto;
  }
}
</style>
