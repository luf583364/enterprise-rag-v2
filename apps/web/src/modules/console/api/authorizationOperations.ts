import { consoleFetchJson } from "@/modules/console/api/client";
import type {
  AccessReviewResponse,
  AuthorizationCutoverReadiness,
  AuthorizationExplainRequest,
  AuthorizationExplainResponse,
} from "@/modules/console/api/types";

export interface AccessReviewQuery {
  severity?: string;
  category?: string;
  code?: string;
  user_id?: string;
}

function queryString(query: AccessReviewQuery): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value?.trim()) params.set(key, value.trim());
  }
  const encoded = params.toString();
  return encoded ? `?${encoded}` : "";
}

/** Read-only administrator diagnostics. No browser-side access calculation. */
export function explainEffectiveAccess(
  payload: AuthorizationExplainRequest,
  signal?: AbortSignal,
): Promise<AuthorizationExplainResponse> {
  return consoleFetchJson<AuthorizationExplainResponse>("/api/admin/authorization/explain", {
    method: "POST",
    body: JSON.stringify(payload),
    signal,
  });
}

export function getAccessReview(query: AccessReviewQuery = {}): Promise<AccessReviewResponse> {
  return consoleFetchJson<AccessReviewResponse>(
    `/api/admin/authorization/reviews${queryString(query)}`,
  );
}

export function getAuthorizationCutoverReadiness(): Promise<AuthorizationCutoverReadiness> {
  return consoleFetchJson<AuthorizationCutoverReadiness>(
    "/api/admin/authorization/cutover-readiness",
  );
}
