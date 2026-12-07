<script setup lang="ts">
import { RouterView } from "vue-router";
import "@/modules/console/styles/console.css";

const mock = import.meta.env.VITE_AI_CONSOLE_MOCK === "true";
</script>

<template>
  <div class="ai-console">
    <div class="shell">
      <div class="main">
        <div v-if="mock" class="mock-banner">演示数据：当前结果未连接真实后端。</div>
        <main class="content"><RouterView /></main>
      </div>
    </div>
  </div>
</template>

<style scoped>
.ai-console {
  width: 100%;
  min-height: 100%;
}

.shell {
  display: flex;
  min-height: 100%;
  background: transparent;
}

.main {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-width: 0;
  min-height: 100%;
}

.content {
  flex: 1;
  min-width: 0;
  overflow: visible;
  padding: var(--workspace-pad-y) var(--console-page-padding);
}

.mock-banner {
  padding: 7px var(--console-page-padding);
  color: var(--console-warning);
  background: var(--console-warning-soft);
  border-bottom: var(--border-width) solid var(--console-border);
  font-size: var(--text-caption);
}
</style>
