<script setup lang="ts">
import { computed } from "vue";
import { useRoute, useRouter } from "vue-router";

import ModelExperimentsPage from "@/modules/console/pages/ModelExperimentsPage.vue";
import RetrievalAnalysisPage from "@/modules/console/pages/RetrievalAnalysisPage.vue";

type EvaluationView = "retrieval" | "model";

const route = useRoute();
const router = useRouter();

const activeView = computed<EvaluationView>(() => route.query.view === "model" ? "model" : "retrieval");

function selectView(view: EvaluationView): void {
  if (view === activeView.value) return;
  void router.replace({ path: "/admin/evaluations", query: { view } });
}
</script>

<template>
  <div class="evaluation-center">
    <nav class="evaluation-tabs" aria-label="评测中心能力">
      <button
        type="button"
        :class="{ active: activeView === 'retrieval' }"
        :aria-current="activeView === 'retrieval' ? 'page' : undefined"
        @click="selectView('retrieval')"
      >
        <span class="tab-index">01</span>
        <span>
          <strong>检索质量</strong>
          <small>定位召回、重排与引用问题</small>
        </span>
      </button>
      <button
        type="button"
        :class="{ active: activeView === 'model' }"
        :aria-current="activeView === 'model' ? 'page' : undefined"
        @click="selectView('model')"
      >
        <span class="tab-index">02</span>
        <span>
          <strong>模型实验</strong>
          <small>比较真实实验候选与质量代价</small>
        </span>
      </button>
    </nav>

    <RetrievalAnalysisPage v-if="activeView === 'retrieval'" />
    <ModelExperimentsPage v-else />
  </div>
</template>

<style scoped>
.evaluation-center {
  min-width: 0;
}

.evaluation-tabs {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  margin: 0 0 var(--console-section-gap);
  padding: 5px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: 12px;
}

.evaluation-tabs button {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  padding: 10px 12px;
  border: 1px solid transparent;
  border-radius: 9px;
  background: transparent;
  color: var(--console-text-secondary);
  text-align: left;
  cursor: pointer;
}

.evaluation-tabs button:hover {
  background: var(--console-page-bg);
  color: var(--console-text-primary);
}

.evaluation-tabs button:focus-visible {
  outline: 2px solid var(--console-primary);
  outline-offset: 2px;
}

.evaluation-tabs button.active {
  background: var(--console-primary-soft);
  border-color: color-mix(in srgb, var(--console-primary) 28%, var(--console-border));
  color: var(--console-primary);
}

.tab-index {
  display: grid;
  flex: none;
  place-items: center;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  background: var(--console-page-bg);
  font-size: 11px;
  font-weight: 700;
}

.evaluation-tabs span:last-child {
  display: grid;
  gap: 2px;
  min-width: 0;
}

.evaluation-tabs strong {
  color: var(--console-text-primary);
  font-size: 13px;
}

.evaluation-tabs small {
  overflow: hidden;
  color: var(--console-text-muted);
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

@media (max-width: 760px) {
  .evaluation-tabs {
    grid-template-columns: 1fr;
  }
}
</style>
