<script setup lang="ts">
import { onMounted, ref } from "vue";

import {
  listReportNotifications,
  openReportNotification,
  type ReportNotification,
} from "@/api/reportNotifications";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";

const items = ref<ReportNotification[]>([]);
const unread = ref(0);
const busy = ref(false);
const error = ref("");

onMounted(load);

async function load(): Promise<void> {
  busy.value = true;
  error.value = "";
  try {
    const result = await listReportNotifications();
    items.value = result.items;
    unread.value = result.unread_count;
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : "通知加载失败";
  } finally {
    busy.value = false;
  }
}

async function open(item: ReportNotification): Promise<void> {
  busy.value = true;
  try {
    const result = await openReportNotification(item.delivery_record_id);
    item.opened_at = result.notification.opened_at;
    unread.value = items.value.filter((entry) => !entry.opened_at).length;
    window.open(result.secure_report_path, "_blank", "noopener,noreferrer");
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : "报告打开失败";
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <section class="notification-page">
    <ConsolePageHeader crumb="报告中心 / 通知" title="报告通知" :subtitle="`${unread} 条未打开报告`">
      <template #actions><ConsoleRefreshButton :loading="busy" @refresh="load" /></template>
    </ConsolePageHeader>
    <p v-if="error" class="error">{{ error }}</p>
    <p v-if="!busy && !items.length" class="empty">暂无报告通知。</p>
    <article v-for="item in items" :key="item.delivery_record_id" class="notification" :class="{ unread: !item.opened_at }">
      <header><div><small>{{ item.body.period }}</small><h2>{{ item.body.report_name }}</h2></div><b>{{ item.body.status }}</b></header>
      <p>数据截至 {{ new Date(item.body.data_as_of).toLocaleString() }}</p>
      <ul v-if="item.body.material_limitations.length"><li v-for="value in item.body.material_limitations" :key="value">{{ value }}</li></ul>
      <footer><span>{{ item.opened_at ? `已打开 ${new Date(item.opened_at).toLocaleString()}` : "未打开" }}</span><button type="button" :disabled="busy" @click="open(item)">安全打开报告</button></footer>
    </article>
  </section>
</template>

<style scoped>
.notification-page{display:grid;gap:14px}.notification{display:grid;gap:10px;padding:18px;border:var(--border-width) solid var(--console-border);border-radius:12px;background:var(--c-surface)}.notification.unread{border-left:4px solid var(--console-primary)}.notification > header,.notification > footer{display:flex;align-items:center;justify-content:space-between;gap:12px}h2{margin:3px 0}.notification :is(small,p,footer span){color:var(--console-text-muted)}ul{margin:0;padding-left:20px;color:var(--console-danger)}button{min-height:36px;padding:0 12px;border-radius:8px}.error,.empty{padding:14px;border-radius:9px}.error{background:var(--console-danger-soft);color:var(--console-danger)}.empty{background:var(--c-surface);color:var(--console-text-muted)}
</style>
