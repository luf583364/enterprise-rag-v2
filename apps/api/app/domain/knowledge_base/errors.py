"""Safe domain errors for the knowledge-base release pipeline."""

from __future__ import annotations

from app.domain.ingestion.parsers.base import XlsxTableBoundaryReview


class KnowledgeBaseReleaseError(ValueError):
    """Base error carrying a stable, client-safe reason code."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class KnowledgeBaseBindingError(KnowledgeBaseReleaseError):
    pass


class KnowledgeBaseStateTransitionError(KnowledgeBaseReleaseError):
    pass


class KnowledgeBaseChangeError(KnowledgeBaseReleaseError):
    """Base class for safe control-plane change failures."""


class KnowledgeBaseNotFoundError(KnowledgeBaseChangeError):
    def __init__(self) -> None:
        super().__init__("KNOWLEDGE_BASE_NOT_FOUND")


class KnowledgeBaseDocumentNotFoundError(KnowledgeBaseChangeError):
    def __init__(self) -> None:
        super().__init__("KNOWLEDGE_BASE_DOCUMENT_NOT_FOUND")


class KnowledgeBaseDocumentTombstonedError(KnowledgeBaseChangeError):
    def __init__(self) -> None:
        super().__init__("KNOWLEDGE_BASE_DOCUMENT_TOMBSTONED")


class KnowledgeBaseBaselineRequiredError(KnowledgeBaseChangeError):
    def __init__(self) -> None:
        super().__init__("KNOWLEDGE_BASE_BASELINE_REQUIRED")


class KnowledgeBaseEmergencyDisabledError(KnowledgeBaseChangeError):
    def __init__(self) -> None:
        super().__init__("KNOWLEDGE_BASE_EMERGENCY_DISABLED")


class KnowledgeBaseChangeConflict(KnowledgeBaseChangeError):
    def __init__(self) -> None:
        super().__init__("KNOWLEDGE_BASE_CONTENT_VERSION_CONFLICT")


class KnowledgeBaseChangeIdempotencyConflict(KnowledgeBaseChangeError):
    def __init__(self) -> None:
        super().__init__("KNOWLEDGE_BASE_CHANGE_IDEMPOTENCY_CONFLICT")


class KnowledgeBaseDuplicateContentError(KnowledgeBaseChangeError):
    """The current KB head already contains the submitted immutable bytes."""

    def __init__(self) -> None:
        super().__init__("KNOWLEDGE_BASE_DUPLICATE_CONTENT")


class KnowledgeBaseChangeTemporaryError(KnowledgeBaseChangeError):
    """Sanitized adapter-level failure that may be retried safely."""

    def __init__(self) -> None:
        super().__init__("KNOWLEDGE_BASE_CHANGE_TEMPORARY_FAILURE")


class KnowledgeBaseSnapshotError(KnowledgeBaseReleaseError):
    pass


class KnowledgeBaseActivationError(KnowledgeBaseReleaseError):
    """Base class for payload-safe release activation failures."""


class KnowledgeBaseActivationConflict(KnowledgeBaseActivationError):
    def __init__(self) -> None:
        super().__init__("KNOWLEDGE_BASE_ACTIVATION_CONFLICT")


class KnowledgeBaseActivationAuthorizationDenied(KnowledgeBaseActivationError):
    def __init__(self) -> None:
        super().__init__("KNOWLEDGE_BASE_RELEASE_SWITCH_FORBIDDEN")


class KnowledgeBaseActivationValidationError(KnowledgeBaseActivationError):
    pass


class KnowledgeBaseActivationTemporaryError(KnowledgeBaseActivationError):
    def __init__(self) -> None:
        super().__init__("KNOWLEDGE_BASE_ACTIVATION_TEMPORARY_FAILURE")


class LegacyKnowledgeBaseMixError(KnowledgeBaseSnapshotError):
    def __init__(self) -> None:
        super().__init__("KNOWLEDGE_BASE_LEGACY_RELEASE_MIX_FORBIDDEN")


class KnowledgeBaseRealtimeAccessDenied(KnowledgeBaseReleaseError):
    """Typed, payload-safe refusal from the real-time access control plane."""

    _SAFE_CODES = frozenset(
        {
            "KNOWLEDGE_BASE_ACCESS_CONTEXT_INVALID",
            "KNOWLEDGE_BASE_SCOPE_EXPIRED",
            "KNOWLEDGE_BASE_ACCESS_REVOKED",
            "KNOWLEDGE_BASE_RESOURCE_UNAVAILABLE",
            "KNOWLEDGE_BASE_SECURITY_STATE_INVALID",
            "KNOWLEDGE_BASE_SECURITY_STATE_UNAVAILABLE",
        }
    )

    def __init__(self, code: str) -> None:
        if code not in self._SAFE_CODES:
            code = "KNOWLEDGE_BASE_SECURITY_STATE_UNAVAILABLE"
        super().__init__(code)


class KnowledgeBaseOperationsError(KnowledgeBaseReleaseError):
    """Allowlisted, payload-safe operations failure."""

    _SAFE_CODES = frozenset(
        {
            "KNOWLEDGE_BASE_CHANGE_JOB_NOT_FOUND",
            "KNOWLEDGE_BASE_CHANGE_JOB_CONFLICT",
            "KNOWLEDGE_BASE_CHANGE_LEASE_CONFLICT",
            "KNOWLEDGE_BASE_CHANGE_RETRY_EXHAUSTED",
            "KNOWLEDGE_BASE_OPERATION_FORBIDDEN",
            "KNOWLEDGE_BASE_RELEASE_NOT_FOUND",
            "KNOWLEDGE_BASE_RELEASE_CONFLICT",
            "KNOWLEDGE_BASE_RELEASE_VALIDATION_FAILED",
            "KNOWLEDGE_BASE_PROFILE_WORKFLOW_UNAVAILABLE",
            "KNOWLEDGE_BASE_PROFILE_SUGGESTION_UNAVAILABLE",
            "KNOWLEDGE_BASE_TOPIC_MODEL_REQUIRED",
            "KNOWLEDGE_BASE_TOPIC_TEXT_INCOMPLETE",
            "KNOWLEDGE_BASE_TOPIC_TEXT_TOO_LARGE",
            "KNOWLEDGE_BASE_CANDIDATE_INDEX_BUILDER_UNAVAILABLE",
            "KNOWLEDGE_BASE_RELEASE_BUILDER_UNAVAILABLE",
            "KNOWLEDGE_BASE_WORKFLOW_CONFLICT",
            "KNOWLEDGE_BASE_PDF_OCR_INCOMPLETE",
            "KNOWLEDGE_BASE_CANDIDATE_DOCUMENT_PARSE_FAILED",
            "KNOWLEDGE_BASE_TEXT_DECODE_FAILED",
            "KNOWLEDGE_BASE_XLSX_TABLE_BOUNDARY_REVIEW_REQUIRED",
            "KNOWLEDGE_BASE_PROFILE_REQUIRED",
            "KNOWLEDGE_BASE_NOTHING_TO_PUBLISH",
            "KNOWLEDGE_BASE_LEGACY_IMPORT_CONFLICT",
            "KNOWLEDGE_BASE_OPERATION_UNAVAILABLE",
        }
    )

    def __init__(
        self,
        code: str,
        *,
        ocr_pages: tuple[int, ...] = (),
        xlsx_boundary_review: XlsxTableBoundaryReview | None = None,
        document_name: str | None = None,
        document_id: str | None = None,
    ) -> None:
        if code not in self._SAFE_CODES:
            code = "KNOWLEDGE_BASE_OPERATION_UNAVAILABLE"
        self.ocr_pages = ocr_pages if code == "KNOWLEDGE_BASE_PDF_OCR_INCOMPLETE" else ()
        self.document_name = (
            document_name
            if code
            in {
                "KNOWLEDGE_BASE_PDF_OCR_INCOMPLETE",
                "KNOWLEDGE_BASE_CANDIDATE_DOCUMENT_PARSE_FAILED",
            }
            else None
        )
        self.document_id = document_id if self.document_name else None
        self.xlsx_boundary_review = (
            xlsx_boundary_review
            if code == "KNOWLEDGE_BASE_XLSX_TABLE_BOUNDARY_REVIEW_REQUIRED"
            else None
        )
        super().__init__(code)
