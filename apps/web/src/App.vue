<script setup lang="ts">
// Phase 0 shell. Three-pane chat layout (left sessions / center chat /
// right evidence+trace) is a P1/P4 deliverable; this is just the frame.
</script>

<template>
  <div class="app">
    <header class="topbar">
      <strong>enterprise-rag-v2</strong>
      <span class="tag">Phase 0 skeleton</span>
    </header>
    <main class="content">
      <RouterView />
    </main>
  </div>
</template>

<style>
:root {
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
}
body {
  margin: 0;
}
.topbar {
  display: flex;
  align-items: center;
  gap: 0.75rem;
  padding: 0.75rem 1rem;
  border-bottom: 1px solid #e5e5e5;
}
.tag {
  font-size: 0.75rem;
  color: #666;
  border: 1px solid #ddd;
  border-radius: 999px;
  padding: 0.1rem 0.6rem;
}
.content {
  padding: 1.5rem;
}
</style>
