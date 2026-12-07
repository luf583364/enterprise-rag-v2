<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from "vue";
import { requestIdentityJson } from "@/api/identity";

const props = defineProps<{ shipmentNumber: string }>();
const opened = ref(false);
const loading = ref(false);
const error = ref("");
const contact = ref<{ outcome: "found" | "not_found" | "not_registered"; driver_name: string | null; driver_phone: string | null } | null>(null);
let controller: AbortController | null = null;
function close() {
  controller?.abort(); controller = null;
  opened.value = false; loading.value = false; contact.value = null; error.value = "";
}
async function show() {
  close(); opened.value = true; loading.value = true;
  const request = new AbortController(); controller = request;
  try {
    const result = await requestIdentityJson<NonNullable<typeof contact.value>>("/api/data/logistics/driver-contact", {
      method: "POST", body: JSON.stringify({ shipment_number: props.shipmentNumber }), signal: request.signal, cache: "no-store",
    });
    if (controller === request && !request.signal.aborted) contact.value = result;
  } catch {
    if (!request.signal.aborted) error.value = "未能查看，请确认当前账号的物流权限或稍后重试。";
  } finally {
    if (controller === request) loading.value = false;
  }
}
watch(() => props.shipmentNumber, close);
onBeforeUnmount(close);
</script>

<template>
  <div class="driver-contact">
    <button v-if="!opened" type="button" class="contact-action" @click="show">查看司机联系方式</button>
    <section v-else aria-label="运单司机联系方式" aria-live="polite">
      <header><strong>运单 {{ shipmentNumber }}</strong><button type="button" @click="close">关闭</button></header>
      <p v-if="loading">正在核对查看权限…</p>
      <p v-else-if="error" role="alert">{{ error }}</p>
      <dl v-else-if="contact?.outcome === 'found'">
        <dt>司机</dt><dd>{{ contact.driver_name || '未登记' }}</dd>
        <dt>联系电话</dt><dd>{{ contact.driver_phone || '未登记' }}</dd>
      </dl>
      <p v-else-if="contact">{{ contact.outcome === 'not_found' ? '当前权限范围内未找到该运单。' : '该运单尚未登记司机联系方式。' }}</p>
      <small>本次查看已记录访问审计，关闭后清空。</small>
    </section>
  </div>
</template>

<style scoped>
.driver-contact { margin-top: 12px; }
button { color: var(--c-brand-link); background: transparent; border: 0; cursor: pointer; padding: 4px 0; font: inherit; }
button:focus-visible { outline: 2px solid var(--c-brand-link); outline-offset: 3px; }
section { padding: 14px; border: var(--border-width) solid var(--c-border); border-radius: 10px; background: var(--c-surface); }
header { display: flex; justify-content: space-between; align-items: baseline; gap: 16px; }
strong { overflow-wrap: anywhere; }
dl { display: grid; grid-template-columns: auto 1fr; gap: 8px 16px; margin: 14px 0; }
dt, small { color: var(--c-text-sub); }
dd { margin: 0; overflow-wrap: anywhere; }
</style>
