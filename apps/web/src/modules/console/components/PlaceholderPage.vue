<script setup lang="ts">
import { useRoute } from "vue-router";

import ConsoleIcon from "@/modules/console/components/ConsoleIcon.vue";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import { allNavItems } from "@/modules/console/nav";

const route = useRoute();
const title =
  (route.meta.title as string) ??
  allNavItems.find((item) => item.to === route.path)?.label ??
  "占位页";
</script>

<template>
  <div>
    <ConsolePageHeader crumb="工作台" :title="title" />
    <div class="placeholder">
      <span class="ic"><ConsoleIcon name="box" :size="26" /></span>
      <h2>{{ title }}</h2>
      <p>
        该能力正在接入统一数据契约。当前阶段请通过「模型参数实验」与「检索效果分析」完成配置对比和质量验证。
      </p>
    </div>
  </div>
</template>

<style scoped>
.placeholder {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  max-width: 520px;
  margin: 8vh auto 0;
  padding: 40px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  text-align: center;
}
.ic {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 56px;
  height: 56px;
  border-radius: 14px;
  background: var(--console-primary-soft);
  color: var(--console-primary);
}
h2 {
  margin: 0;
  font-size: 17px;
  font-weight: 600;
  color: var(--console-text-primary);
}
p {
  margin: 0;
  color: var(--console-text-secondary);
  font-size: 14px;
  line-height: 1.7;
}
</style>
