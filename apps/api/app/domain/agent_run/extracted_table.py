"""Evidence-bound small tables: values are excerpts or explicit unknowns."""

import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
from app.domain.skill_runtime.office import OFFICE_UNKNOWN_VALUES


class ExtractedRow(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source_ref: str
    quote: str = Field(min_length=1, max_length=4000)
    values: Annotated[list[str | None], Field(min_length=1, max_length=20)]


class ExtractedTable(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    sheet_name: str = Field(min_length=1, max_length=31)
    columns: Annotated[list[str], Field(min_length=1, max_length=20)]
    rows: Annotated[list[ExtractedRow], Field(min_length=1, max_length=200)]

    def verified_rows(self, sources: dict[str, str]) -> list[list[str]]:
        if re.search(r"[\\/*?:\[\]]", self.sheet_name):
            raise ValueError("sheet_name cannot contain \\ / * ? : [ ]; choose a valid name")
        if len(set(self.columns)) != len(self.columns) or any(not c.strip() for c in self.columns):
            raise ValueError("columns must be nonempty and unique")
        result = []
        for row in self.rows:
            if row.source_ref not in sources or row.quote not in sources[row.source_ref]:
                raise ValueError("each row must quote text from a previously read source")
            if len(row.values) != len(self.columns):
                raise ValueError("row width must equal columns")
            if any(
                value is not None
                and value not in OFFICE_UNKNOWN_VALUES
                and (not value.strip() or value not in row.quote)
                for value in row.values
            ):
                raise ValueError(
                    "values must be exact excerpts of the row quote, or null for unknown"
                )
            result.append(
                [
                    "待确认" if value is None or value in OFFICE_UNKNOWN_VALUES else value
                    for value in row.values
                ]
            )
        return result
