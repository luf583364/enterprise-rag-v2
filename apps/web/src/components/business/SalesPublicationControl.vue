<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from "vue";
import { dataPlatformApi } from "@/api/dataPlatform";
import { IdentityApiError } from "@/api/identity";
import type { SalesPublicationStatus } from "@shared/dataPlatform";

const emit = defineEmits<{ updated: [] }>();
const status = ref<SalesPublicationStatus>();
const busy = ref(false), error = ref("");
const controller = new AbortController();
const reasons: Record<string, string> = {
  SALES_PROVIDER_ACCESS_DENIED: "业务端未授权当前账号更新销售数据。",
  SALES_PROVIDER_REFRESH_DISABLED: "业务端尚未启用销售快照更新。",
  SALES_PROVIDER_REFRESH_IN_PROGRESS: "已有更新正在进行，请稍后查看状态。",
  SALES_PROVIDER_SERVICE_UNAVAILABLE: "业务端未完成更新，请检查服务连接及只读销售源。",
  SALES_PROVIDER_INVALID_RECEIPT: "新快照未通过核验，请检查业务端绑定和指标口径。",
  SALES_PROVIDER_QUERY_TIMEOUT: "业务端生成快照超时，请稍后重试。",
};
async function load(refresh = false) {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  try {
    const next = await (refresh ? dataPlatformApi.refreshSalesPublication : dataPlatformApi.salesPublication)(controller.signal);
    if (controller.signal.aborted) return;
    status.value = next;
    if (refresh) emit("updated");
  } catch (caught) {
    if (controller.signal.aborted) return;
    const code = caught instanceof IdentityApiError ? caught.code ?? caught.message : "";
    error.value = reasons[code] ?? "未能确认销售快照状态，请重新读取。";
  } finally {
    busy.value = false;
  }
}
onMounted(() => load());
onBeforeUnmount(() => controller.abort());
</script>
<template>
  <div v-if="status?.enabled || error" class="publication" aria-label="销售额快照">
    <span v-if="status?.enabled" role="status">{{ status.refreshed_at ? "上次成功更新：" + new Date(status.refreshed_at).toLocaleString("zh-CN") : status.data_version ? "正在使用原固定版本" : "尚无已发布的销售额快照" }}</span>
    <button v-if="status?.enabled" type="button" :disabled="busy" @click="load(true)">{{ busy ? "处理中…" : "更新销售数据" }}</button>
    <template v-if="error"><span role="alert">{{ error }}</span><button type="button" :disabled="busy" @click="load()">重新读取状态</button></template>
  </div>
</template>
<style scoped>
.publication { display: flex; align-items: center; flex-wrap: wrap; gap: .75rem; }
</style>
