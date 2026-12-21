import type { ClarificationResume, RouteClarification, RouteEvent } from "@/types/events";

export function isRetryableClarificationFailure(route: RouteEvent): boolean {
  const reasons = route.flags.reason_codes;
  return Array.isArray(reasons) && reasons.includes("SEMANTIC_REPLY_UNAVAILABLE");
}

export type PendingClarification = Pick<
  RouteClarification, "pending_route_state_id" | "resume_token" | "expires_at" | "subject_choice" | "proposal_ref" | "metric_choice_ref"
> & { messageId?: string };

/** Expired credentials must not turn a new question into a failed resume. */
export function activeClarificationResume(
  pending: Record<string, PendingClarification | undefined>,
  sessionId: string,
): ClarificationResume | undefined {
  const state = pending[sessionId];
  if (!state) return undefined;
  const expiry = Date.parse(state.expires_at);
  if (!Number.isFinite(expiry) || expiry <= Date.now()) {
    delete pending[sessionId];
    return undefined;
  }
  const resume: ClarificationResume = {
    pending_route_state_id: state.pending_route_state_id, resume_token: state.resume_token,
  };
  // Streaming metadata alone is insufficient. Only echo a completed, mounted question.
  const ref = state.metric_choice_ref ?? state.proposal_ref;
  if (ref && state.messageId && typeof document !== "undefined" && !document.hidden) {
    const matches = Array.from(document.querySelectorAll<HTMLElement>("[data-proposal-ref]"))
      .filter(el => el.dataset.proposalRef === ref &&
        el.dataset.proposalMessage === state.messageId && el.getClientRects().length > 0 &&
        getComputedStyle(el).visibility !== "hidden");
    const question = matches.length === 1 ? matches[0].innerText?.trim() : "";
    if (question && question.length <= 512) {
      const key = state.metric_choice_ref ? "displayed_metric_choice" : "displayed_proposal";
      resume[key] = { ref, question };
    }
  }
  return resume;
}
