<script setup lang="ts">
import type { EvidenceItem, FailureSample } from "@/modules/console/api/types";

defineProps<{
  open: boolean;
  sample: FailureSample | null;
}>();

const emit = defineEmits<{ close: [] }>();

function scoreText(item: EvidenceItem): string {
  return Number.isFinite(item.score) ? item.score.toFixed(3) : "-";
}
</script>

<template>
  <div v-if="open" class="drawer-mask" @click.self="emit('close')">
    <aside class="drawer">
      <header>
        <div>
          <span>Evidence</span>
          <h2>{{ sample?.query ?? "失败样本证据" }}</h2>
        </div>
        <button type="button" @click="emit('close')">关闭</button>
      </header>
      <main v-if="sample">
        <section class="summary">
          <dl>
            <div>
              <dt>失败类型</dt>
              <dd>{{ sample.reason }}</dd>
            </div>
            <div>
              <dt>期望</dt>
              <dd>{{ sample.expected }}</dd>
            </div>
            <div>
              <dt>实际</dt>
              <dd>{{ sample.actual }}</dd>
            </div>
          </dl>
        </section>
        <ol class="evidence-list">
          <li v-for="item in sample.evidence" :key="item.id">
            <div class="ev-head">
              <strong>{{ item.source }}</strong>
              <span>score {{ scoreText(item) }}</span>
            </div>
            <p>{{ item.preview }}</p>
          </li>
        </ol>
      </main>
    </aside>
  </div>
</template>

<style scoped>
.drawer-mask {
  position: fixed;
  inset: 0;
  z-index: 80;
  display: flex;
  justify-content: flex-end;
  background: rgba(15, 23, 42, 0.26);
}

.drawer {
  display: flex;
  flex-direction: column;
  width: min(520px, 94vw);
  height: 100vh;
  background: var(--c-surface);
  border-left: var(--border-width) solid var(--console-border);
  box-shadow: -20px 0 48px rgba(15, 23, 42, 0.16);
}

header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 18px 20px;
  border-bottom: var(--border-width) solid var(--console-border);
}

header span {
  color: var(--console-primary-ink);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.04em;
  text-transform: uppercase;
}

h2 {
  margin: 4px 0 0;
  font-size: var(--text-chat);
  line-height: 1.45;
}

header button {
  height: 32px;
  padding: 0 12px;
  color: var(--console-text-secondary);
  background: var(--c-surface);
  border: var(--border-width) solid var(--console-border-strong);
  border-radius: 8px;
}

main {
  min-height: 0;
  padding: 16px 20px;
  overflow: auto;
}

.summary {
  padding: 12px;
  background: var(--c-info-soft);
  border: var(--border-width) solid var(--console-border);
  border-radius: 10px;
}

dl {
  display: grid;
  gap: 8px;
  margin: 0;
}

dl div {
  display: grid;
  grid-template-columns: 72px minmax(0, 1fr);
  gap: 10px;
}

dt {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}

dd {
  margin: 0;
  color: var(--console-text-primary);
  font-size: var(--text-caption);
  line-height: 1.5;
}

.evidence-list {
  display: grid;
  gap: 12px;
  margin: 14px 0 0;
  padding: 0;
  list-style: none;
}

.evidence-list li {
  padding: 12px;
  border: var(--border-width) solid var(--console-border);
  border-radius: 10px;
}

.ev-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.ev-head strong {
  min-width: 0;
  overflow: hidden;
  font-size: var(--text-label);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ev-head span {
  flex: none;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}

.evidence-list p {
  margin: 8px 0 0;
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
  line-height: 1.55;
}
</style>
