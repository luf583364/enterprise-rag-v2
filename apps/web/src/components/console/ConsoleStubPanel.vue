<script setup lang="ts">
import type { ConsoleStub } from "@/types/observability";

defineProps<{
  stub: ConsoleStub;
}>();
</script>

<template>
  <section class="stub">
    <span class="phase">{{ stub.phase }}</span>
    <h2>{{ stub.title }}</h2>
    <p>{{ stub.description }}</p>
    <div class="state">Typed stub: backend not ready, UI intentionally disabled.</div>
  </section>
</template>

<style scoped>
.stub {
  display: grid;
  place-content: center;
  gap: var(--sp-3);
  min-height: 420px;
  border: 1px dashed var(--c-border-strong);
  border-radius: var(--r-md);
  background: linear-gradient(180deg, #ffffff 0%, #f8fbff 100%);
  padding: var(--sp-6);
  text-align: center;
}

.phase {
  justify-self: center;
  border-radius: 999px;
  background: var(--c-brand-soft);
  color: var(--c-brand);
  padding: 4px 10px;
  font-size: 12px;
  font-weight: 800;
}

h2 {
  margin: 0;
  color: var(--c-text);
  font-size: 22px;
}

p {
  max-width: 640px;
  margin: 0;
  color: var(--c-text-muted);
  line-height: 1.6;
}

.state {
  justify-self: center;
  border-radius: var(--r-md);
  background: var(--c-warning-soft);
  color: var(--c-warning);
  padding: 8px 12px;
  font-size: 13px;
  font-weight: 700;
}
</style>
