import { computed, ref } from "vue";
import { defineStore } from "pinia";

import { AnalyticsApiError, requestAnalytics } from "@/api/analytics";
import type { BusinessAnalyticsResponse, NarrativeMode } from "@shared/analytics";

export type AnalyticsStatus = "empty" | "loading" | "success" | "error";
export type AnalyticsErrorKind = "capability_not_ready" | "query_error";

export interface AnalyticsFailure {
  kind: AnalyticsErrorKind;
  message: string;
}

const CAPABILITY_WARNING = "capability_not_ready";

export const useAnalyticsStore = defineStore("analytics", () => {
  const status = ref<AnalyticsStatus>("empty");
  const response = ref<BusinessAnalyticsResponse | null>(null);
  const failure = ref<AnalyticsFailure | null>(null);
  const lastQuestion = ref("");
  const isLoading = computed(() => status.value === "loading");

  async function analyze(
    question: string,
    options: { apiKey?: string; signal?: AbortSignal; narrativeMode?: NarrativeMode } = {},
  ): Promise<BusinessAnalyticsResponse | null> {
    const normalized = question.trim();
    if (!normalized || isLoading.value) return null;

    lastQuestion.value = normalized;
    response.value = null;
    failure.value = null;
    status.value = "loading";

    try {
      const payload = await requestAnalytics(
        {
          message: normalized,
          session_id: "business-default",
          narrative_mode: options.narrativeMode ?? "template",
        },
        { apiKey: options.apiKey, signal: options.signal },
      );
      response.value = payload;

      if (payload.warnings.includes(CAPABILITY_WARNING)) {
        setFailure("capability_not_ready", payload.narrative || "该分析能力尚未开放。");
      } else if (payload.warnings.includes("analytics_execution_failed")) {
        setFailure("query_error", payload.narrative || "查询执行失败，请稍后重试。");
      } else if (payload.result === null && payload.warnings.length > 0) {
        setFailure("query_error", payload.narrative || "暂时无法完成本次分析。");
      } else {
        status.value = "success";
      }
      return payload;
    } catch (error) {
      const capabilityUnavailable =
        error instanceof AnalyticsApiError && [404, 405, 501].includes(error.status);
      setFailure(
        capabilityUnavailable ? "capability_not_ready" : "query_error",
        error instanceof Error ? error.message : "查询失败，请稍后重试。",
      );
      return null;
    }
  }

  function reset(): void {
    status.value = "empty";
    response.value = null;
    failure.value = null;
    lastQuestion.value = "";
  }

  function setFailure(kind: AnalyticsErrorKind, message: string): void {
    failure.value = { kind, message };
    status.value = "error";
  }

  return {
    status,
    response,
    failure,
    lastQuestion,
    isLoading,
    analyze,
    reset,
  };
});
