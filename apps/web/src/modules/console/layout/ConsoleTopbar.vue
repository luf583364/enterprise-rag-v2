<script setup lang="ts">
import { ref } from "vue";
import { useRouter } from "vue-router";

import ConsoleIcon from "@/modules/console/components/ConsoleIcon.vue";

const router = useRouter();
const env = ref("生产");
const envs = ["生产", "预发布", "测试"];

async function openSettings(): Promise<void> {
  await router.push("/admin/settings");
}

async function openProfile(): Promise<void> {
  await router.push("/admin/profile");
}
</script>

<template>
  <header class="topbar">
    <label class="env">
      <ConsoleIcon name="layers" :size="15" />
      <select v-model="env">
        <option v-for="item in envs" :key="item" :value="item">{{ item }}</option>
      </select>
    </label>

    <div class="search">
      <ConsoleIcon name="search" :size="15" />
      <input type="text" placeholder="搜索知识库、文档、Trace、数据集…">
      <kbd>⌘K</kbd>
    </div>

    <div class="tools">
      <button type="button" class="icon-btn" title="通知">
        <ConsoleIcon name="bell" :size="17" />
        <span class="dot">12</span>
      </button>
      <button type="button" class="icon-btn" title="系统设置" @click="openSettings">
        <ConsoleIcon name="settings" :size="17" />
      </button>
      <button type="button" class="user" title="个人中心" @click="openProfile">
        <span class="avatar">A</span><span class="uname">admin</span>
      </button>
    </div>
  </header>
</template>

<style scoped>
.topbar {
  display: flex;
  align-items: center;
  gap: 16px;
  flex: none;
  height: var(--console-topbar-height);
  padding: 0 var(--console-page-padding);
  background: var(--console-card-bg);
  border-bottom: 1px solid var(--console-border);
}
.env {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 34px;
  padding: 0 10px;
  border: 1px solid var(--console-border);
  border-radius: 8px;
  color: var(--console-text-secondary);
}
.env select {
  border: 0;
  background: transparent;
  color: var(--console-text-primary);
  font-size: 13px;
}
.search {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 0 1 min(38vw, 620px);
  height: 36px;
  padding: 0 12px;
  border: 1px solid var(--console-border);
  border-radius: 8px;
  color: var(--console-text-muted);
}
.search input {
  flex: 1;
  min-width: 0;
  border: 0;
  background: transparent;
  color: var(--console-text-primary);
  font-size: 13px;
}
.search kbd {
  color: var(--console-text-muted);
  font-size: 11px;
}
.tools {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-left: auto;
}
.icon-btn {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--console-text-secondary);
}
.icon-btn:hover {
  background: var(--console-page-bg);
}
.dot {
  position: absolute;
  top: 1px;
  right: 0;
  min-width: 15px;
  height: 15px;
  padding: 0 3px;
  border-radius: 999px;
  background: var(--console-danger);
  color: #fff;
  font-size: 10px;
  line-height: 15px;
  text-align: center;
}
.user {
  display: flex;
  align-items: center;
  gap: 7px;
  height: 34px;
  padding: 0 4px;
  border: 0;
  border-radius: 8px;
  background: transparent;
}
.user:hover {
  background: var(--console-page-bg);
}
.avatar {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: var(--console-primary-soft);
  color: var(--console-primary);
  font-size: 12px;
  font-weight: 600;
}
.uname {
  color: var(--console-text-primary);
  font-size: 13px;
}
</style>
