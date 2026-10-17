"""Bounded extraction inside knowledge execution; Evidence must verify proposals."""

import re

from app.domain.evidence.subject_clarification import SubjectNameProposalV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1

# ponytail: only explicit name fields/headings; free-text clarification covers
# prose-only names until a governed semantic extractor is justified by cases.
_NAME = re.compile(
    r"(?:^|[\n；;|])\s*(?:公司名称|企业名称|单位名称|主体名称|公司全称)\s*[:：|]\s*"
    r"(?P<name>[^\n；;，,。|<>]{2,128}?(?:股份有限公司|有限责任公司|有限公司|集团公司))"
    r"(?=\s*(?:$|[\n；;，,。|]))",
    re.MULTILINE,
)


def propose_subject_names(batch: GoalExecutionBatchV1) -> tuple[SubjectNameProposalV1, ...]:
    proposals = []
    for result in batch.results:
        if result.capability_id != "knowledge_search" or result.status != "ok":
            continue
        for excerpt in result.typed_payload.excerpts:
            text = excerpt.text
            for match in _NAME.finditer(text):
                proposals.append(
                    SubjectNameProposalV1(
                        node_id=result.node_id,
                        label=match.group("name"),
                        char_start=match.start("name"),
                        char_end=match.end("name"),
                        excerpt_hash=canonical_sha256(text),
                    )
                )
                if len(proposals) > 128:
                    return ()  # Never present a truncated set as all candidates.
    return tuple(proposals)
