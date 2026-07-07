"""Document route request DTOs."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, StringConstraints


class RenameFileRequest(BaseModel):
    file_name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=512),
    ]
