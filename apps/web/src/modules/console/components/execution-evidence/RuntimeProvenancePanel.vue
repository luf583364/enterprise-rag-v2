<script setup lang="ts">
import type { ExecutionEvidenceComparisonRecord } from "@shared/execution-evidence-comparison";
defineProps<{ record: ExecutionEvidenceComparisonRecord }>();
function short(value: string): string {
  return value.length > 20 ? `${value.slice(0, 10)}…${value.slice(-8)}` : value;
}
</script>
<template>
  <div class="provenance">
    <dl>
      <div>
        <dt>Release</dt>
        <dd>{{ record.v1.lineage.runtime_ref.release_id }}</dd>
      </div>
      <div>
        <dt>Runtime Profile</dt>
        <dd>
          {{ record.v1.lineage.runtime_ref.runtime_data_profile_id }} ·
          {{ record.v1.lineage.runtime_ref.runtime_data_profile_version }}
        </dd>
      </div>
      <div>
        <dt>Capability Registry</dt>
        <dd>{{ record.v1.lineage.runtime_ref.capability_registry_version }}</dd>
      </div>
      <div>
        <dt>Source Binding</dt>
        <dd>{{ record.v1.lineage.runtime_ref.source_binding_version }}</dd>
      </div>
      <div>
        <dt>Policy Snapshot</dt>
        <dd>{{ record.v1.lineage.runtime_ref.policy_snapshot_version }}</dd>
      </div>
      <div>
        <dt>ScopeGrant</dt>
        <dd :title="record.v1.lineage.scope_grant_ref.grant_hash">
          {{ record.v1.lineage.scope_grant_ref.grant_id }} ·
          {{ short(record.v1.lineage.scope_grant_ref.grant_hash) }}
        </dd>
      </div>
    </dl>
    <h4>Source snapshot hashes</h4>
    <ul>
      <li v-for="hash in record.v1.lineage.source_snapshot_hashes" :key="hash" :title="hash">
        {{ short(hash) }}
      </li>
      <li v-if="!record.v1.lineage.source_snapshot_hashes.length">无来源快照引用</li>
    </ul>
  </div>
</template>
<style scoped>
dl {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  margin: 0;
}
dl div {
  padding: 10px;
  background: #fbfaf5;
  border: 1px solid var(--console-border);
  border-radius: 8px;
}
dt {
  color: var(--console-text-muted);
  font-size: 11px;
}
dd {
  margin: 4px 0 0;
  overflow: hidden;
  font-family: var(--font-mono);
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
h4 {
  margin: 16px 0 8px;
}
ul {
  margin: 0;
  padding-left: 20px;
  font-family: var(--font-mono);
  font-size: 11px;
}
</style>
