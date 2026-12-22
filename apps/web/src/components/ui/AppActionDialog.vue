<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { TriangleAlert, X } from "@lucide/vue";
import { dialogRequest } from "@/composables/useAppDialog";

const request = dialogRequest.value!;
const dialog = ref<HTMLDialogElement>();
const busy = ref(false);
const error = ref("");
const fields = request.fields ?? [];
const inputs = ref(fields.map(field => field.initial ?? ""));
const values = computed(() => inputs.value.map(value => String(value).trim()));
const disabled = computed(() => busy.value || values.value.some((value, i) => !value && !fields[i].optional) ||
  (fields.length > 0 && fields.every((field, i) => field.initial === values.value[i])));

onMounted(() => {
  dialog.value?.showModal();
  dialog.value?.querySelector("input")?.select();
});
onBeforeUnmount(() => dialog.value?.close());

function cancel() {
  if (!busy.value) request.finish(null);
}

async function submit() {
  if (disabled.value) return;
  busy.value = true;
  try {
    error.value = (await request.submit?.(values.value)) || "";
    if (!error.value) request.finish(values.value);
  } catch {
    error.value = "操作未完成，请重试。";
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <Teleport to="body">
    <dialog ref="dialog" aria-labelledby="action-title" :aria-describedby="request.message ? 'action-description' : undefined"
      :class="{ danger: request.danger }" @cancel.prevent="cancel" @keydown.esc.stop>
      <form @submit.prevent="submit">
        <header>
          <TriangleAlert v-if="request.danger" :size="21" aria-hidden="true" />
          <h2 id="action-title">{{ request.title }}</h2>
          <button class="close" type="button" aria-label="关闭" :disabled="busy" @click="cancel"><X :size="18" /></button>
        </header>
        <p v-if="request.message" id="action-description">{{ request.message }}</p>
        <label v-for="(field, index) in fields" :key="field.label">
          {{ field.label }}
          <input v-model="inputs[index]" :type="field.number ? 'number' : 'text'" :min="field.number ? 1 : undefined"
            :maxlength="field.maxLength" :autofocus="index === 0" :required="!field.optional" autocomplete="off"
            :disabled="busy" @input="error = ''" />
        </label>
        <p v-if="error" role="alert">{{ error }}</p>
        <footer>
          <button v-if="!request.notice" type="button" :autofocus="!fields.length" :disabled="busy" @click="cancel">取消</button>
          <button type="submit" :autofocus="request.notice" :disabled="disabled">{{ busy ? "处理中…" : request.confirmLabel }}</button>
        </footer>
      </form>
    </dialog>
  </Teleport>
</template>

<style scoped>
dialog { --action: var(--c-brand); width: min(440px, 92vw); margin: auto; padding: 0; border: 0; border-radius: 16px; background: var(--c-surface); color: var(--c-text); box-shadow: 0 16px 56px rgb(15 23 42 / 18%); }
dialog::backdrop { background: rgb(15 23 42 / 32%); }
.danger { --action: var(--c-danger); }
form { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; padding: 22px 24px; }
header, footer { display: flex; align-items: center; gap: 10px; }
header > svg, [role="alert"] { color: var(--c-danger); }
h2 { margin: 0; font-size: var(--text-section); }
p { margin: 0; white-space: pre-line; overflow-wrap: anywhere; line-height: 1.65; }
label { display: grid; gap: 6px; }
input, button { border: 1px solid var(--c-border); border-radius: 8px; background: var(--c-surface); color: inherit; font: inherit; }
input { min-width: 0; padding: 10px 12px; }
footer { justify-content: flex-end; padding-top: 4px; }
button { padding: 8px 16px; cursor: pointer; }
button.close { display: grid; margin-left: auto; padding: 6px; border: 0; }
button[type="submit"] { background: var(--action); color: var(--c-on-brand); border-color: var(--action); }
button:disabled { opacity: .5; cursor: not-allowed; }
button:enabled:hover { filter: brightness(.94); }
</style>
