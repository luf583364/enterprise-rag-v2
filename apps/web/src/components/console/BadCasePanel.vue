<script setup lang="ts">
import type { BadCaseRecord } from "@/types/observability";

defineProps<{
  pending: BadCaseRecord[];
  promoted: BadCaseRecord[];
  promoting: string | null;
}>();

const emit = defineEmits<{
  promote: [caseId: string];
}>();

function metadataPreview(record: BadCaseRecord): string {
  const keys = Object.keys(record.metadata);
  return keys.length ? keys.join(", ") : "-";
}
</script>

<template>
  <section class="badcase">
    <header>
      <div>
        <h2>Bad-case workbench</h2>
        <p>Track A only: list pending cases and promote through the backend isolation gate.</p>
      </div>
      <div class="counts">
        <span>pending {{ pending.length }}</span>
        <span>promoted {{ promoted.length }}</span>
      </div>
    </header>

    <div class="layout">
      <article class="queue">
        <h3>Pending</h3>
        <div v-if="pending.length" class="case-list">
          <div v-for="record in pending" :key="record.case_id" class="case-card">
            <div class="case-top">
              <strong>{{ record.query }}</strong>
              <span>{{ record.created_at.slice(0, 19).replace("T", " ") }}</span>
            </div>
            <dl>
              <div><dt>case_id</dt><dd>{{ record.case_id }}</dd></div>
              <div><dt>label</dt><dd>{{ record.label || "-" }}</dd></div>
              <div><dt>metadata</dt><dd>{{ metadataPreview(record) }}</dd></div>
            </dl>
            <button
              type="button"
              :disabled="promoting === record.case_id"
              @click="emit('promote', record.case_id)"
            >
              {{ promoting === record.case_id ? "Promoting" : "Promote with isolation check" }}
            </button>
          </div>
        </div>
        <p v-else class="empty">No pending bad cases.</p>
      </article>

      <article class="queue">
        <h3>Promoted</h3>
        <div v-if="promoted.length" class="case-list compact">
          <div v-for="record in promoted" :key="record.case_id" class="case-card">
            <div class="case-top">
              <strong>{{ record.query }}</strong>
              <span>{{ record.promoted_at?.slice(0, 19).replace("T", " ") ?? "-" }}</span>
            </div>
            <p>{{ record.label || "No label" }}</p>
          </div>
        </div>
        <p v-else class="empty">No promoted cases.</p>
      </article>
    </div>

    <aside class="stub-note">
      Track B disabled until backend lands: attribution taxonomy, split, sample_weight,
      multi-flywheel transfer, eval reports, KPI summary, and span trace detail.
    </aside>
  </section>
</template>

<style scoped>
.badcase {
  display: grid;
  gap: var(--sp-4);
}

header,
.counts,
.case-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--sp-3);
}

header {
  border: 1px solid var(--c-border);
  border-radius: var(--r-md);
  background: var(--c-surface);
  padding: var(--sp-4);
  box-shadow: var(--shadow-card);
}

h2,
h3,
p {
  margin: 0;
}

h2 {
  font-size: 17px;
}

header p,
.empty,
.stub-note {
  color: var(--c-text-muted);
  font-size: 13px;
}

.counts span {
  border-radius: 999px;
  background: var(--c-brand-soft);
  color: var(--c-brand);
  padding: 4px 9px;
  font-size: 12px;
  font-weight: 800;
}

.layout {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(280px, 0.85fr);
  gap: var(--sp-4);
}

.queue {
  min-width: 0;
  border: 1px solid var(--c-border);
  border-radius: var(--r-md);
  background: var(--c-surface);
  padding: var(--sp-4);
  box-shadow: var(--shadow-card);
}

.queue h3 {
  font-size: 15px;
}

.case-list {
  display: grid;
  gap: var(--sp-3);
  margin-top: var(--sp-3);
}

.case-card {
  display: grid;
  gap: var(--sp-3);
  border: 1px solid var(--c-border);
  border-radius: var(--r-md);
  background: var(--c-surface-soft);
  padding: var(--sp-3);
}

.case-top strong {
  min-width: 0;
  color: var(--c-text);
  font-size: 14px;
  line-height: 1.45;
}

.case-top span {
  flex: 0 0 auto;
  color: var(--c-text-subtle);
  font-size: 12px;
}

dl {
  display: grid;
  gap: 6px;
  margin: 0;
}

dl div {
  display: grid;
  grid-template-columns: 86px minmax(0, 1fr);
  gap: var(--sp-2);
}

dt {
  color: var(--c-text-subtle);
  font-size: 12px;
}

dd {
  min-width: 0;
  margin: 0;
  overflow-wrap: anywhere;
  color: var(--c-text-muted);
  font-size: 12px;
}

button {
  justify-self: start;
  min-height: 34px;
  border: 1px solid var(--c-brand);
  border-radius: var(--r-sm);
  background: var(--c-brand);
  color: #fff;
  padding: 0 12px;
  font-weight: 700;
}

button:disabled {
  border-color: var(--c-border-strong);
  background: #b8c1cc;
}

.compact .case-card {
  background: #fff;
}

.stub-note {
  border: 1px dashed var(--c-border-strong);
  border-radius: var(--r-md);
  background: var(--c-warning-soft);
  padding: var(--sp-3);
  line-height: 1.5;
}

@media (max-width: 1060px) {
  .layout {
    grid-template-columns: 1fr;
  }
}
</style>
