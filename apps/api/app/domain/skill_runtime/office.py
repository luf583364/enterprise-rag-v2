"""Wire types retained for older chat requests and historical records."""

from typing import Literal

OfficeSkillKind = Literal[
    "meeting_minutes", "policy_comparison", "verified_report", "source_report", "table_processing"
]
OfficeFormat = Literal["docx", "pptx", "xlsx"]
OFFICE_MEDIA_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
