"""Execution-only selected-range inspection; no model, writes, formula evaluation or widening."""

import asyncio
import json
from hashlib import sha256

from app.application.orchestration.office_skill_primary import OfficeSkillError
from app.domain.skill_runtime.workbook import WorkbookTableV1
from app.domain.skill_runtime.workbook_preparation import WorkbookStructureV1
from app.infrastructure.office_workbook_execution import project_workbook_source


class WorkbookStructureExecutor:
    def __init__(self, read_owned_original):
        self.read_owned_original = read_owned_original

    async def inspect(self, invocation, *, cancellation):
        by_ref = {
            source.attachment_ref: source for source in invocation.sources if source.attachment_ref
        }
        if len(by_ref) != len(invocation.selections) or set(by_ref) != {
            s.source_id for s in invocation.selections
        }:
            raise OfficeSkillError("OFFICE_STRUCTURE_SCOPE_MISMATCH")
        result = []
        for selection in invocation.selections:
            if cancellation.is_cancelled:
                raise OfficeSkillError("OFFICE_CANCELLED")
            record, raw = self.read_owned_original(selection.source_id)
            source = by_ref[selection.source_id]
            if (
                record.created_at != source.source_version
                or sha256(raw).hexdigest() != source.content_sha256
            ):
                raise OfficeSkillError("OFFICE_STRUCTURE_SOURCE_CHANGED")
            text = await asyncio.to_thread(
                project_workbook_source,
                raw,
                source_ref=selection.source_id,
                selection=selection,
                structure_only=True,
            )
            table = WorkbookTableV1.model_validate(json.loads(text)["table"])
            result.append(
                WorkbookStructureV1(
                    source_id=selection.source_id,
                    source_version=source.source_version,
                    content_sha256=source.content_sha256,
                    selection=selection,
                    columns=table.columns,
                )
            )
        return tuple(result)
