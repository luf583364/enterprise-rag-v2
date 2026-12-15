import type { ChatTurn, RouteEvent } from "@/types/events";
import type { AnswerViewModel } from "@shared/answer-view-model";

export function isRouteCancellation(route: RouteEvent | null | undefined): boolean {
  return route?.flags.route_plan_disposition === "reject" && route.reason === "CANCELLED_BY_USER";
}

export function isRouteFailure(route: RouteEvent | null | undefined): boolean {
  return route?.flags.route_plan_disposition === "reject" && !isRouteCancellation(route);
}

interface HistoryMessage {
  role: "user" | "assistant";
  content: string;
  status?: "streaming" | "complete" | "error";
}

export function chatMessageStatus(
  deliveryStatus: "pending" | "complete" | "failed" | null | undefined,
  answerStatus?: AnswerViewModel["status"],
  executionStatus?: "pending" | "running" | "completed" | "limited" | "refused" | "failed" | "cancelled",
): "streaming" | "complete" | "error" {
  if (
    deliveryStatus === "failed" ||
    answerStatus === "failed" ||
    answerStatus === "refused" ||
    executionStatus === "failed" ||
    executionStatus === "refused"
  ) return "error";
  if (deliveryStatus === "pending") return "streaming";
  return "complete";
}

export function restoredChatTransportError(
  deliveryStatus: "pending" | "complete" | "failed" | null | undefined,
  errorCode: string | null | undefined,
): "stream_incomplete" | undefined {
  return deliveryStatus === "failed" && errorCode === "stream_interrupted" ? "stream_incomplete" : undefined;
}

/**
 * Project only closed, successful user/assistant rounds into routing context.
 * Failed, interrupted, and orphaned turns are diagnostics, not conversation
 * facts, so they must never influence a later rewrite or route decision.
 */
export function completedChatHistory(
  messages: HistoryMessage[],
  maxTurns?: number,
): ChatTurn[] {
  const history: ChatTurn[] = [];
  let pendingUser: ChatTurn | null = null;

  for (const message of messages) {
    const hasContent = Boolean(message.content.trim());
    const complete = message.status === undefined || message.status === "complete";
    if (message.role === "user") {
      pendingUser = complete && hasContent
        ? { role: "user", content: message.content }
        : null;
      continue;
    }
    if (complete && hasContent && pendingUser !== null) {
      history.push(pendingUser, { role: "assistant", content: message.content });
    }
    pendingUser = null;
  }

  return maxTurns === undefined ? history : history.slice(-maxTurns);
}
