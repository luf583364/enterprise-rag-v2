import type { ClarificationResume, RouteClarification } from "@/types/events";

export type PendingClarification = Pick<
  RouteClarification, "pending_route_state_id" | "resume_token" | "expires_at" | "subject_choice"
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
  return { pending_route_state_id: state.pending_route_state_id, resume_token: state.resume_token };
}
