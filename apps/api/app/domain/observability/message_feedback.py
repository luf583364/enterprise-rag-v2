"""Owner-approved feedback contract; no execution or training authority."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

FeedbackValue = Literal["like", "dislike", "withdrawn"]
FeedbackReason = Literal["incorrect", "incomplete", "outdated", "citation", "other"]
FEEDBACK_MINUTE_LIMIT = 10
FEEDBACK_DAY_LIMIT = 100


class MessageFeedbackWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_revision: int = Field(ge=0, strict=True)
    value: FeedbackValue
    reason: FeedbackReason | None = None
    correction: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def reason_only_for_dislike(self):
        if self.value != "dislike" and (self.reason is not None or self.correction):
            raise ValueError("only dislike accepts a reason or correction")
        return self


class MessageFeedback(BaseModel):
    model_config = ConfigDict(extra="forbid")
    feedback_id: str
    revision: int
    value: FeedbackValue
    reason: FeedbackReason | None
    correction: str
    updated_at: datetime


class MessageFeedbackState(BaseModel):
    enabled: bool
    feedback: MessageFeedback | None = None


class FeedbackReviewItem(MessageFeedback):
    request_id: str
    question_preview: str | None
    case_id: str | None


class FeedbackReviewPage(BaseModel):
    likes: int
    dislikes: int
    reasons: dict[FeedbackReason, int]
    total: int
    items: list[FeedbackReviewItem]


class MessageFeedbackError(Exception):
    def __init__(self, code: str, status: int):
        self.code, self.status = code, status
        super().__init__(code)
