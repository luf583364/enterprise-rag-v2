<script setup lang="ts">
import AppShell from "@/components/AppShell.vue";
import AppActionDialog from "@/components/ui/AppActionDialog.vue";
import { dialogRequest } from "@/composables/useAppDialog";
import { useAuthStore } from "@/stores/auth";
import { watch } from "vue";

const auth = useAuthStore();
watch(() => auth.identityRevision, () => dialogRequest.value?.finish(null));
</script>

<template>
  <AppShell />
  <AppActionDialog v-if="dialogRequest" />
</template>
