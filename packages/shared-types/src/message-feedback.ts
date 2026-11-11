export type FeedbackValue = "like" | "dislike" | "withdrawn";
export type FeedbackReason = "incorrect" | "incomplete" | "outdated" | "citation" | "other";
export interface MessageFeedbackWrite {
  expected_revision: number;
  value: FeedbackValue;
  reason?: FeedbackReason | null;
  correction?: string;
}
export interface MessageFeedback {
  feedback_id: string;
  revision: number;
  value: FeedbackValue;
  reason: FeedbackReason | null;
  correction: string;
  updated_at: string;
}
export interface MessageFeedbackState {
  enabled: boolean;
  feedback: MessageFeedback | null;
}

export interface FeedbackReviewItem extends MessageFeedback {
  request_id: string;
  question_preview: string | null;
  case_id: string | null;
}
export interface FeedbackReviewPage {
  likes: number;
  dislikes: number;
  reasons: Partial<Record<FeedbackReason, number>>;
  total: number;
  items: FeedbackReviewItem[];
}
