<script setup lang="ts">
import CitationBadges from "@/components/CitationBadges.vue";
import type { ChatMessage } from "@/stores/chat";

defineProps<{
  message: ChatMessage;
}>();
</script>

<template>
  <article class="message" :class="`message--${message.role}`">
    <header class="message__meta">
      <span>{{ message.role === "user" ? "用户" : "助手" }}</span>
      <span v-if="message.status === 'streaming'">生成中</span>
      <span v-else-if="message.status === 'error'">失败</span>
      <span v-else-if="message.citations.length">{{ message.citations.length }} 条引用</span>
    </header>
    <p class="message__content">{{ message.content || " " }}</p>
    <div v-if="message.table" class="message__table">
      <strong>{{ message.table.table_name || "表格结果" }}</strong>
      <table>
        <thead>
          <tr>
            <th v-for="column in message.table.columns" :key="column">{{ column }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(row, rowIndex) in message.table.rows" :key="rowIndex">
            <td v-for="(cell, cellIndex) in row" :key="cellIndex">{{ cell }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <CitationBadges v-if="message.role === 'assistant'" :citations="message.citations" />
  </article>
</template>

<style scoped>
.message {
  max-width: 86%;
  border: 1px solid rgba(31, 35, 32, 0.1);
  border-radius: 16px;
  background: #fffefa;
  box-shadow: 0 10px 26px rgba(36, 35, 31, 0.05);
  padding: 14px 16px;
}

.message--user {
  justify-self: end;
  max-width: 68%;
  border-color: rgba(47, 123, 93, 0.08);
  background: #e8f2ee;
  box-shadow: none;
}

.message--assistant {
  justify-self: start;
  margin-right: 6%;
}

.message__meta {
  display: flex;
  justify-content: space-between;
  gap: 0.75rem;
  margin-bottom: 0.5rem;
  color: #76766d;
  font-size: 12px;
}

.message__content {
  margin: 0;
  color: #2a2c27;
  font-size: 14px;
  line-height: 1.65;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.message__table {
  margin-top: 0.75rem;
  overflow-x: auto;
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.85rem;
}

th,
td {
  border: 1px solid #d8dde6;
  padding: 0.4rem 0.5rem;
  text-align: left;
}

th {
  background: #f7f5ef;
}
</style>
