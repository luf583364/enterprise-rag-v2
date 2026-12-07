<script setup lang="ts">
import { computed } from "vue";
import { formatElapsedTime } from "@/utils/dateTime";
import type { TraceState } from "@/stores/chat";

const props = defineProps<{
  trace: TraceState;
}>();

const reasonCodes = computed(() => {
  const value = props.trace.route?.flags?.reason_codes;
  return Array.isArray(value) ? value.map(String) : [];
});
</script>

<template>
  <section class="trace">
    <h2>Trace</h2>
    <dl>
      <div>
        <dt>request_id</dt>
        <dd>{{ trace.requestId || "-" }}</dd>
      </div>
      <div>
        <dt>dialogue_act</dt>
        <dd>{{ trace.context?.dialogue_act || "-" }}</dd>
      </div>
      <div>
        <dt>standalone_query</dt>
        <dd>{{ trace.context?.standalone_query || "-" }}</dd>
      </div>
      <div>
        <dt>route</dt>
        <dd>{{ trace.route?.route || "-" }}</dd>
      </div>
      <div>
        <dt>reason_codes</dt>
        <dd>{{ reasonCodes.length ? reasonCodes.join(", ") : "-" }}</dd>
      </div>
      <div>
        <dt>retrieval</dt>
        <dd>
          <span v-if="trace.retrieval">
            {{ trace.retrieval.planner }} · T{{ trace.retrieval.table_fact_hits }} · V{{
              trace.retrieval.vector_hits
            }} · R{{ trace.retrieval.rerank_hits }}
          </span>
          <span v-else>-</span>
        </dd>
      </div>
      <div>
        <dt>latency</dt>
        <dd>{{ trace.latencyMs === null ? "-" : formatElapsedTime(trace.latencyMs) }}</dd>
      </div>
    </dl>
    <p v-if="trace.error" class="trace__error">{{ trace.error }}</p>
    <ul v-if="trace.warnings.length" class="trace__warnings">
      <li v-for="warning in trace.warnings" :key="warning.code">
        {{ warning.code }}: {{ warning.message }}
      </li>
    </ul>
  </section>
</template>

<style scoped>
.trace {
  border-top: var(--border-width) solid var(--c-border);
  background: var(--c-surface-2);
  padding: 1rem;
}

h2 {
  margin: 0 0 0.75rem;
  font-size: 0.95rem;
}

dl {
  display: grid;
  gap: 0.55rem;
  margin: 0;
}

dt {
  color: var(--c-text-sub);
  font-size: 0.72rem;
}

dd {
  margin: 0.1rem 0 0;
  color: var(--c-text);
  font-size: 0.82rem;
  overflow-wrap: anywhere;
}

.trace__error,
.trace__warnings {
  margin: 0.8rem 0 0;
  color: #a33b2f;
  font-size: 0.82rem;
  line-height: 1.45;
}
</style>
