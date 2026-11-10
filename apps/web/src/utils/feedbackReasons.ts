import type { FeedbackReason } from "@shared/message-feedback";

export const feedbackReasons: Record<FeedbackReason, string> = {
  incorrect: "回答不准确", incomplete: "回答不完整", outdated: "信息过时", citation: "引用有问题", other: "其他",
};
