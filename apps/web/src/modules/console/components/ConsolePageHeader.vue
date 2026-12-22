<script setup lang="ts">
defineProps<{ title: string }>();
</script>

<template>
  <header class="page-header">
    <div class="row">
      <h1>{{ title }}</h1>
      <div class="actions"><slot name="actions" /></div>
    </div>
  </header>
</template>

<style scoped>
.page-header {
  margin-bottom: var(--console-section-gap);
}
.row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 18px;
}
h1 {
  margin: 0;
  font-family: var(--font-sans);
  font-size: var(--text-title);
  font-weight: var(--weight-semibold);
  line-height: 1.2;
  color: var(--console-text-primary);
}
.actions {
  display: flex;
  flex: 0 0 auto;
  max-width: 100%;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  justify-content: flex-end;
}

</style>
