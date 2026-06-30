<script setup lang="ts">
// App shell with top-nav. Chat (/) + KB management (/admin, P4-C, FF_V2_UI).
</script>

<template>
  <div class="app">
    <header class="topbar">
      <strong>enterprise-rag-v2</strong>
      <nav class="nav">
        <RouterLink to="/">对话</RouterLink>
        <RouterLink to="/admin">知识库管理</RouterLink>
      </nav>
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
.nav {
  display: flex;
  gap: 1rem;
  font-size: 0.85rem;
}
.nav a {
  color: #596579;
  text-decoration: none;
}
.nav a.router-link-active {
  color: #2f6df6;
  font-weight: 600;
}
.content {
  padding: 1.5rem;
}
</style>
