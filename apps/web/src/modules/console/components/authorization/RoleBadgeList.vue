<script setup lang="ts">
import { computed } from "vue";

import type {
  AuthorizationRoleReference,
  UserRoleAssignmentSummary,
} from "@/types/authorization";

const props = withDefaults(
  defineProps<{
    roles: readonly AuthorizationRoleReference[];
    assignments?: readonly UserRoleAssignmentSummary[];
    legacyLabel?: string;
  }>(),
  { assignments: () => [], legacyLabel: "" },
);

const inactiveAssignments = computed(() =>
  props.assignments.filter(
    (assignment) =>
      !assignment.effective &&
      !props.roles.some((role) => role.key === assignment.role.key),
  ),
);

function inactiveLabel(assignment: UserRoleAssignmentSummary): string {
  return assignment.role.status === "DISABLED" ? "角色停用" : "未生效";
}
</script>

<template>
  <div class="role-badges">
    <span v-for="role in roles" :key="role.key" class="role-badge active" :title="role.key">
      {{ role.name }}
    </span>
    <span
      v-for="assignment in inactiveAssignments"
      :key="assignment.assignment_id"
      class="role-badge inactive"
      :title="`${assignment.role.key} · ${inactiveLabel(assignment)}`"
    >
      {{ assignment.role.name }} · {{ inactiveLabel(assignment) }}
    </span>
    <span v-if="!roles.length && legacyLabel" class="role-badge compatibility">
      {{ legacyLabel }} · 兼容
    </span>
    <span v-else-if="!roles.length && !inactiveAssignments.length" class="empty-role">
      无有效角色 · 默认拒绝
    </span>
  </div>
</template>

<style scoped>
.role-badges { display: flex; flex-wrap: wrap; gap: 5px; min-width: 150px; }
.role-badge { display: inline-flex; min-height: 23px; align-items: center; border-radius: 999px; padding: 3px 8px; font-size: var(--text-caption); font-weight: var(--weight-semibold); }
.role-badge.active { background: var(--console-primary-soft); color: var(--console-primary-ink); }
.role-badge.inactive { background: var(--console-neutral-soft); color: var(--console-text-muted); }
.role-badge.compatibility { border: 1px dashed var(--console-border); background: var(--c-surface); color: var(--console-neutral); }
.empty-role { color: var(--console-warning); font-size: var(--text-caption); }
</style>
