import type { BusinessAnalyticsRequest, BusinessAnalyticsResponse } from "@shared/analytics";

export interface AnalyticsRequestOptions {
  apiKey?: string;
  signal?: AbortSignal;
}

export class AnalyticsApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "AnalyticsApiError";
  }
}

export async function requestAnalytics(
  request: BusinessAnalyticsRequest,
  options: AnalyticsRequestOptions = {},
): Promise<BusinessAnalyticsResponse> {
  const response = await fetch("/api/business/analytics", {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      ...(options.apiKey ? { "X-API-Key": options.apiKey } : {}),
    },
    body: JSON.stringify(request),
    signal: options.signal,
  });

  if (!response.ok) {
    throw new AnalyticsApiError(await responseText(response), response.status);
  }
  return (await response.json()) as BusinessAnalyticsResponse;
}

async function responseText(response: Response): Promise<string> {
  const body = await response.text();
  if (!body) return `分析请求失败（HTTP ${response.status}）`;
  try {
    const parsed = JSON.parse(body) as { detail?: unknown };
    return typeof parsed.detail === "string" ? parsed.detail : body;
  } catch {
    return body;
  }
}
