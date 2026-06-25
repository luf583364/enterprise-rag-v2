<script setup lang="ts">
import { onMounted, ref } from "vue";

// P0 smoke: confirm the proxy + backend health wiring works end-to-end.
// The real chat pipeline (SSE event-driven rendering) is built in P1.
const health = ref<string>("checking…");

onMounted(async () => {
  try {
    const r = await fetch("/api/healthz");
    health.value = r.ok ? `backend ok (${(await r.json()).version})` : `backend ${r.status}`;
  } catch (e) {
    health.value = `backend unreachable: ${String(e)}`;
  }
});
</script>

<template>
  <section>
    <h2>Chat</h2>
    <p>Phase 1 will mount the SSE event-driven chat here.</p>
    <p>Backend health via <code>/api</code> proxy: <strong>{{ health }}</strong></p>
  </section>
</template>
