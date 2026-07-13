import { defineStore } from "pinia";
import { ref, watch } from "vue";

const STREAMING_OUTPUT_STORAGE_KEY = "app_streaming_output_enabled";

function readStoredStreamingOutput(): boolean {
  if (typeof window === "undefined") return true;
  const stored = window.localStorage.getItem(STREAMING_OUTPUT_STORAGE_KEY);
  return stored === null ? true : stored === "1";
}

export const useSettingsStore = defineStore("settings", () => {
  const streamingOutputEnabled = ref(readStoredStreamingOutput());

  watch(streamingOutputEnabled, (value) => {
    if (typeof window === "undefined") return;
    window.localStorage.setItem(STREAMING_OUTPUT_STORAGE_KEY, value ? "1" : "0");
  });

  function setStreamingOutputEnabled(value: boolean): void {
    streamingOutputEnabled.value = value;
  }

  function toggleStreamingOutput(): void {
    streamingOutputEnabled.value = !streamingOutputEnabled.value;
  }

  return {
    streamingOutputEnabled,
    setStreamingOutputEnabled,
    toggleStreamingOutput,
  };
});
