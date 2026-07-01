<script setup lang="ts">
import { ref } from "vue";
import { RouterView } from "vue-router";

import ConsoleSidebar from "@/modules/console/layout/ConsoleSidebar.vue";
import ConsoleTopbar from "@/modules/console/layout/ConsoleTopbar.vue";
import "@/modules/console/styles/console.css";

const collapsed = ref(false);
const mock = import.meta.env.VITE_AI_CONSOLE_MOCK === "true";
</script>

<template>
  <div class="ai-console">
    <div class="shell">
      <ConsoleSidebar :collapsed="collapsed" @toggle="collapsed = !collapsed" />
      <div class="main">
        <ConsoleTopbar />
        <div v-if="mock" class="mock-banner">演示数据：当前结果未连接真实后端。</div>
        <main class="content"><RouterView /></main>
      </div>
    </div>
  </div>
</template>

<style scoped>
.shell {
  display: flex;
  min-height: 100vh;
  background: var(--console-page-bg);
}
.main {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-width: 0;
}
.content {
  flex: 1;
  min-width: 0;
  padding: var(--console-page-padding);
}
.mock-banner {
  padding: 7px var(--console-page-padding);
  background: var(--console-warning-soft);
  color: var(--console-warning);
  font-size: 12px;
  border-bottom: 1px solid var(--console-border);
}
</style>
